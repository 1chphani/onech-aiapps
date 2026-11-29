"""L5b Copier render tests for `recipes/doc-ai-erp` (`R1-DOC-AI-ERP`)."""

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
from onech.aiapps.evals import golden_set

REPO_ROOT = Path(__file__).resolve().parents[2]
RECIPE_DIR = REPO_ROOT / "recipes" / "doc-ai-erp"
ONECH_SCHEMA_PATH = REPO_ROOT / "contracts" / "v1" / "onech.schema.json"

EXPECTED_FILES: tuple[str, ...] = (
    ".copier-answers.yml",
    "README.md",
    "AGENTS.md",
    "onech.yaml",
    "app/__init__.py",
    "app/handler.py",
    "infra/app.py",
    "evals/starter.golden.yaml",
    ".github/workflows/ci.yml",
)

FORBIDDEN_INTERNAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"1cloudhub\.com", re.IGNORECASE),
    re.compile(r"onech\.1cloudhub", re.IGNORECASE),
    re.compile(r"telemetry\.1cloudhub", re.IGNORECASE),
    re.compile(r"registry\.1cloudhub", re.IGNORECASE),
    re.compile(r"internal\.1cloudhub", re.IGNORECASE),
)


def _render_recipe(dst: Path, *, data: dict[str, Any]) -> Path:
    """Render `recipes/doc-ai-erp` into `dst` using Copier v9."""
    copier.run_copy(
        str(RECIPE_DIR),
        str(dst),
        data=data,
        defaults=True,
        overwrite=True,
        unsafe=False,
    )
    return dst


def _imported_modules(tree: ast.AST) -> set[str]:
    """Collect all imported module names from a Python AST."""
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def _validate_against_onech_schema(raw: dict[str, Any]) -> None:
    """Validate a parsed `onech.yaml` dict against `contracts/v1/onech.schema.json`."""
    schema = json.loads(ONECH_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(raw), key=lambda err: list(err.path))
    assert not errors, "onech.schema.json violations: " + "; ".join(
        f"{'.'.join(str(p) for p in err.path) or '<root>'}: {err.message}" for err in errors
    )


def _assert_eject_ready(project_dir: Path) -> None:
    """Ensure zero 1CloudHub internal URLs or telemetry endpoints in any rendered file."""
    for file_path in sorted(project_dir.rglob("*")):
        if not file_path.is_file():
            continue
        content = file_path.read_text(encoding="utf-8")
        rel = file_path.relative_to(project_dir)
        for pattern in FORBIDDEN_INTERNAL_PATTERNS:
            assert pattern.search(content) is None, (
                f"Rendered file {rel} contains forbidden internal URL/telemetry matching {pattern.pattern!r}"
            )


@pytest.mark.parametrize(
    ("enable_sap", "extra_data"),
    [
        (False, {}),
        (True, {"sap_kind": "s4_odata", "sap_write_mode": "prefill"}),
        (
            True,
            {
                "profile": "strict",
                "tenancy_mode": "single",
                "sap_kind": "ecc_btp_proxy",
                "sap_write_mode": "post",
            },
        ),
    ],
    ids=["no-sap-default", "sap-s4-prefill", "sap-strict-single"],
)
def test_render_doc_ai_erp_recipe(
    tmp_path: Path,
    enable_sap: bool,
    extra_data: dict[str, Any],
) -> None:
    """Render `recipes/doc-ai-erp` and verify schema, AST, AGENTS.md budget, and ejectability."""
    answers: dict[str, Any] = {
        "customer": "acme-logistics",
        "aws_account_id": "123456789012",
        "region": "ap-southeast-1",
        "profile": "standard",
        "tenancy_mode": "pooled",
        "enable_sap": enable_sap,
        **extra_data,
    }
    out = _render_recipe(tmp_path / "rendered", data=answers)

    # 1. All expected files exist
    for rel_path in EXPECTED_FILES:
        assert (out / rel_path).is_file(), f"Missing rendered file: {rel_path}"

    # 2. Rendered onech.yaml passes contracts/v1/onech.schema.json and onech.aiapps.config.load()
    onech_yaml_path = out / "onech.yaml"
    raw_config: dict[str, Any] = yaml.safe_load(onech_yaml_path.read_text(encoding="utf-8"))
    _validate_against_onech_schema(raw_config)

    cfg = load_onech_config(onech_yaml_path)
    assert cfg.customer == "acme-logistics"
    assert cfg.aiapps.region == "ap-southeast-1"
    assert cfg.aiapps.tenancy.mode == answers["tenancy_mode"]
    assert cfg.aiapps.auth.mode == "cognito_native"
    assert cfg.aiapps.llm.models["chat"].id == "anthropic.claude-sonnet-5"

    # 3. Nothing-without-a-requirement SAP gating
    handler_src = (out / "app" / "handler.py").read_text(encoding="utf-8")
    handler_ast = ast.parse(handler_src, filename="app/handler.py")
    handler_imports = _imported_modules(handler_ast)

    if not enable_sap:
        assert "sap" not in raw_config["aiapps"]
        assert cfg.aiapps.sap is None
        assert "onech.aiapps.sap" not in handler_imports
        assert "onech.aiapps.sap" not in handler_src
    else:
        assert "sap" in raw_config["aiapps"]
        assert cfg.aiapps.sap is not None
        assert cfg.aiapps.sap.kind == answers["sap_kind"]
        assert cfg.aiapps.sap.write_mode == answers["sap_write_mode"]
        assert "onech.aiapps.sap" in handler_imports

    # 4. Core runtime imports present in app/handler.py
    for required_mod in (
        "onech.aiapps.api",
        "onech.aiapps.auth",
        "onech.aiapps.hitl",
        "onech.aiapps.jobs",
    ):
        assert required_mod in handler_imports

    # 5. infra/app.py parses cleanly and calls Solution.from_config_file(...)
    infra_src = (out / "infra" / "app.py").read_text(encoding="utf-8")
    infra_ast = ast.parse(infra_src, filename="infra/app.py")
    assert "onech.aiapps_cdk" in _imported_modules(infra_ast)
    assert 'Solution.from_config_file(stack, "acme-logistics", path="onech.yaml")' in infra_src

    # 6. AGENTS.md strictly <= 8192 bytes
    agents_bytes = (out / "AGENTS.md").read_bytes()
    assert 0 < len(agents_bytes) <= 8192, f"AGENTS.md exceeds 8192 bytes: {len(agents_bytes)}"

    # 7. Synthetic starter golden evals are valid YAML, marked synthetic, and load via evals.golden_set()
    golden_path = out / "evals" / "starter.golden.yaml"
    evals_raw: dict[str, Any] = yaml.safe_load(golden_path.read_text(encoding="utf-8"))
    assert evals_raw["synthetic"] is True
    assert len(evals_raw["cases"]) >= 1
    loaded_cases = golden_set(golden_path)
    assert len(loaded_cases) == len(evals_raw["cases"])

    # 8. Offline PR CI runs `onech aiapps gate --mode pr` with zero AWS credentials
    ci_text = (out / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    ci_raw: dict[str, Any] = yaml.safe_load(ci_text)
    assert "offline-pr-gate" in ci_raw["jobs"]
    assert "onech aiapps gate --mode pr" in ci_text
    assert "AWS_ACCESS_KEY_ID" not in ci_text
    assert "aws-actions/configure-aws-credentials" not in ci_text

    # 9. Zero 1CloudHub internal URLs/telemetry (eject-ready)
    _assert_eject_ready(out)
