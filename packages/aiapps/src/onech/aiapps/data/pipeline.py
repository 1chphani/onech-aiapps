"""Data landing pipeline, lineage, subject erasure, and Databricks Check 9 (`M18-DATA`)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.errors import ConfigError, PolicyViolationError
from onech.aiapps.feedback.loop import FeedbackLoop
from onech.aiapps.pii.deterministic import scrub_dict

__all__ = [
    "VALID_MODES",
    "DataPipeline",
    "DataRunResult",
    "DatabricksCheck9Result",
    "DatabricksConnector",
    "LandedRecord",
    "LineageRecord",
    "SubjectErasureReport",
    "databricks_check9",
]

VALID_MODES: frozenset[str] = frozenset({"batch", "incremental", "cdc", "event"})


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LandedRecord(_StrictModel):
    """Single landed record tagged with tenant, entity, lineage, and optional subject ID."""

    tenant_id: str = Field(min_length=1)
    entity: str = Field(min_length=1)
    source: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    lineage_id: str = Field(min_length=1)
    schema_version: str = Field(min_length=1)
    subject_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class LineageRecord(_StrictModel):
    """Lineage manifest entry for a tenant entity produced by a `DataPipeline.run`."""

    lineage_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    entity: str = Field(min_length=1)
    source: str = Field(min_length=1)
    mode: Literal["batch", "incremental", "cdc", "event"]
    schema_version: str = Field(min_length=1)
    rows_landed: int = Field(ge=0)
    created_at: str = Field(min_length=1)


class DataRunResult(_StrictModel):
    """Per-run execution summary matching `manifests/{run_id}.json`."""

    run_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    source: str = Field(min_length=1)
    entity: str = Field(min_length=1)
    mode: Literal["batch", "incremental", "cdc", "event"]
    lineage_id: str = Field(min_length=1)
    schema_version: str = Field(min_length=1)
    rows_in: int = Field(ge=0)
    rows_landed: int = Field(ge=0)
    duplicates_skipped: int = Field(ge=0)
    pii_redacted: int = Field(ge=0)
    created_at: str = Field(min_length=1)


class SubjectErasureReport(_StrictModel):
    """Cross-store subject erasure report across landing records and linked feedback buffer."""

    tenant_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    landing_records_deleted: int = Field(ge=0)
    feedback_records_deleted: int = Field(ge=0)
    total_deleted: int = Field(ge=0)


class DatabricksCheck9Result(_StrictModel):
    """Result of Databricks `preflight` Check 9 (1-row in-VPC Unity Catalog read)."""

    passed: bool
    transport: Literal["delta_sharing", "databricks_sql_privatelink"]
    table: str = Field(min_length=1)
    row_read: bool
    privatelink_enforced: bool
    fallback_used: bool
    detail: str = Field(min_length=1)


@runtime_checkable
class DatabricksConnector(Protocol):
    """Protocol for a Databricks Unity Catalog reader supporting Delta Sharing and SQL PrivateLink."""

    def read_one_row(
        self,
        table: str,
        *,
        transport: Literal["delta_sharing", "databricks_sql_privatelink"],
    ) -> Mapping[str, Any] | None: ...


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _record_fingerprint(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(
        dict(payload), sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class DataPipeline:
    """Tenant-isolated data landing pipeline with lineage tracking and cross-store `delete_subject()`."""

    def __init__(self, *, feedback_loop: FeedbackLoop | None = None) -> None:
        self._feedback_loop = feedback_loop
        self._records: list[LandedRecord] = []
        self._lineage: list[LineageRecord] = []

    def run(
        self,
        tenant_id: str,
        source: str,
        mode: Literal["batch", "incremental", "cdc", "event"] = "batch",
        *,
        records: Sequence[Mapping[str, Any]] = (),
        entity: str | None = None,
        schema_version: str = "1.0.0",
        redact_pii: bool = True,
    ) -> DataRunResult:
        """Process, deduplicate, PII-redact, and land records with lineage tracking."""
        tid = tenant_id.strip()
        src = source.strip()
        ent = entity.strip() if entity is not None else src
        if not tid or not src or not ent:
            raise ConfigError(
                "DataPipeline.run requires non-empty tenant_id, source, and entity.",
                code="ONECH_DATA_RUN_INVALID",
            )
        if mode not in VALID_MODES:
            raise ConfigError(
                f"Unsupported pipeline mode {mode!r}.",
                code="ONECH_DATA_MODE_INVALID",
                valid_values=sorted(VALID_MODES),
            )

        run_id = f"run-{uuid4().hex[:12]}"
        lineage_seed = f"{tid}:{src}:{ent}:{run_id}".encode()
        lineage_id = f"lin-{hashlib.sha256(lineage_seed).hexdigest()[:12]}"
        now_iso = _utc_now_iso()

        seen_hashes: set[str] = set()
        rows_landed = 0
        duplicates_skipped = 0
        pii_redacted = 0

        for raw in records:
            raw_dict = dict(raw)
            fp = _record_fingerprint(raw_dict)
            if fp in seen_hashes:
                duplicates_skipped += 1
                continue
            seen_hashes.add(fp)

            subject_val = raw_dict.get("subject_id")
            subject_id = (
                str(subject_val).strip()
                if subject_val is not None and str(subject_val).strip()
                else None
            )

            processed = scrub_dict(raw_dict) if redact_pii else raw_dict
            if redact_pii and processed != raw_dict:
                pii_redacted += 1

            self._records.append(
                LandedRecord(
                    tenant_id=tid,
                    entity=ent,
                    source=src,
                    run_id=run_id,
                    lineage_id=lineage_id,
                    schema_version=schema_version,
                    subject_id=subject_id,
                    data=processed,
                )
            )
            rows_landed += 1

        self._lineage.append(
            LineageRecord(
                lineage_id=lineage_id,
                run_id=run_id,
                tenant_id=tid,
                entity=ent,
                source=src,
                mode=mode,
                schema_version=schema_version,
                rows_landed=rows_landed,
                created_at=now_iso,
            )
        )

        return DataRunResult(
            run_id=run_id,
            tenant_id=tid,
            source=src,
            entity=ent,
            mode=mode,
            lineage_id=lineage_id,
            schema_version=schema_version,
            rows_in=len(records),
            rows_landed=rows_landed,
            duplicates_skipped=duplicates_skipped,
            pii_redacted=pii_redacted,
            created_at=now_iso,
        )

    def lineage(self, tenant_id: str, entity: str) -> list[LineageRecord]:
        """Return all lineage records for `(tenant_id, entity)`."""
        tid = tenant_id.strip()
        ent = entity.strip()
        if not tid or not ent:
            raise ConfigError(
                "lineage() requires non-empty tenant_id and entity.",
                code="ONECH_DATA_LINEAGE_INVALID",
            )
        return [rec for rec in self._lineage if rec.tenant_id == tid and rec.entity == ent]

    def list_records(self, tenant_id: str, entity: str | None = None) -> list[LandedRecord]:
        """Return landed records for `tenant_id` (optionally filtered by `entity`)."""
        tid = tenant_id.strip()
        return [
            rec
            for rec in self._records
            if rec.tenant_id == tid and (entity is None or rec.entity == entity)
        ]

    def delete_subject(self, tenant_id: str, subject_id: str) -> SubjectErasureReport:
        """Erase subject data across landing records AND linked feedback replay buffer."""
        tid = tenant_id.strip()
        sid = subject_id.strip()
        if not tid or not sid:
            raise ConfigError(
                "delete_subject requires non-empty tenant_id and subject_id.",
                code="ONECH_DATA_ERASURE_INVALID",
            )

        before_landing = len(self._records)
        self._records = [
            rec for rec in self._records if not (rec.tenant_id == tid and rec.subject_id == sid)
        ]
        landing_deleted = before_landing - len(self._records)

        feedback_deleted = 0
        if self._feedback_loop is not None:
            feedback_deleted = self._feedback_loop.delete_subject(tid, sid)

        return SubjectErasureReport(
            tenant_id=tid,
            subject_id=sid,
            landing_records_deleted=landing_deleted,
            feedback_records_deleted=feedback_deleted,
            total_deleted=landing_deleted + feedback_deleted,
        )


def _invoke_databricks_read(
    connector: DatabricksConnector | Callable[[str, str], Mapping[str, Any] | None],
    table: str,
    transport: Literal["delta_sharing", "databricks_sql_privatelink"],
) -> Mapping[str, Any] | None:
    if isinstance(connector, DatabricksConnector):
        return connector.read_one_row(table, transport=transport)
    return connector(table, transport)


def _assert_no_public_presigned_s3(row: Mapping[str, Any]) -> None:
    if row.get("public_s3_fallback") or row.get("presigned_s3_url"):
        raise PolicyViolationError(
            "Databricks Check 9 refused public pre-signed S3 URL fallback.",
            code="ONECH_DATABRICKS_PRESIGNED_S3_FORBIDDEN",
            remediation="Use databricks-sql-connector over AWS PrivateLink for in-VPC Unity Catalog reads.",
            doc_path="docs/spec.md",
        )


def databricks_check9(
    connector: DatabricksConnector | Callable[[str, str], Mapping[str, Any] | None],
    *,
    profile: Literal["standard", "budget", "strict"] = "standard",
    hardened: bool = False,
    delta_sharing_ok: bool = True,
    table: str = "system.information_schema.tables",
) -> DatabricksCheck9Result:
    """Run Databricks `preflight` Check 9 (1-row in-VPC Unity Catalog read).

    When `profile == "strict"` (or `hardened=True`) and `delta_sharing_ok=False`
    (or Delta Sharing fails), defaults to `databricks-sql-connector` over AWS PrivateLink
    and refuses any public pre-signed S3 URL fallback.
    """
    is_strict = (profile == "strict") or hardened

    if delta_sharing_ok:
        try:
            row = _invoke_databricks_read(connector, table, "delta_sharing")
        except Exception as exc:
            if not is_strict:
                raise PolicyViolationError(
                    f"Databricks Check 9 Delta Sharing read failed on {table!r}: {exc}",
                    code="ONECH_DATABRICKS_CHECK9_FAILED",
                    remediation="Verify Unity Catalog Delta Sharing access or configure PrivateLink SQL Warehouse.",
                    doc_path="docs/spec.md",
                ) from exc
            row = None

        if row is not None:
            _assert_no_public_presigned_s3(row)
            return DatabricksCheck9Result(
                passed=True,
                transport="delta_sharing",
                table=table,
                row_read=True,
                privatelink_enforced=is_strict,
                fallback_used=False,
                detail=f"In-VPC 1-row Unity Catalog read succeeded via Delta Sharing on {table}.",
            )
        if not is_strict:
            raise PolicyViolationError(
                f"Databricks Check 9 returned no row via Delta Sharing on {table!r}.",
                code="ONECH_DATABRICKS_CHECK9_EMPTY",
                remediation="Verify Unity Catalog table permissions and in-VPC connectivity.",
                doc_path="docs/spec.md",
            )

    if not is_strict:
        raise PolicyViolationError(
            "Delta Sharing is unavailable and public pre-signed S3 URL fallback is forbidden.",
            code="ONECH_DATABRICKS_DELTA_SHARING_UNAVAILABLE",
            remediation="Enable strict/hardened PrivateLink fallback (`databricks-sql-connector`) or restore Delta Sharing.",
            doc_path="docs/spec.md",
        )

    try:
        pl_row = _invoke_databricks_read(connector, table, "databricks_sql_privatelink")
    except Exception as exc:
        raise PolicyViolationError(
            f"Databricks Check 9 PrivateLink SQL fallback failed on {table!r}: {exc}",
            code="ONECH_DATABRICKS_PRIVATELINK_FAILED",
            remediation="Verify AWS PrivateLink endpoint and OAuth M2M service principal for Databricks SQL Warehouse.",
            doc_path="docs/spec.md",
        ) from exc

    if pl_row is None:
        raise PolicyViolationError(
            f"Databricks Check 9 PrivateLink SQL fallback returned no row on {table!r}.",
            code="ONECH_DATABRICKS_PRIVATELINK_EMPTY",
            remediation="Verify Unity Catalog permissions on the target table over PrivateLink.",
            doc_path="docs/spec.md",
        )

    _assert_no_public_presigned_s3(pl_row)
    return DatabricksCheck9Result(
        passed=True,
        transport="databricks_sql_privatelink",
        table=table,
        row_read=True,
        privatelink_enforced=True,
        fallback_used=True,
        detail=(
            f"Delta Sharing unavailable under strict/hardened profile; defaulted to "
            f"databricks-sql-connector over PrivateLink on {table} (public pre-signed S3 URL refused)."
        ),
    )
