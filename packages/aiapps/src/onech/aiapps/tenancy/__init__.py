"""Pooled ControlPlane tenancy registry and Entra group resolution (`onech.aiapps.tenancy`)."""

from __future__ import annotations

from onech.aiapps.tenancy.registry import (
    GraphGroupLookup,
    TenantAuditEvent,
    TenantRecord,
    TenantRegistry,
    TenantStatus,
    onboard,
    registry,
    resolve,
)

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
