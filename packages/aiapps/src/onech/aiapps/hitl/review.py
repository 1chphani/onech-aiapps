"""Human-in-the-loop review queue, field diff audit, segregation of duties, and quorum (`M9-HITL`)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.errors import (
    AuthError,
    ConfigError,
    ExitCode,
    OnechError,
    PolicyViolationError,
)

if TYPE_CHECKING:
    import psycopg

__all__ = [
    "DecisionKind",
    "FieldDiff",
    "HitlStore",
    "InMemoryHitlStore",
    "PostgresHitlStore",
    "ReviewDecision",
    "ReviewStatus",
    "ReviewTask",
    "create_review",
    "get_review",
    "reset_default_store",
    "submit_review",
]

DecisionKind = Literal["approve", "edit", "reject"]
ReviewStatus = Literal["pending", "approved", "rejected"]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FieldDiff(_StrictModel):
    """Deterministic audit record of a single field edited during human review."""

    field: str = Field(min_length=1)
    before: Any
    after: Any


class ReviewDecision(_StrictModel):
    """Immutable audit entry for a single reviewer decision."""

    reviewer_id: str = Field(min_length=1)
    decision: DecisionKind
    diffs: tuple[FieldDiff, ...] = ()
    comment: str | None = None
    decided_at: datetime


class ReviewTask(_StrictModel):
    """Tenant-scoped HITL review task with quorum and decision audit history."""

    review_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    proposer_id: str = Field(min_length=1)
    fields: dict[str, Any]
    quorum: int = Field(default=1, ge=1)
    task_token: str | None = None
    status: ReviewStatus = "pending"
    approvers: tuple[str, ...] = ()
    decisions: tuple[ReviewDecision, ...] = ()
    created_at: datetime
    updated_at: datetime


class HitlStore(Protocol):
    """Storage abstraction for tenant-isolated HITL review tasks."""

    def save(self, task: ReviewTask) -> None: ...

    def get(self, tenant_id: str, review_id: str) -> ReviewTask | None: ...

    def list_pending(self, tenant_id: str) -> list[ReviewTask]: ...


class InMemoryHitlStore:
    """In-memory tenant-isolated `HitlStore` for unit tests and local workflows."""

    def __init__(self) -> None:
        self._tasks: dict[tuple[str, str], ReviewTask] = {}

    def save(self, task: ReviewTask) -> None:
        self._tasks[(task.tenant_id, task.review_id)] = task

    def get(self, tenant_id: str, review_id: str) -> ReviewTask | None:
        return self._tasks.get((tenant_id, review_id))

    def list_pending(self, tenant_id: str) -> list[ReviewTask]:
        return [
            task
            for (tid, _), task in self._tasks.items()
            if tid == tenant_id and task.status == "pending"
        ]

    def clear(self) -> None:
        self._tasks.clear()


class PostgresHitlStore:
    """Optional `psycopg` 3 adapter persisting `ReviewTask` rows under `db.tenant_scope()`."""

    def __init__(self, conn: psycopg.Connection[Any], *, table_name: str = "hitl_reviews") -> None:
        self._conn = conn
        self._table_name = table_name

    def save(self, task: ReviewTask) -> None:
        from psycopg import sql

        from onech.aiapps.db.connection import tenant_scope

        payload_json = task.model_dump_json()
        query = sql.SQL(
            "INSERT INTO {} (tenant_id, review_id, status, payload_json, updated_at) "
            "VALUES (%s, %s, %s, %s::jsonb, %s) "
            "ON CONFLICT (tenant_id, review_id) DO UPDATE SET "
            "status = EXCLUDED.status, payload_json = EXCLUDED.payload_json, "
            "updated_at = EXCLUDED.updated_at"
        ).format(sql.Identifier(self._table_name))
        with tenant_scope(self._conn, task.tenant_id), self._conn.cursor() as cur:
            cur.execute(
                query,
                (task.tenant_id, task.review_id, task.status, payload_json, task.updated_at),
            )

    def get(self, tenant_id: str, review_id: str) -> ReviewTask | None:
        from psycopg import sql

        from onech.aiapps.db.connection import tenant_scope

        query = sql.SQL(
            "SELECT payload_json FROM {} WHERE tenant_id = %s AND review_id = %s"
        ).format(sql.Identifier(self._table_name))
        with tenant_scope(self._conn, tenant_id), self._conn.cursor() as cur:
            cur.execute(query, (tenant_id, review_id))
            row = cur.fetchone()
        if row is None:
            return None
        raw = row[0]
        if isinstance(raw, str):
            return ReviewTask.model_validate_json(raw)
        return ReviewTask.model_validate(json.loads(json.dumps(raw)))

    def list_pending(self, tenant_id: str) -> list[ReviewTask]:
        from psycopg import sql

        from onech.aiapps.db.connection import tenant_scope

        query = sql.SQL(
            "SELECT payload_json FROM {} "
            "WHERE tenant_id = %s AND status = 'pending' ORDER BY created_at ASC"
        ).format(sql.Identifier(self._table_name))
        with tenant_scope(self._conn, tenant_id), self._conn.cursor() as cur:
            cur.execute(query, (tenant_id,))
            rows = cur.fetchall()
        results: list[ReviewTask] = []
        for row in rows:
            raw = row[0]
            if isinstance(raw, str):
                results.append(ReviewTask.model_validate_json(raw))
            else:
                results.append(ReviewTask.model_validate(raw))
        return results


_DEFAULT_STORE = InMemoryHitlStore()


def reset_default_store() -> None:
    """Clear the module-level default `InMemoryHitlStore` (primarily for test isolation)."""
    _DEFAULT_STORE.clear()


def _require_tenant_id(tenant_id: str) -> str:
    if not tenant_id or not tenant_id.strip():
        raise AuthError(
            "tenant_id must be a non-empty string.",
            code="ONECH_TENANT_REQUIRED",
            http_status=403,
            remediation="Pass a validated tenant_id from the authenticated Principal.",
            doc_path="decisions/0001-pooled-control-plane-default.md",
        )
    return tenant_id.strip()


def create_review(
    tenant_id: str,
    document_id: str,
    proposer_id: str,
    fields: Mapping[str, Any],
    *,
    quorum: int = 1,
    task_token: str | None = None,
    store: HitlStore | None = None,
    review_id: str | None = None,
) -> ReviewTask:
    """Create and persist a new tenant-scoped HITL review task."""
    tid = _require_tenant_id(tenant_id)
    if not document_id.strip():
        raise ConfigError(
            "document_id must be a non-empty string.",
            code="ONECH_HITL_INVALID_DOCUMENT",
        )
    if not proposer_id.strip():
        raise ConfigError(
            "proposer_id must be a non-empty string.",
            code="ONECH_HITL_INVALID_PROPOSER",
        )
    if quorum < 1:
        raise ConfigError(
            f"quorum must be >= 1, got {quorum}.",
            code="ONECH_HITL_INVALID_QUORUM",
        )

    now = datetime.now(UTC)
    task = ReviewTask(
        review_id=review_id or f"rev_{uuid.uuid4().hex[:16]}",
        tenant_id=tid,
        document_id=document_id.strip(),
        proposer_id=proposer_id.strip(),
        fields=dict(fields),
        quorum=quorum,
        task_token=task_token,
        status="pending",
        approvers=(),
        decisions=(),
        created_at=now,
        updated_at=now,
    )
    active_store = store if store is not None else _DEFAULT_STORE
    active_store.save(task)
    return task


def get_review(
    tenant_id: str,
    review_id: str,
    *,
    store: HitlStore | None = None,
) -> ReviewTask:
    """Retrieve a review task strictly scoped to `tenant_id`."""
    tid = _require_tenant_id(tenant_id)
    active_store = store if store is not None else _DEFAULT_STORE
    task = active_store.get(tid, review_id)
    if task is None or task.tenant_id != tid:
        raise OnechError(
            f"Review task {review_id!r} not found for tenant {tid!r}.",
            code="ONECH_HITL_REVIEW_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            http_status=404,
            remediation="Verify the review_id and ensure it belongs to the caller's tenant.",
            doc_path="docs/spec.md",
        )
    return task


def _compute_field_diffs(
    current_fields: Mapping[str, Any],
    edits: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], tuple[FieldDiff, ...]]:
    updated = dict(current_fields)
    if not edits:
        return updated, ()
    diffs: list[FieldDiff] = []
    for key in sorted(edits.keys()):
        before = current_fields.get(key)
        after = edits[key]
        if key not in current_fields or before != after:
            diffs.append(FieldDiff(field=key, before=before, after=after))
            updated[key] = after
    return updated, tuple(diffs)


def submit_review(
    tenant_id: str,
    review_id: str,
    reviewer_id: str,
    decision: DecisionKind,
    edits: Mapping[str, Any] | None = None,
    comment: str | None = None,
    *,
    store: HitlStore | None = None,
) -> ReviewTask:
    """Submit a human review decision with SoD (`proposer != approver`), quorum, and field-diff audit."""
    tid = _require_tenant_id(tenant_id)
    if not reviewer_id.strip():
        raise ConfigError(
            "reviewer_id must be a non-empty string.",
            code="ONECH_HITL_INVALID_REVIEWER",
        )
    if decision not in ("approve", "edit", "reject"):
        raise ConfigError(
            f"Unsupported review decision {decision!r}.",
            code="ONECH_HITL_INVALID_DECISION",
            valid_values=["approve", "edit", "reject"],
        )

    active_store = store if store is not None else _DEFAULT_STORE
    task = get_review(tid, review_id, store=active_store)

    if task.status != "pending":
        raise PolicyViolationError(
            f"Review task {review_id!r} is already finalized with status={task.status!r}.",
            code="ONECH_HITL_ALREADY_FINALIZED",
            exit_code=ExitCode.POLICY_CONFLICT,
            http_status=409,
            remediation="Create a new review task if further changes are required.",
            doc_path="docs/spec.md",
        )

    clean_reviewer = reviewer_id.strip()

    # Segregation of duties: proposer can never approve or edit-approve their own proposal.
    if decision in ("approve", "edit") and clean_reviewer == task.proposer_id:
        raise PolicyViolationError(
            f"Reviewer {clean_reviewer!r} is the proposer of review {review_id!r}; "
            "self-approval is forbidden (proposer != approver).",
            code="ONECH_HITL_SELF_APPROVAL_FORBIDDEN",
            exit_code=ExitCode.POLICY_CONFLICT,
            http_status=403,
            remediation="Assign a distinct authorized reviewer to approve or edit this task.",
            doc_path="docs/spec.md",
        )

    if decision in ("approve", "edit") and clean_reviewer in task.approvers:
        raise PolicyViolationError(
            f"Reviewer {clean_reviewer!r} has already approved review {review_id!r}; "
            "distinct approvers are required to satisfy quorum.",
            code="ONECH_HITL_DUPLICATE_APPROVER",
            exit_code=ExitCode.POLICY_CONFLICT,
            http_status=409,
            remediation="Collect approval from another distinct reviewer.",
            doc_path="docs/spec.md",
        )

    applied_edits = None if decision == "reject" else edits
    updated_fields, diffs = _compute_field_diffs(task.fields, applied_edits)
    now = datetime.now(UTC)
    entry = ReviewDecision(
        reviewer_id=clean_reviewer,
        decision=decision,
        diffs=diffs,
        comment=comment,
        decided_at=now,
    )

    if decision == "reject":
        new_approvers = task.approvers
        new_status: ReviewStatus = "rejected"
    else:
        new_approvers = (*task.approvers, clean_reviewer)
        new_status = "approved" if len(new_approvers) >= task.quorum else "pending"

    updated_task = task.model_copy(
        update={
            "fields": updated_fields,
            "status": new_status,
            "approvers": new_approvers,
            "decisions": (*task.decisions, entry),
            "updated_at": now,
        }
    )
    active_store.save(updated_task)
    return updated_task
