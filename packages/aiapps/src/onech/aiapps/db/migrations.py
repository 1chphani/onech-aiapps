"""Alembic wrapper and deterministic numbered SQL migration/seed runner (`M1-DB`)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import psycopg
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig

from onech.aiapps.errors import ConfigError, ExitCode, OnechError

__all__ = [
    "MigrationResult",
    "alembic_downgrade",
    "alembic_upgrade",
    "migrate",
]

_MIGRATION_FILE_RE = re.compile(
    r"^(?P<version>\d{4})_(?P<name>[a-z0-9_]+)\.(?P<kind>up|down|seed)\.sql$"
)

_CREATE_MIGRATIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS _onech_migrations (
    version TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    checksum_sha256 TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
)
"""


@dataclass(frozen=True, slots=True)
class MigrationResult:
    """Structured outcome of a numbered SQL migration run."""

    direction: Literal["up", "down"]
    applied: tuple[str, ...]
    seeds_applied: tuple[str, ...]
    skipped: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _MigrationSet:
    version: str
    name: str
    up_path: Path | None = None
    down_path: Path | None = None
    seed_path: Path | None = None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _discover_migrations(migrations_dir: Path) -> list[_MigrationSet]:
    if not migrations_dir.exists() or not migrations_dir.is_dir():
        raise ConfigError(
            f"Migrations directory does not exist: {migrations_dir}",
            code="ONECH_MIGRATIONS_DIR_NOT_FOUND",
            remediation="Pass an existing directory containing NNNN_<name>.{up,down}.sql files.",
            doc_path="docs/spec.md",
        )

    grouped: dict[str, dict[str, Any]] = {}
    for entry in sorted(migrations_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_file():
            continue
        match = _MIGRATION_FILE_RE.match(entry.name)
        if not match:
            continue
        version = match.group("version")
        name = match.group("name")
        kind = match.group("kind")
        bucket = grouped.setdefault(
            version,
            {"version": version, "name": name, "up": None, "down": None, "seed": None},
        )
        if bucket["name"] != name:
            raise ConfigError(
                f"Conflicting migration names for version {version}: {bucket['name']!r} vs {name!r}.",
                code="ONECH_MIGRATION_CONFLICT",
                remediation="Use one canonical NNNN_<name> stem per migration version.",
                doc_path="docs/spec.md",
            )
        bucket[kind] = entry

    return [
        _MigrationSet(
            version=version,
            name=str(data["name"]),
            up_path=data["up"],
            down_path=data["down"],
            seed_path=data["seed"],
        )
        for version, data in sorted(grouped.items(), key=lambda item: item[0])
    ]


def migrate(
    conn: psycopg.Connection[Any],
    migrations_dir: str | Path,
    *,
    direction: Literal["up", "down"] = "up",
    target: str | None = None,
    apply_seeds: bool = False,
) -> MigrationResult:
    """Apply or roll back numbered SQL migrations with SHA-256 checksum verification."""
    if direction not in {"up", "down"}:
        raise ConfigError(
            f"Invalid migration direction {direction!r}; expected 'up' or 'down'.",
            code="ONECH_MIGRATION_INVALID_DIRECTION",
            valid_values=["up", "down"],
            doc_path="docs/spec.md",
        )

    migrations = _discover_migrations(Path(migrations_dir))
    by_version = {item.version: item for item in migrations}

    with conn.transaction():
        conn.execute(_CREATE_MIGRATIONS_TABLE_SQL)
        applied_rows = conn.execute(
            "SELECT version, checksum_sha256 FROM _onech_migrations ORDER BY version ASC"
        ).fetchall()
    applied_map: dict[str, str] = {str(row[0]): str(row[1]) for row in applied_rows}

    executed: list[str] = []
    seeds_applied: list[str] = []
    skipped: list[str] = []

    if direction == "up":
        for item in migrations:
            if item.up_path is None:
                raise ConfigError(
                    f"Migration {item.version}_{item.name} is missing its .up.sql file.",
                    code="ONECH_MIGRATION_UP_MISSING",
                    doc_path="docs/spec.md",
                )
            checksum = _sha256_file(item.up_path)
            if item.version in applied_map:
                recorded = applied_map[item.version]
                if recorded != checksum:
                    raise OnechError(
                        f"Checksum drift detected for migration {item.version}_{item.name}: "
                        f"expected {recorded}, found {checksum}.",
                        code="ONECH_MIGRATION_CHECKSUM_DRIFT",
                        exit_code=ExitCode.VERSION_SKEW,
                        http_status=409,
                        remediation="Do not edit already-applied migration files; create a new numbered migration instead.",
                        doc_path="docs/spec.md",
                    )
                skipped.append(item.version)
            else:
                sql = item.up_path.read_text(encoding="utf-8")
                with conn.transaction():
                    conn.execute(sql)  # type: ignore[arg-type]
                    conn.execute(
                        "INSERT INTO _onech_migrations (version, name, checksum_sha256) VALUES (%s, %s, %s)",
                        (item.version, item.name, checksum),
                    )
                    if apply_seeds and item.seed_path is not None:
                        seed_sql = item.seed_path.read_text(encoding="utf-8")
                        conn.execute(seed_sql)  # type: ignore[arg-type]
                        seeds_applied.append(item.version)
                executed.append(item.version)

            if target is not None and item.version == target:
                break
    else:
        for version in sorted(applied_map.keys(), reverse=True):
            if target is not None and version == target:
                break
            item = by_version.get(version)
            if item is None or item.down_path is None:
                raise ConfigError(
                    f"Cannot roll back migration {version}: missing .down.sql file.",
                    code="ONECH_MIGRATION_DOWN_MISSING",
                    remediation="Provide a paired NNNN_<name>.down.sql rollback script.",
                    doc_path="docs/spec.md",
                )
            down_sql = item.down_path.read_text(encoding="utf-8")
            with conn.transaction():
                conn.execute(down_sql)  # type: ignore[arg-type]
                conn.execute("DELETE FROM _onech_migrations WHERE version = %s", (version,))
            executed.append(version)

    return MigrationResult(
        direction=direction,
        applied=tuple(executed),
        seeds_applied=tuple(seeds_applied),
        skipped=tuple(skipped),
    )


def _build_alembic_config(config_path: str | Path, dsn: str | None) -> AlembicConfig:
    path = Path(config_path)
    if not path.exists():
        raise ConfigError(
            f"Alembic config file not found: {path}",
            code="ONECH_ALEMBIC_CONFIG_NOT_FOUND",
            remediation="Pass a valid alembic.ini path.",
            doc_path="docs/spec.md",
        )
    cfg = AlembicConfig(str(path))
    if dsn is not None:
        normalized = (
            dsn.replace("postgresql://", "postgresql+psycopg://", 1)
            if dsn.startswith("postgresql://")
            else dsn
        )
        cfg.set_main_option("sqlalchemy.url", normalized)
    return cfg


def alembic_upgrade(
    revision: str = "head",
    *,
    config_path: str | Path = "alembic.ini",
    dsn: str | None = None,
) -> None:
    """Run Alembic upgrade to `revision` (default `'head'`)."""
    cfg = _build_alembic_config(config_path, dsn)
    alembic_command.upgrade(cfg, revision)


def alembic_downgrade(
    revision: str = "-1",
    *,
    config_path: str | Path = "alembic.ini",
    dsn: str | None = None,
) -> None:
    """Run Alembic downgrade to `revision` (default `'-1'`)."""
    cfg = _build_alembic_config(config_path, dsn)
    alembic_command.downgrade(cfg, revision)
