"""Enforce pooled-tenancy isolation: FORCE ROW LEVEL SECURITY + split app role.

ADR 0001 / AGENTS.md §3: the pooled Data Plane isolates tenants with `tenant_id`,
`FORCE ROW LEVEL SECURITY` and a fail-closed policy keyed on the transaction-local
`app.tenant_id` set by `onech.aiapps.db.tenant_scope()`. Application traffic runs as
`onech_app` (NOBYPASSRLS, owns no tables); migrations run as the table owner
(`migrator`), which FORCE RLS also binds.

- Every table in TENANT_TABLES gets ENABLE + FORCE RLS and one policy. An unset or
  empty `app.tenant_id` compares as NULL, so it returns zero rows and rejects writes.
- `onech_app` is a NOLOGIN group role. Infra grants it to the Lambda's login user
  (IAM auth or Secrets Manager user); it gets DML only, never DDL or ownership.

Revision ID: 0002_tenant_rls_and_roles
Revises: 0001_init_pgvector_and_graph
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_tenant_rls_and_roles"
down_revision: str | Sequence[str] | None = "0001_init_pgvector_and_graph"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "onech_app"

# Every table with a tenant_id column. tests/unit/test_migrations_rls.py fails if a
# migration creates a tenant_id table that is not listed here.
TENANT_TABLES: tuple[str, ...] = ("graph_nodes", "graph_edges")

_TENANT_PREDICATE = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')"


def upgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                CREATE ROLE {APP_ROLE} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
            END IF;
        END
        $$
        """
    )
    # Fail the migration if a pre-existing role could bypass RLS. (ALTER ROLE can't fix it
    # here: on RDS the migrator isn't a superuser and may not change those attributes.)
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_roles
                WHERE rolname = '{APP_ROLE}' AND (rolsuper OR rolbypassrls)
            ) THEN
                RAISE EXCEPTION 'role {APP_ROLE} must be NOSUPERUSER NOBYPASSRLS';
            END IF;
        END
        $$
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")

    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            f"USING ({_TENANT_PREDICATE}) WITH CHECK ({_TENANT_PREDICATE})"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO {APP_ROLE}")


def downgrade() -> None:
    for table in TENANT_TABLES:
        op.execute(f"REVOKE ALL ON TABLE {table} FROM {APP_ROLE}")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE}")
    # Keep the role itself: other databases on the instance may still reference it, and
    # DROP ROLE fails while any grant remains. Drop it manually when decommissioning.
