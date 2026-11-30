"""Static guard: every pooled-tenancy table gets FORCE ROW LEVEL SECURITY (#37).

Runs offline (no Postgres). Any alembic migration that creates a table with a
`tenant_id` column must have that table listed in 0002's TENANT_TABLES, which
enables and forces RLS with a fail-closed policy. The live behaviour is covered by
tests/integration/test_rls_migrations.py.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

import pytest

_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?P<name>[a-z_][a-z0-9_]*)\s*\((?P<body>.*?)\)\s*(?:\"\"\"|;|$)",
    re.IGNORECASE | re.DOTALL,
)


def _load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def versions_dir(repo_root: Path) -> Path:
    return repo_root / "migrations" / "versions"


@pytest.fixture(scope="module")
def rls_module(versions_dir: Path) -> ModuleType:
    return _load(versions_dir / "0002_tenant_rls_and_roles.py")


def _tenant_tables_created(versions_dir: Path) -> set[str]:
    tables: set[str] = set()
    for path in sorted(versions_dir.glob("[0-9][0-9][0-9][0-9]_*.py")):
        for match in _CREATE_TABLE_RE.finditer(path.read_text(encoding="utf-8")):
            if re.search(r"\btenant_id\b", match.group("body")):
                tables.add(match.group("name").lower())
    return tables


def test_every_tenant_table_is_forced_under_rls(versions_dir: Path, rls_module: ModuleType) -> None:
    created = _tenant_tables_created(versions_dir)
    assert {"graph_nodes", "graph_edges"} <= created, "parser no longer sees the 0001 tables"
    missing = created - set(rls_module.TENANT_TABLES)
    assert not missing, (
        f"tables with tenant_id but no FORCE RLS policy: {sorted(missing)}; "
        "add them to TENANT_TABLES in a migration"
    )


def test_rls_migration_chain_and_policy_shape(rls_module: ModuleType) -> None:
    assert rls_module.down_revision == "0001_init_pgvector_and_graph"
    statements: list[str] = []

    class _Op:
        @staticmethod
        def execute(sql: str) -> None:
            statements.append(" ".join(sql.split()))

    rls_module.op = _Op()  # type: ignore[attr-defined]
    rls_module.upgrade()
    sql = "\n".join(statements)

    assert "NOBYPASSRLS" in sql
    assert "BYPASSRLS" not in sql.replace("NOBYPASSRLS", "")
    assert re.search(r"CREATE ROLE onech_app NOLOGIN", sql)
    assert "OWNER TO onech_app" not in sql, "app role must own no tables"
    for table in rls_module.TENANT_TABLES:
        assert f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY" in sql
        assert f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY" in sql
        policy = next(
            s for s in statements if s.startswith(f"CREATE POLICY {table}_tenant_isolation")
        )
        # Fail closed: unset/empty app.tenant_id must compare as NULL on read and write.
        expected = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')"
        assert f"USING ({expected})" in policy
        assert f"WITH CHECK ({expected})" in policy
        grant = f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO onech_app"
        assert grant in sql
    assert not re.search(r"GRANT\s+(ALL|CREATE|TRUNCATE)", sql), "app role gets DML only"
