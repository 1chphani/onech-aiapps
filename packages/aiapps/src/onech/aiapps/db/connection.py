"""PostgreSQL connection, SnapStart lifecycle hooks, and tenant RLS scoping (`M1-DB`)."""

from __future__ import annotations

import os
import weakref
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import Any
from urllib.parse import parse_qs, urlparse

import psycopg

from onech.aiapps.errors import AuthError, ConfigError

__all__ = [
    "after_restore",
    "before_snapshot",
    "connect",
    "register_after_restore_hook",
    "register_before_snapshot_hook",
    "tenant_scope",
]

_INSECURE_SSL_MODES: frozenset[str] = frozenset({"disable", "allow", "prefer"})
_TRACKED_CONNECTIONS: weakref.WeakSet[psycopg.Connection[Any]] = weakref.WeakSet()
_BEFORE_SNAPSHOT_HOOKS: list[Callable[[], None]] = []
_AFTER_RESTORE_HOOKS: list[Callable[[], None]] = []


def _normalize_dsn(dsn: str) -> str:
    """Normalize SQLAlchemy-style psycopg URLs to standard libpq PostgreSQL URIs."""
    stripped = dsn.strip()
    if stripped.startswith("postgresql+psycopg://"):
        return stripped.replace("postgresql+psycopg://", "postgresql://", 1)
    return stripped


def _extract_sslmode(dsn: str) -> str | None:
    """Extract an explicit `sslmode` parameter from a URI or libpq conninfo string."""
    if "://" in dsn:
        parsed = urlparse(dsn)
        values = parse_qs(parsed.query).get("sslmode")
        return values[-1].strip().lower() if values else None

    for token in dsn.split():
        if token.startswith("sslmode="):
            return token.split("=", 1)[1].strip().strip("'\"").lower()
    return None


def connect(
    dsn: str | None = None,
    *,
    autocommit: bool = False,
    allow_insecure_local: bool = False,
) -> psycopg.Connection[Any]:
    """Open a `psycopg` 3 PostgreSQL connection with `sslmode=require` by default.

    Parameters
    ----------
    dsn:
        PostgreSQL connection URI or libpq conninfo string. Falls back to `DATABASE_URL`.
    autocommit:
        Whether to enable autocommit on the returned connection.
    allow_insecure_local:
        Permit non-TLS connections (for local development or Postgres testcontainers only).
    """
    raw_dsn = dsn if dsn is not None else os.environ.get("DATABASE_URL")
    if raw_dsn is None or not raw_dsn.strip():
        raise ConfigError(
            "Database DSN is missing; pass `dsn` or set `DATABASE_URL`.",
            code="ONECH_DB_DSN_MISSING",
            remediation="Provide a PostgreSQL DSN via `dsn=` or the `DATABASE_URL` environment variable.",
            doc_path="docs/spec.md",
        )

    normalized = _normalize_dsn(raw_dsn)
    explicit_sslmode = _extract_sslmode(normalized)

    if not allow_insecure_local:
        if explicit_sslmode in _INSECURE_SSL_MODES:
            raise ConfigError(
                f"Insecure sslmode={explicit_sslmode!r} is forbidden unless allow_insecure_local=True.",
                code="ONECH_DB_SSL_REQUIRED",
                valid_values=["require", "verify-ca", "verify-full"],
                remediation="Use sslmode=require (or verify-full) for RDS PostgreSQL connections.",
                doc_path="docs/spec.md",
            )
        conn: psycopg.Connection[Any] = (
            psycopg.connect(normalized, autocommit=autocommit)
            if explicit_sslmode is not None
            else psycopg.connect(normalized, autocommit=autocommit, sslmode="require")
        )
    else:
        conn = psycopg.connect(normalized, autocommit=autocommit)

    _TRACKED_CONNECTIONS.add(conn)
    return conn


@contextmanager
def tenant_scope(
    conn: psycopg.Connection[Any],
    tenant_id: str | None,
) -> Generator[psycopg.Connection[Any]]:
    """Open a transaction-scoped tenant context via `set_config('app.tenant_id', ..., true)`.

    Rejects `None` or blank `tenant_id` with HTTP 403 (`AuthError`) so pooled
    `FORCE ROW LEVEL SECURITY` policies never run with a `NULL` or empty tenant.
    """
    if tenant_id is None or not tenant_id.strip():
        raise AuthError(
            "tenant_id must be a non-empty string; NULL or blank tenant is denied.",
            code="ONECH_TENANT_REQUIRED",
            http_status=403,
            remediation="Pass a validated non-empty tenant_id from the authenticated Principal.",
            doc_path="decisions/0001-pooled-control-plane-default.md",
        )

    normalized_tenant = tenant_id.strip()
    with conn.transaction():
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (normalized_tenant,))
        try:
            yield conn
        finally:
            if (
                not conn.closed
                and conn.info.transaction_status == psycopg.pq.TransactionStatus.INTRANS
            ):
                conn.execute("SELECT set_config('app.tenant_id', '', true)")


def register_before_snapshot_hook(hook: Callable[[], None]) -> None:
    """Register a callback invoked during Lambda SnapStart `before_snapshot`."""
    _BEFORE_SNAPSHOT_HOOKS.append(hook)


def register_after_restore_hook(hook: Callable[[], None]) -> None:
    """Register a callback invoked during Lambda SnapStart `after_restore`."""
    _AFTER_RESTORE_HOOKS.append(hook)


def before_snapshot() -> None:
    """Close tracked DB connections and run registered SnapStart pre-snapshot hooks."""
    for hook in list(_BEFORE_SNAPSHOT_HOOKS):
        hook()
    for conn in list(_TRACKED_CONNECTIONS):
        if not conn.closed:
            conn.close()
    _TRACKED_CONNECTIONS.clear()


def after_restore() -> None:
    """Clear stale connection references and run registered SnapStart post-restore hooks."""
    _TRACKED_CONNECTIONS.clear()
    for hook in list(_AFTER_RESTORE_HOOKS):
        hook()
