"""L5a: the shipped alembic migrations isolate tenants on a real Postgres 18 (#37).

Unlike test_db_postgres.py (which proves RLS on a test fixture schema), this runs
`alembic upgrade head` on the production migration chain and checks that the
application role cannot read or write across tenants, or read anything when no
tenant is set.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from testcontainers.postgres import PostgresContainer

from onech.aiapps.db import connect, tenant_scope

# PG18 (uuidv7) + pgvector, matching RDS PostgreSQL 18.3 + pgvector 0.8.1 (docs/versions.md).
PG_IMAGE = "pgvector/pgvector:0.8.1-pg18"


def _with_credentials(dsn: str, username: str, password: str) -> str:
    parsed = urlparse(dsn)
    return urlunparse(
        parsed._replace(netloc=f"{username}:{password}@{parsed.hostname}:{parsed.port}")
    )


def _alembic(repo_root: Path, dsn: str, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": dsn}
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(repo_root / "alembic.ini"), *args],
        cwd=repo_root,
        env=env,
        check=True,
    )


@pytest.mark.integration
def test_shipped_migrations_force_tenant_isolation(repo_root: Path) -> None:
    with PostgresContainer(PG_IMAGE) as pg:
        owner_dsn = pg.get_connection_url(driver=None)
        _alembic(repo_root, owner_dsn, "upgrade", "head")

        with connect(owner_dsn, allow_insecure_local=True) as owner:
            rows = owner.execute(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname IN ('graph_nodes', 'graph_edges') ORDER BY relname"
            ).fetchall()
            assert rows == [("graph_edges", True, True), ("graph_nodes", True, True)]

            role = owner.execute(
                "SELECT rolcanlogin, rolbypassrls, rolsuper FROM pg_roles WHERE rolname = 'onech_app'"
            ).fetchone()
            assert role == (False, False, False)
            owned = owner.execute(
                "SELECT count(*) FROM pg_tables WHERE tableowner = 'onech_app'"
            ).fetchone()
            assert owned == (0,)

            # FORCE RLS binds the owner too: seed each tenant inside its own scope.
            for tenant in ("tenant-alpha", "tenant-beta"):
                with tenant_scope(owner, tenant):
                    owner.execute(
                        "INSERT INTO graph_nodes (tenant_id, label, name) VALUES (%s, 'invoice', %s)",
                        (tenant, f"{tenant}-inv-1"),
                    )
            with owner.transaction():
                owner.execute("CREATE ROLE lambda_app LOGIN PASSWORD 'lambda_pw' IN ROLE onech_app")

        app_dsn = _with_credentials(owner_dsn, "lambda_app", "lambda_pw")
        with connect(app_dsn, allow_insecure_local=True) as app:
            app.execute("SET ROLE onech_app")

            # No tenant set → zero rows, not every row.
            assert app.execute("SELECT name FROM graph_nodes").fetchall() == []

            with tenant_scope(app, "tenant-alpha"):
                assert app.execute("SELECT name FROM graph_nodes").fetchall() == [
                    ("tenant-alpha-inv-1",)
                ]

            with tenant_scope(app, "tenant-beta"):
                assert app.execute("SELECT name FROM graph_nodes").fetchall() == [
                    ("tenant-beta-inv-1",)
                ]

            # Cross-tenant write is rejected by WITH CHECK.
            with (
                pytest.raises(psycopg.errors.InsufficientPrivilege),
                tenant_scope(app, "tenant-alpha"),
            ):
                app.execute(
                    "INSERT INTO graph_nodes (tenant_id, label, name) VALUES ('tenant-beta', 'invoice', 'evil')"
                )

            # Write with no tenant is rejected too.
            with pytest.raises(psycopg.errors.InsufficientPrivilege), app.transaction():
                app.execute(
                    "INSERT INTO graph_nodes (tenant_id, label, name) VALUES ('tenant-beta', 'x', 'y')"
                )

            # DML only: no DDL.
            with pytest.raises(psycopg.errors.InsufficientPrivilege), app.transaction():
                app.execute("ALTER TABLE graph_nodes DISABLE ROW LEVEL SECURITY")

        # Downgrade to 0001 removes the policies cleanly.
        _alembic(repo_root, owner_dsn, "downgrade", "0001_init_pgvector_and_graph")
        with connect(owner_dsn, allow_insecure_local=True) as owner:
            rows = owner.execute(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'graph_nodes'"
            ).fetchone()
            assert rows == (False, False)
