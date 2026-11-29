"""Database runtime primitives (`onech.aiapps.db`, node `M1-DB`)."""

from __future__ import annotations

from onech.aiapps.db.connection import (
    after_restore,
    before_snapshot,
    connect,
    register_after_restore_hook,
    register_before_snapshot_hook,
    tenant_scope,
)
from onech.aiapps.db.migrations import (
    MigrationResult,
    alembic_downgrade,
    alembic_upgrade,
    migrate,
)

__all__ = [
    "MigrationResult",
    "after_restore",
    "alembic_downgrade",
    "alembic_upgrade",
    "before_snapshot",
    "connect",
    "migrate",
    "register_after_restore_hook",
    "register_before_snapshot_hook",
    "tenant_scope",
]
