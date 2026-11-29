"""Versioned tenant runtime configuration store with strict `draft -> test -> publish` lifecycle (`M13-RUNTIME-CFG`)."""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.errors import ConfigError, ExitCode, OnechError, PolicyViolationError
from onech.aiapps.evals.runner import EvalReport, GoldenCase, run_eval

__all__ = [
    "ConfigAuditEvent",
    "ConfigVersion",
    "RuntimeConfigStore",
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ConfigVersion(_StrictModel):
    """Immutable snapshot of a single tenant runtime configuration version."""

    tenant_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    status: Literal["draft", "tested", "published", "superseded"]
    config: dict[str, Any] = Field(default_factory=dict)
    actor: str = Field(min_length=1)
    created_at: str = Field(min_length=1)
    eval_hash: str | None = None
    eval_passed: bool | None = None
    published_at: str | None = None
    published_by: str | None = None


class ConfigAuditEvent(_StrictModel):
    """Immutable audit log entry for runtime config lifecycle transitions."""

    event_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    action: Literal["create_draft", "test_draft", "publish_draft"]
    actor: str = Field(min_length=1)
    version: int = Field(ge=1)
    eval_hash: str | None = None
    timestamp: str = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class RuntimeConfigStore:
    """Versioned per-tenant runtime config store enforcing `draft -> test -> publish` with `evals.run_eval`."""

    def __init__(self) -> None:
        self._versions: dict[str, dict[int, ConfigVersion]] = {}
        self._active: dict[str, int] = {}
        self._audit: list[ConfigAuditEvent] = []

    def _require_non_empty(self, value: str, field_name: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ConfigError(
                f"{field_name} must not be empty.",
                code="ONECH_RUNTIME_CFG_INVALID",
                remediation=f"Provide a non-empty {field_name}.",
            )
        return cleaned

    def _record_audit(
        self,
        *,
        tenant_id: str,
        action: Literal["create_draft", "test_draft", "publish_draft"],
        actor: str,
        version: int,
        eval_hash: str | None,
        details: Mapping[str, Any] | None = None,
    ) -> ConfigAuditEvent:
        event = ConfigAuditEvent(
            event_id=f"cfg-evt-{uuid4().hex[:12]}",
            tenant_id=tenant_id,
            action=action,
            actor=actor,
            version=version,
            eval_hash=eval_hash,
            timestamp=_utc_now_iso(),
            details=dict(details) if details is not None else {},
        )
        self._audit.append(event)
        return event

    def create_draft(
        self,
        tenant_id: str,
        config: Mapping[str, Any],
        *,
        actor: str,
    ) -> ConfigVersion:
        """Create a new `draft` configuration version for `tenant_id`."""
        tid = self._require_non_empty(tenant_id, "tenant_id")
        act = self._require_non_empty(actor, "actor")

        tenant_versions = self._versions.setdefault(tid, {})
        next_version = (max(tenant_versions.keys()) + 1) if tenant_versions else 1
        record = ConfigVersion(
            tenant_id=tid,
            version=next_version,
            status="draft",
            config=copy.deepcopy(dict(config)),
            actor=act,
            created_at=_utc_now_iso(),
        )
        tenant_versions[next_version] = record
        self._record_audit(
            tenant_id=tid,
            action="create_draft",
            actor=act,
            version=next_version,
            eval_hash=None,
            details={"keys": sorted(record.config.keys())},
        )
        return record

    def get_version(self, tenant_id: str, version: int) -> ConfigVersion:
        """Fetch a specific configuration version for `tenant_id`."""
        tid = self._require_non_empty(tenant_id, "tenant_id")
        record = self._versions.get(tid, {}).get(version)
        if record is None:
            raise OnechError(
                f"Config version {version} not found for tenant {tid!r}.",
                code="ONECH_RUNTIME_CFG_NOT_FOUND",
                exit_code=ExitCode.NOT_FOUND,
                remediation="Create a draft with create_draft() before testing or publishing.",
            )
        return record

    def test_draft(
        self,
        tenant_id: str,
        version: int,
        *,
        actor: str,
        eval_report: EvalReport | None = None,
        cases: Sequence[GoldenCase] | None = None,
        evaluator: Callable[[GoldenCase], Any] | None = None,
        pass_rate_gate: float = 0.9,
        max_cost_usd_per_case: float = 0.05,
    ) -> tuple[ConfigVersion, EvalReport]:
        """Run or attach an `evals.run_eval` evaluation report against a draft config version."""
        tid = self._require_non_empty(tenant_id, "tenant_id")
        act = self._require_non_empty(actor, "actor")
        current = self.get_version(tid, version)

        if current.status in {"published", "superseded"}:
            raise PolicyViolationError(
                f"Cannot test config version {version} in status {current.status!r}.",
                code="ONECH_RUNTIME_CFG_LIFECYCLE_VIOLATION",
                valid_values=["draft", "tested"],
                remediation="Create a new draft version to test configuration changes.",
            )

        if eval_report is not None:
            report = eval_report
        elif cases is not None and evaluator is not None:
            report = run_eval(
                cases,
                evaluator,
                pass_rate_gate=pass_rate_gate,
                max_cost_usd_per_case=max_cost_usd_per_case,
                tenant_id=tid,
            )
        else:
            raise ConfigError(
                "test_draft() requires either `eval_report` or both `cases` and `evaluator`.",
                code="ONECH_RUNTIME_CFG_EVAL_REQUIRED",
                remediation="Pass an EvalReport from evals.run_eval or provide (cases, evaluator).",
            )

        next_status: Literal["draft", "tested"] = "tested" if report.passed else "draft"
        updated = current.model_copy(
            update={
                "status": next_status,
                "eval_hash": report.content_hash,
                "eval_passed": report.passed,
            }
        )
        self._versions[tid][version] = updated
        self._record_audit(
            tenant_id=tid,
            action="test_draft",
            actor=act,
            version=version,
            eval_hash=report.content_hash,
            details={
                "passed": report.passed,
                "pass_rate": report.pass_rate,
                "wilson_ci95_low": report.wilson_ci95_low,
            },
        )
        return updated, report

    def publish_draft(
        self,
        tenant_id: str,
        version: int,
        *,
        actor: str,
        eval_report: EvalReport | None = None,
    ) -> ConfigVersion:
        """Publish a tested draft version after verifying a passing `EvalReport`.

        Raises `PolicyViolationError` (exit code 10) if the draft is untested or failed the eval gate.
        """
        tid = self._require_non_empty(tenant_id, "tenant_id")
        act = self._require_non_empty(actor, "actor")
        current = self.get_version(tid, version)

        if current.status in {"published", "superseded"}:
            raise PolicyViolationError(
                f"Config version {version} is already in terminal status {current.status!r}.",
                code="ONECH_RUNTIME_CFG_ALREADY_PUBLISHED",
                remediation="Create and test a new draft version before publishing.",
            )

        if current.eval_hash is None or current.eval_passed is None:
            raise PolicyViolationError(
                f"Cannot publish untested config version {version} for tenant {tid!r}.",
                code="ONECH_RUNTIME_CFG_UNTESTED",
                remediation="Run test_draft() with a passing evals.run_eval report before publishing.",
                doc_path="docs/spec.md",
            )
        if not current.eval_passed or current.status != "tested":
            raise PolicyViolationError(
                f"Cannot publish config version {version} for tenant {tid!r}: evaluation gate failed.",
                code="ONECH_RUNTIME_CFG_EVAL_FAILED",
                remediation="Resolve failing evaluation cases and re-run test_draft() until passed == True.",
                doc_path="docs/spec.md",
            )

        if eval_report is not None:
            if not eval_report.passed:
                raise PolicyViolationError(
                    f"Cannot publish config version {version}: supplied EvalReport failed the evaluation gate "
                    f"(wilson_ci95_low={eval_report.wilson_ci95_low:.4f}, gate={eval_report.pass_rate_gate:.4f}).",
                    code="ONECH_RUNTIME_CFG_EVAL_FAILED",
                    remediation="Improve the draft configuration and pass evals.run_eval before publishing.",
                    doc_path="docs/spec.md",
                )
            if current.eval_hash != eval_report.content_hash:
                raise PolicyViolationError(
                    f"Cannot publish config version {version}: EvalReport hash mismatch "
                    f"({eval_report.content_hash} != {current.eval_hash}).",
                    code="ONECH_RUNTIME_CFG_EVAL_HASH_MISMATCH",
                    remediation="Re-run test_draft() with the exact EvalReport before publishing.",
                )

        verified_hash = current.eval_hash

        prev_active_ver = self._active.get(tid)
        if prev_active_ver is not None and prev_active_ver != version:
            prev_record = self._versions[tid][prev_active_ver]
            self._versions[tid][prev_active_ver] = prev_record.model_copy(
                update={"status": "superseded"}
            )

        published = current.model_copy(
            update={
                "status": "published",
                "eval_hash": verified_hash,
                "eval_passed": True,
                "published_at": _utc_now_iso(),
                "published_by": act,
            },
            deep=True,
        )
        self._versions[tid][version] = published
        self._active[tid] = version
        self._record_audit(
            tenant_id=tid,
            action="publish_draft",
            actor=act,
            version=version,
            eval_hash=verified_hash,
            details={"superseded_version": prev_active_ver},
        )
        return published.model_copy(deep=True)

    def active_config(self, tenant_id: str) -> ConfigVersion | None:
        """Return a deep-copied snapshot of the active published `ConfigVersion`, or `None`."""
        tid = self._require_non_empty(tenant_id, "tenant_id")
        active_ver = self._active.get(tid)
        if active_ver is None:
            return None
        return self._versions[tid][active_ver].model_copy(deep=True)

    def audit_log(self, tenant_id: str | None = None) -> tuple[ConfigAuditEvent, ...]:
        """Return an immutable tuple of deep-copied audit events (optionally filtered by `tenant_id`)."""
        if tenant_id is None:
            return tuple(event.model_copy(deep=True) for event in self._audit)
        tid = self._require_non_empty(tenant_id, "tenant_id")
        return tuple(event.model_copy(deep=True) for event in self._audit if event.tenant_id == tid)
