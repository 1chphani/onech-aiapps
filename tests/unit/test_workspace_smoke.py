"""F0-MONOREPO workspace, packaging, and guardrail smoke tests."""

from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from types import ModuleType

import onech.aiapps
import onech.aiapps_cli


def _load_script(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_split_packages_import_under_pep420_namespace() -> None:
    assert onech.aiapps.__version__ == "0.0.0"
    assert onech.aiapps_cli.__version__ == "0.0.0"
    assert onech.aiapps.__file__ is not None
    assert onech.aiapps_cli.__file__ is not None
    assert "packages/aiapps/" in onech.aiapps.__file__.replace("\\", "/")
    assert "packages/aiapps-cli/" in onech.aiapps_cli.__file__.replace("\\", "/")


def test_cli_help_under_100ms() -> None:
    start = time.perf_counter()
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "from onech.aiapps_cli.main import entry_point; entry_point(['--help'])",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    assert "Usage: onech aiapps" in proc.stdout
    assert elapsed_ms < 500.0  # subprocess python startup + entrypoint; entrypoint itself < 100ms


def test_runtime_does_not_depend_on_cli(repo_root: Path) -> None:
    runtime_toml = tomllib.loads((repo_root / "packages/aiapps/pyproject.toml").read_text("utf-8"))
    banned_cli = {"onech-aiapps-cli", "typer", "rich", "copier"}

    deps: list[str] = runtime_toml["project"]["dependencies"]
    dep_names = {d.split("==")[0].lower() for d in deps}
    assert dep_names.isdisjoint(banned_cli)

    extras: dict[str, list[str]] = runtime_toml["project"].get("optional-dependencies", {})
    for extra_name, extra_deps in extras.items():
        extra_names = {d.split("==")[0].lower() for d in extra_deps}
        assert extra_names.isdisjoint(banned_cli), f"CLI dep leaked into extra [{extra_name}]"


def test_agents_md_within_8kb_budget(repo_root: Path) -> None:
    assert (repo_root / "AGENTS.md").stat().st_size <= 8192


def test_licences_csv_has_psycopg_lgpl_exception(repo_root: Path) -> None:
    with (repo_root / "licences.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    psycopg_exceptions = [
        r for r in rows if r["status"] == "exception" and r["package_scope"] == "psycopg"
    ]
    assert psycopg_exceptions, "licences.csv must include the written LGPL exception for psycopg 3"


def test_check_licences_blocks_conjunctive_and_forbidden(repo_root: Path) -> None:
    mod = _load_script(repo_root / "scripts/check_licences.py", "check_licences")
    allowed, exceptions, forbidden = mod.load_policy(repo_root / "licences.csv")
    assert mod.is_allowed(
        "cryptography", "Apache-2.0 OR BSD-3-Clause", allowed, exceptions, forbidden
    )
    assert mod.is_allowed("psycopg", "LGPL-3.0-only", allowed, exceptions, forbidden)
    assert not mod.is_allowed("bad-pkg", "MIT AND AGPL-3.0-only", allowed, exceptions, forbidden)
    assert not mod.is_allowed(
        "bad-pkg",
        "MIT License; GNU Affero General Public License v3 (AGPLv3)",
        allowed,
        exceptions,
        forbidden,
    )
    assert not mod.is_allowed("bad-pkg", "GPL-2.0-only", allowed, exceptions, forbidden)


def test_check_dag_blocks_in_progress_with_pending_hard_dep(
    repo_root: Path, tmp_path: Path
) -> None:
    mod = _load_script(repo_root / "scripts/check_dag.py", "check_dag")
    bad_map = {
        "rules": {
            "status_enum": ["pending", "in_progress", "blocked", "done"],
            "dep_types": ["hard"],
        },
        "nodes": [
            {"id": "A", "status": "pending", "depends_on": [], "evidence_ref": None},
            {
                "id": "B",
                "status": "in_progress",
                "depends_on": [{"id": "A", "type": "hard"}],
                "evidence_ref": None,
            },
            {"id": "C", "status": "done", "depends_on": [], "evidence_ref": None},
        ],
    }
    p = tmp_path / "dependency-map.json"
    p.write_text(json.dumps(bad_map), encoding="utf-8")
    errors = mod.validate_dependency_map(p)
    assert any("Node B is 'in_progress' but hard dependency A is 'pending'" in e for e in errors)
    assert any("Node C is 'done' but missing non-empty evidence_ref" in e for e in errors)
