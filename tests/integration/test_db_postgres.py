"""Integration tests for `onech.aiapps.db` (`M1-DB`) against a Postgres testcontainer."""

from __future__ import annotations

import shutil
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from testcontainers.postgres import PostgresContainer

from onech.aiapps.db import (
    after_restore,
    before_snapshot,
    connect,
    migrate,
    register_after_restore_hook,
    tenant_scope,
)
from onech.aiapps.errors import AuthError, ConfigError, OnechError


def _replace_dsn_credentials(dsn: str, username: str, password: str) -> str:
    parsed = urlparse(dsn)
    netloc = f"{username}:{password}@{parsed.hostname}:{parsed.port}"
    return urlunparse(parsed._replace(netloc=netloc))


@pytest.mark.integration
def test_postgres_migrations_rls_and_tenant_scope(repo_root: Path, tmp_path: Path) -> None:
    fixtures_dir = repo_root / "tests" / "fixtures" / "migrations"
    work_migrations = tmp_path / "migrations"
    shutil.copytree(fixtures_dir, work_migrations)

    with PostgresContainer("postgres:16-alpine") as pg:
        raw_dsn = pg.get_connection_url(driver=None)

        # Default connect() rejects explicit insecure sslmode unless allow_insecure_local=True.
        with pytest.raises(ConfigError) as exc_ssl:
            connect(f"{raw_dsn}?sslmode=disable", allow_insecure_local=False)
        assert exc_ssl.value.code == "ONECH_DB_SSL_REQUIRED"

        with connect(raw_dsn, allow_insecure_local=True) as conn:
            # 1. Apply up + seed
            res_up = migrate(conn, work_migrations, direction="up", apply_seeds=True)
            assert res_up.applied == ("0001",)
            assert res_up.seeds_applied == ("0001",)
            assert res_up.skipped == ()

            # 2. Idempotent re-run
            res_rerun = migrate(conn, work_migrations, direction="up", apply_seeds=True)
            assert res_rerun.applied == ()
            assert res_rerun.seeds_applied == ()
            assert res_rerun.skipped == ("0001",)

            # 3. Checksum drift detection
            up_file = work_migrations / "0001_init.up.sql"
            original_sql = up_file.read_text(encoding="utf-8")
            up_file.write_text(original_sql + "\n-- drift\n", encoding="utf-8")
            with pytest.raises(OnechError) as exc_drift:
                migrate(conn, work_migrations, direction="up")
            assert exc_drift.value.code == "ONECH_MIGRATION_CHECKSUM_DRIFT"
            assert exc_drift.value.http_status == 409
            up_file.write_text(original_sql, encoding="utf-8")

            # 4. tenant_scope rejects None and blank tenant_id with 403
            for bad_tenant in (None, "", "   "):
                with pytest.raises(AuthError) as exc_tenant, tenant_scope(conn, bad_tenant):
                    pass
                assert exc_tenant.value.http_status == 403
                assert exc_tenant.value.code == "ONECH_TENANT_REQUIRED"

            # 5. tenant_scope sets app.tenant_id locally and resets on transaction exit
            with tenant_scope(conn, "tenant-alpha"):
                val = conn.execute("SELECT current_setting('app.tenant_id', true)").fetchone()
                assert val == ("tenant-alpha",)
            with conn.transaction():
                outside_val = conn.execute(
                    "SELECT current_setting('app.tenant_id', true)"
                ).fetchone()
            assert outside_val in ((None,), ("",))

            # 6. Create NOBYPASSRLS application role to verify FORCE ROW LEVEL SECURITY
            with conn.transaction():
                conn.execute(
                    "CREATE ROLE onech_app LOGIN PASSWORD 'app_secret_pw' "
                    "NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
                )
                conn.execute("GRANT USAGE ON SCHEMA public TO onech_app")
                conn.execute(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE tenant_items TO onech_app"
                )

            app_dsn = _replace_dsn_credentials(raw_dsn, "onech_app", "app_secret_pw")
            with connect(app_dsn, allow_insecure_local=True) as app_conn:
                # NULL / unset tenant MUST return 0 rows!
                no_tenant_rows = app_conn.execute("SELECT id FROM tenant_items").fetchall()
                assert no_tenant_rows == []

                # tenant-alpha sees ONLY tenant-alpha rows
                with tenant_scope(app_conn, "tenant-alpha"):
                    alpha_rows = app_conn.execute(
                        "SELECT id, tenant_id FROM tenant_items ORDER BY id"
                    ).fetchall()
                    assert alpha_rows == [("item-alpha-1", "tenant-alpha")]

                # tenant-beta sees ONLY tenant-beta rows
                with tenant_scope(app_conn, "tenant-beta"):
                    beta_rows = app_conn.execute(
                        "SELECT id, tenant_id FROM tenant_items ORDER BY id"
                    ).fetchall()
                    assert beta_rows == [("item-beta-1", "tenant-beta")]

                # Cross-tenant write attempt inside tenant-alpha scope is blocked by RLS WITH CHECK
                with (
                    pytest.raises(psycopg.errors.InsufficientPrivilege),
                    tenant_scope(app_conn, "tenant-alpha"),
                ):
                    app_conn.execute(
                        "INSERT INTO tenant_items (id, tenant_id, title) "
                        "VALUES ('item-evil', 'tenant-beta', 'Cross-tenant write')"
                    )

            # 7. Roll back migration cleanly
            res_down = migrate(conn, work_migrations, direction="down")
            assert res_down.applied == ("0001",)
            exists = conn.execute("SELECT to_regclass('public.tenant_items')").fetchone()
            assert exists == (None,)

        # 8. SnapStart hooks close tracked connections cleanly
        snap_conn = connect(raw_dsn, allow_insecure_local=True)
        restored: list[bool] = []
        register_after_restore_hook(lambda: restored.append(True))
        assert not snap_conn.closed
        before_snapshot()
        assert snap_conn.closed
        after_restore()
        assert restored == [True]
