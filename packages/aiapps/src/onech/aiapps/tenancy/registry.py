"""Pooled ControlPlane tenant registry, audited onboarding, and Entra group resolution (ADR 0001)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.auth.principal import Principal
from onech.aiapps.errors import AuthError, ConfigError, ExitCode, OnechError, PolicyViolationError

__all__ = [
    "GraphGroupLookup",
    "TenantAuditEvent",
    "TenantRecord",
    "TenantRegistry",
    "TenantStatus",
    "onboard",
    "registry",
    "resolve",
]

TenantStatus = Literal["active", "suspended"]


class _StrictTenancyModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TenantRecord(_StrictTenancyModel):
    """Immutable tenant registration record managed by the pooled ControlPlane."""

    tenant_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    status: TenantStatus = "active"
    sector: str = Field(default="general", min_length=1)
    region: str = Field(default="ap-southeast-1", min_length=1)
    data_residency: str = Field(default="region_only", min_length=1)
    entra_groups: tuple[str, ...] = ()
    byoa: bool = False
    onboarded_at: str = ""
    onboarded_by: str = ""


class TenantAuditEvent(_StrictTenancyModel):
    """Immutable audit trail entry for ControlPlane tenant lifecycle events."""

    event_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    action: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    timestamp: str = Field(min_length=1)
    detail: str = ""


@runtime_checkable
class GraphGroupLookup(Protocol):
    """Protocol for Microsoft Graph group-overage lookup when JWT omits full group list."""

    def lookup_groups(self, user_id: str) -> tuple[str, ...]:
        """Return the user's Entra group IDs/names from Microsoft Graph."""
        ...


