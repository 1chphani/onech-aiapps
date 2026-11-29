"""Copier v9 render tests for Phase 2A recipes (`website-chatbot` & `data-chat`)."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

import copier
import jsonschema
import pytest
import yaml

from onech.aiapps.config import load as load_onech_config

REPO_ROOT = Path(__file__).resolve().parents[2]
ONECH_SCHEMA_PATH = REPO_ROOT / "contracts" / "v1" / "onech.schema.json"

FORBIDDEN_INTERNAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"1cloudhub\.com", re.IGNORECASE),
    re.compile(r"onech\.1cloudhub", re.IGNORECASE),
    re.compile(r"telemetry\.1cloudhub", re.IGNORECASE),
    re.compile(r"registry\.1cloudhub", re.IGNORECASE),
    re.compile(r"internal\.1cloudhub", re.IGNORECASE),
)


def _validate_onech_schema(raw: dict[str, Any]) -> None:
    schema = json.loads(ONECH_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(raw), key=lambda err: list(err.path))
    assert not errors, "onech.schema.json violations: " + "; ".join(
        f"{'.'.join(str(p) for p in err.path) or '<root>'}: {err.message}" for err in errors
    )


def _imported_modules(tree: ast.AST) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def _assert_eject_ready(project_dir: Path) -> None:
    for file_path in sorted(project_dir.rglob("*")):
        if not file_path.is_file():
            continue
        content = file_path.read_text(encoding="utf-8")
        for pattern in FORBIDDEN_INTERNAL_PATTERNS:
            assert pattern.search(content) is None, (
                f"Rendered file {file_path.relative_to(project_dir)} contains forbidden internal URL"
            )


@pytest.mark.parametrize(
    ("recipe_name", "extra_data", "expected_symbol"),
    [
        (
            "website-chatbot",
            {"vectors": "s3_vectors", "kb_id": "acme-web-kb"},
            "kb_tool",
        ),
        (
            "website-chatbot",
            {"profile": "strict", "tenancy_mode": "single", "vectors": "pgvector"},
            "kb_tool",
        ),
        (
            "data-chat",
            {"allowed_schema": "analytics"},
            "sql_tool",
        ),
        (
            "data-chat",
            {"profile": "strict", "tenancy_mode": "multi_company", "allowed_schema": "reporting"},
            "sql_tool",
        ),
    ],
    ids=[
        "website-chatbot-default",
        "website-chatbot-strict-single",
        "data-chat-default",
        "data-chat-strict-multi",
    ],
)
def test_render_phase2_recipes(
    tmp_path: Path,
    recipe_name: str,
    extra_data: dict[str, Any],
    expected_symbol: str,
) -> None:
    """Render Phase 2A Copier recipes and verify schema, AST, AGENTS.md budget, and ejectability."""
    recipe_dir = REPO_ROOT / "recipes" / recipe_name
    out = tmp_path / recipe_name

    answers: dict[str, Any] = {
        "customer": "acme-corp",
        "aws_account_id": "123456789012",
        "region": "ap-southeast-1",
        "profile": "standard",
        "tenancy_mode": "pooled",
        **extra_data,
    }
    copier.run_copy(
        str(recipe_dir),
        str(out),
        data=answers,
        defaults=True,
        overwrite=True,
        unsafe=False,
    )

    for rel in ("onech.yaml", "app/handler.py", "AGENTS.md"):
        assert (out / rel).is_file(), f"Missing rendered file: {rel}"

    # 1. onech.yaml validates against contracts/v1/onech.schema.json and config.load()
    onech_yaml_path = out / "onech.yaml"
    raw_cfg: dict[str, Any] = yaml.safe_load(onech_yaml_path.read_text(encoding="utf-8"))
    _validate_onech_schema(raw_cfg)

    cfg = load_onech_config(onech_yaml_path)
    assert cfg.customer == "acme-corp"
    assert cfg.aiapps.region == "ap-southeast-1"
    assert cfg.aiapps.tenancy.mode == answers["tenancy_mode"]
    assert cfg.aiapps.apps[0].recipe == recipe_name

    # 2. app/handler.py parses cleanly and imports onech.aiapps.agents + expected tool helper
    handler_src = (out / "app" / "handler.py").read_text(encoding="utf-8")
    handler_ast = ast.parse(handler_src, filename="app/handler.py")
    imports = _imported_modules(handler_ast)
    assert "onech.aiapps.agents" in imports
    assert "onech.aiapps.api" in imports
    assert "onech.aiapps.auth" in imports
    assert expected_symbol in handler_src

    # 3. AGENTS.md <= 8192 bytes
    agents_bytes = (out / "AGENTS.md").read_bytes()
    assert 0 < len(agents_bytes) <= 8192, f"AGENTS.md exceeds 8192 bytes: {len(agents_bytes)}"

    # 4. Zero 1CloudHub internal URLs/telemetry
    _assert_eject_ready(out)
