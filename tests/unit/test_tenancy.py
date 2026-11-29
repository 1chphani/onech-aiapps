"""Unit tests for `onech.aiapps.tenancy` (ADR 0001 pooled ControlPlane registry)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from onech.aiapps.auth.principal import Principal
from onech.aiapps.errors import AuthError, ExitCode, PolicyViolationError
from onech.aiapps.tenancy import (
    GraphGroupLookup,
    TenantAuditEvent,
    TenantRecord,
    TenantRegistry,
    onboard,
    registry,
    resolve,
)

FIXED_DT = datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)


class _StubGraphLookup:
    """In-memory Microsoft Graph group-overage lookup stub."""

    def __init__(self, mapping: dict[str, tuple[str, ...]]) -> None:
        self._mapping = mapping
        self.calls: list[str] = []

    def lookup_groups(self, user_id: str) -> tuple[str, ...]:
        self.calls.append(user_id)
        return self._mapping.get(user_id, ())


def test_models_are_frozen_and_forbid_extra_fields() -> None:
    record = TenantRecord(
        tenant_id="acme-sg",
        name="Acme Pte Ltd",
        status="active",
        sector="general",
        region="ap-southeast-1",
        data_residency="region_only",
        entra_groups=("grp-acme-users",),
        byoa=False,
        onboarded_at="2026-11-29T12:00:00Z",
        onboarded_by="platform-admin@1cloudhub.com",
    )
    with pytest.raises(ValidationError):
        TenantRecord.model_validate(
            {
                "tenant_id": "acme-sg",
                "name": "Acme Pte Ltd",
                "unexpected_field": True,
            }
        )
    with pytest.raises(ValidationError):
        record.status = "suspended"  # type: ignore[misc]

    event = TenantAuditEvent(
        event_id="taud_0001",
        tenant_id="acme-sg",
        action="onboard",
        actor="admin@1cloudhub.com",
        timestamp="2026-11-29T12:00:00Z",
        detail="Onboarded tenant",
    )
    with pytest.raises(ValidationError):
        TenantAuditEvent.model_validate(
            {
                "event_id": "taud_0001",
                "tenant_id": "acme-sg",
                "action": "onboard",
                "actor": "admin",
                "timestamp": "2026-11-29T12:00:00Z",
                "extra": "nope",
            }
        )
    assert event.tenant_id == "acme-sg"


def test_onboarding_audit_trail_and_duplicate_rejection() -> None:
    reg = TenantRegistry(clock=lambda: FIXED_DT)
    tenant = TenantRecord(
        tenant_id="acme-sg",
        name="Acme Pte Ltd",
        status="active",
        sector="finance",
        region="ap-southeast-1",
        data_residency="region_only",
        entra_groups=("grp-acme-sg",),
        byoa=False,
    )

    stored = reg.onboard(tenant, actor="alice@1cloudhub.com")
    assert stored.tenant_id == "acme-sg"
    assert stored.onboarded_at == "2026-11-29T12:00:00Z"
    assert stored.onboarded_by == "alice@1cloudhub.com"
    assert reg.get("acme-sg") == stored
    assert reg.list_tenants() == (stored,)

    events = reg.audit_log()
    assert len(events) == 1
    assert events[0].tenant_id == "acme-sg"
    assert events[0].action == "onboard"
    assert events[0].actor == "alice@1cloudhub.com"
    assert events[0].timestamp == "2026-11-29T12:00:00Z"

    with pytest.raises(PolicyViolationError) as exc_info:
        reg.onboard(tenant, actor="bob@1cloudhub.com")
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert int(exc_info.value.exit_code) == 10
    assert exc_info.value.code == "ONECH_TENANT_DUPLICATE"


def test_entra_group_resolution_and_suspended_tenant_403_denial() -> None:
    reg = TenantRegistry(clock=lambda: FIXED_DT)
    reg.onboard(
        TenantRecord(
            tenant_id="acme-sg",
            name="Acme Pte Ltd",
            entra_groups=("entra-grp-acme",),
        ),
        actor="admin@1cloudhub.com",
    )

    principal = Principal(
        user_id="user-123",
        roles=("operator",),
        groups=("entra-grp-acme",),
        auth_source="cognito_federated",
    )
    resolved = reg.resolve(principal)
    assert resolved.tenant_id == "acme-sg"
    assert resolved.status == "active"

    # Suspend tenant and verify audit trail + 403 denial
    suspended = reg.suspend(
        "acme-sg",
        actor="secops@1cloudhub.com",
        reason="Billing hold requested by tenant admin",
    )
    assert suspended.status == "suspended"

    audit = reg.audit_log(tenant_id="acme-sg")
    assert [e.action for e in audit] == ["onboard", "suspend"]
    assert audit[1].actor == "secops@1cloudhub.com"
    assert "Billing hold" in audit[1].detail

    with pytest.raises(AuthError) as exc_info:
        reg.resolve(principal)
    assert exc_info.value.http_status == 403
    assert exc_info.value.code == "ONECH_TENANT_SUSPENDED"


def test_group_overage_graph_lookup_fallback_and_fail_closed() -> None:
    reg = TenantRegistry(clock=lambda: FIXED_DT)
    reg.onboard(
        TenantRecord(
            tenant_id="beta-my",
            name="Beta Sdn Bhd",
            entra_groups=("entra-grp-beta-201",),
        ),
        actor="admin@1cloudhub.com",
    )

    # JWT omits groups because user belongs to > 200 Entra groups (has_group_overage=True)
    overage_principal = Principal(
        user_id="user-overage-99",
        roles=("operator",),
        groups=(),
        auth_source="oidc_direct_api",
    )

    # 1. Fail closed when graph_lookup is missing
    with pytest.raises(AuthError) as missing_exc:
        reg.resolve(overage_principal, has_group_overage=True, graph_lookup=None)
    assert missing_exc.value.http_status == 403
    assert missing_exc.value.code == "ONECH_TENANT_GROUP_OVERAGE_UNRESOLVED"

    # 2. Succeeds when Graph lookup returns matching active tenant group
    stub = _StubGraphLookup({"user-overage-99": ("entra-grp-other", "entra-grp-beta-201")})
    assert isinstance(stub, GraphGroupLookup)
    resolved = reg.resolve(overage_principal, has_group_overage=True, graph_lookup=stub)
    assert resolved.tenant_id == "beta-my"
    assert stub.calls == ["user-overage-99"]

    # 3. Fail closed when Graph lookup returns no matching active tenant
    empty_stub = _StubGraphLookup({"user-overage-99": ("entra-grp-unmapped",)})
    with pytest.raises(AuthError) as unmatched_exc:
        reg.resolve(overage_principal, has_group_overage=True, graph_lookup=empty_stub)
    assert unmatched_exc.value.http_status == 403
    assert unmatched_exc.value.code == "ONECH_TENANT_NOT_RESOLVED"


def test_module_helpers_delegate_to_default_registry() -> None:
    reg = registry()
    unique_id = "module-helper-tenant"
    if reg.get(unique_id) is None:
        onboard(
            TenantRecord(
                tenant_id=unique_id,
                name="Module Helper Co",
                entra_groups=("grp-module-helper",),
            ),
            actor="admin@1cloudhub.com",
        )
    principal = Principal(user_id="u-mod", groups=("grp-module-helper",))
    resolved = resolve(principal)
    assert resolved.tenant_id == unique_id