class TenantRegistry:
    """In-memory ControlPlane tenant registry with audit trail and fail-closed group resolution."""

    def __init__(self, *, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock
        self._tenants: dict[str, TenantRecord] = {}
        self._audit: list[TenantAuditEvent] = []

    def _now_iso(self) -> str:
        now = self._clock() if self._clock is not None else datetime.now(UTC)
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _record_audit(
        self,
        *,
        tenant_id: str,
        action: str,
        actor: str,
        timestamp: str,
        detail: str,
    ) -> TenantAuditEvent:
        event = TenantAuditEvent(
            event_id=f"taud_{uuid.uuid4().hex[:16]}",
            tenant_id=tenant_id,
            action=action,
            actor=actor,
            timestamp=timestamp,
            detail=detail,
        )
        self._audit.append(event)
        return event

    def onboard(self, tenant: TenantRecord, *, actor: str = "system") -> TenantRecord:
        """Onboard a new tenant and record an immutable onboarding audit event.

        Raises:
            ConfigError: If `actor` is blank.
            PolicyViolationError: Exit 10 if `tenant.tenant_id` is already registered.
        """
        clean_actor = actor.strip()
        if not clean_actor:
            raise ConfigError(
                "Tenant onboarding requires a non-empty actor identifier.",
                code="ONECH_TENANT_ACTOR_REQUIRED",
                remediation="Pass a non-empty actor (e.g. platform_admin email or user ID).",
            )

        if tenant.tenant_id in self._tenants:
            raise PolicyViolationError(
                f"Tenant {tenant.tenant_id!r} is already onboarded in the ControlPlane registry.",
                code="ONECH_TENANT_DUPLICATE",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Use a unique tenant_id or manage the existing tenant record.",
                doc_path="decisions/0001-pooled-control-plane-default.md",
            )

        ts = self._now_iso()
        stored = tenant.model_copy(
            update={
                "onboarded_at": tenant.onboarded_at or ts,
                "onboarded_by": tenant.onboarded_by or clean_actor,
            }
        )
        self._tenants[stored.tenant_id] = stored
        self._record_audit(
            tenant_id=stored.tenant_id,
            action="onboard",
            actor=clean_actor,
            timestamp=ts,
            detail=(
                f"Onboarded tenant {stored.name!r} "
                f"(status={stored.status}, region={stored.region}, byoa={stored.byoa})."
            ),
        )
        return stored

    def get(self, tenant_id: str) -> TenantRecord | None:
        """Return the registered `TenantRecord` for `tenant_id`, or None if absent."""
        return self._tenants.get(tenant_id)

    def list_tenants(self) -> tuple[TenantRecord, ...]:
        """Return all registered tenants ordered deterministically by `tenant_id`."""
        return tuple(self._tenants[tid] for tid in sorted(self._tenants))

    def suspend(self, tenant_id: str, *, actor: str, reason: str) -> TenantRecord:
        """Suspend an existing tenant and record an immutable audit event.

        Raises:
            ConfigError: If `actor` or `reason` is blank.
            OnechError: Exit 3 (`NOT_FOUND`) if `tenant_id` is not registered.
        """
        clean_actor = actor.strip()
        clean_reason = reason.strip()
        if not clean_actor:
            raise ConfigError(
                "Tenant suspension requires a non-empty actor identifier.",
                code="ONECH_TENANT_ACTOR_REQUIRED",
                remediation="Pass a non-empty actor identifier.",
            )
        if not clean_reason:
            raise ConfigError(
                "Tenant suspension requires a non-empty reason.",
                code="ONECH_TENANT_REASON_REQUIRED",
                remediation="Provide a clear audit justification in `reason`.",
            )

        existing = self._tenants.get(tenant_id)
        if existing is None:
            raise OnechError(
                f"Tenant {tenant_id!r} not found in ControlPlane registry.",
                code="ONECH_TENANT_NOT_FOUND",
                exit_code=ExitCode.NOT_FOUND,
                remediation="Verify the tenant_id before attempting suspension.",
                doc_path="decisions/0001-pooled-control-plane-default.md",
            )

        updated = existing.model_copy(update={"status": "suspended"})
        self._tenants[tenant_id] = updated
        ts = self._now_iso()
        self._record_audit(
            tenant_id=tenant_id,
            action="suspend",
            actor=clean_actor,
            timestamp=ts,
            detail=clean_reason,
        )
        return updated

    def audit_log(self, *, tenant_id: str | None = None) -> tuple[TenantAuditEvent, ...]:
        """Return immutable audit events (optionally filtered to a single `tenant_id`)."""
        if tenant_id is None:
            return tuple(self._audit)
        return tuple(ev for ev in self._audit if ev.tenant_id == tenant_id)

    def resolve(
        self,
        principal: Principal,
        *,
        has_group_overage: bool = False,
        graph_lookup: GraphGroupLookup | None = None,
    ) -> TenantRecord:
        """Resolve an authenticated `Principal` to an active `TenantRecord` (fail-closed).

        Maps Entra/Cognito groups on `principal` to a registered active tenant. When
        `has_group_overage=True`, delegates to `graph_lookup.lookup_groups(principal.user_id)`
        and fails closed with `AuthError(http_status=403)` if `graph_lookup` is missing or
        if no active tenant matches.
        """
        effective_groups: tuple[str, ...]
        if has_group_overage:
            if graph_lookup is None:
                raise AuthError(
                    (
                        f"Entra group overage detected for user {principal.user_id!r}, "
                        "but no GraphGroupLookup provider was configured."
                    ),
                    code="ONECH_TENANT_GROUP_OVERAGE_UNRESOLVED",
                    http_status=403,
                    remediation="Supply a GraphGroupLookup implementation to resolve Entra group overage.",
                    doc_path="decisions/0001-pooled-control-plane-default.md",
                )
            try:
                looked_up = graph_lookup.lookup_groups(principal.user_id)
            except AuthError:
                raise
            except Exception as exc:
                raise AuthError(
                    f"Microsoft Graph group lookup failed for user {principal.user_id!r}: {exc}",
                    code="ONECH_TENANT_GRAPH_LOOKUP_FAILED",
                    http_status=403,
                    remediation="Verify Microsoft Graph GroupMember.Read.All permissions and connectivity.",
                    doc_path="decisions/0001-pooled-control-plane-default.md",
                ) from exc
            effective_groups = tuple(dict.fromkeys((*principal.groups, *looked_up)))
        else:
            effective_groups = principal.groups

        group_set = set(effective_groups)
        matched = [
            tenant
            for tenant in self.list_tenants()
            if tenant.entra_groups and any(group in group_set for group in tenant.entra_groups)
        ]

        if (
            not matched
            and not has_group_overage
            and not group_set
            and principal.tenant_id != "default"
        ):
            direct = self._tenants.get(principal.tenant_id)
            if direct is not None:
                matched = [direct]

        if not matched:
            raise AuthError(
                f"Principal {principal.user_id!r} does not map to any registered tenant.",
                code="ONECH_TENANT_NOT_RESOLVED",
                http_status=403,
                remediation="Assign the user to an onboarded tenant Entra/Cognito group.",
                doc_path="decisions/0001-pooled-control-plane-default.md",
            )

        suspended = [tenant for tenant in matched if tenant.status == "suspended"]
        active = [tenant for tenant in matched if tenant.status == "active"]

        if not active:
            suspended_ids = ", ".join(t.tenant_id for t in suspended)
            raise AuthError(
                f"Access denied: matched tenant(s) suspended ({suspended_ids}).",
                code="ONECH_TENANT_SUSPENDED",
                http_status=403,
                remediation="Contact platform_admin to review or reactivate the suspended tenant.",
                doc_path="decisions/0001-pooled-control-plane-default.md",
            )

        if len(active) > 1:
            active_ids = ", ".join(t.tenant_id for t in active)
            raise AuthError(
                f"Ambiguous tenant resolution for principal {principal.user_id!r}: matched multiple active tenants ({active_ids}).",
                code="ONECH_TENANT_AMBIGUOUS",
                http_status=403,
                remediation="Ensure each user maps to a single tenant group or specify explicit tenant scoping.",
                doc_path="decisions/0001-pooled-control-plane-default.md",
            )

        return active[0]


_DEFAULT_REGISTRY = TenantRegistry()


def registry() -> TenantRegistry:
    """Return the process-default `TenantRegistry` instance."""
    return _DEFAULT_REGISTRY


def onboard(tenant: TenantRecord, *, actor: str = "system") -> TenantRecord:
    """Onboard `tenant` into the process-default `TenantRegistry`."""
    return _DEFAULT_REGISTRY.onboard(tenant, actor=actor)


def resolve(
    principal: Principal,
    *,
    has_group_overage: bool = False,
    graph_lookup: GraphGroupLookup | None = None,
) -> TenantRecord:
    """Resolve `principal` against the process-default `TenantRegistry`."""
    return _DEFAULT_REGISTRY.resolve(
        principal,
        has_group_overage=has_group_overage,
        graph_lookup=graph_lookup,
    )
