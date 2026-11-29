"""CLI tests for Phase 2/3 subcommands (`mcp`, `ontology`, `feedback`)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from typer.testing import CliRunner

from onech.aiapps.errors import ExitCode
from onech.aiapps_cli.main import build_app, entry_point


def _envelope_validator(repo_root: Path) -> Any:
    contracts_dir = repo_root / "contracts/v1"
    resources: list[tuple[str, Resource[Any]]] = []
    for schema_path in sorted(contracts_dir.glob("*.schema.json")):
        schema: Any = json.loads(schema_path.read_text(encoding="utf-8"))
        res: Resource[Any] = Resource.from_contents(schema)
        resources.append((schema["$id"], res))
        resources.append((schema_path.name, res))
    registry: Registry[Any] = Registry()
    registry = registry.with_resources(resources)
    envelope_schema: Any = json.loads(
        (contracts_dir / "cli-envelope.schema.json").read_text(encoding="utf-8")
    )
    return Draft202012Validator(envelope_schema, registry=registry)


def test_help_fast_path_lists_phase23_subcommands(capsys: pytest.CaptureFixture[str]) -> None:
    start = time.perf_counter()
    entry_point(["aiapps", "--help"])
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    captured = capsys.readouterr()
    assert elapsed_ms < 100.0, f"Fast-path --help took {elapsed_ms:.2f} ms (budget < 100 ms)"
    assert "mcp" in captured.out
    assert "ontology" in captured.out
    assert "feedback" in captured.out


def test_mcp_list_tools_json_envelope(repo_root: Path) -> None:
    validator = _envelope_validator(repo_root)
    runner = CliRunner()
    app = build_app()

    result = runner.invoke(app, ["aiapps", "mcp", "list-tools", "--output", "json"])
    assert result.exit_code == int(ExitCode.OK)

    envelope = json.loads(result.stdout)
    validator.validate(envelope)
    assert envelope["ok"] is True
    assert envelope["command"] == "onech aiapps mcp list-tools"
    data = envelope["data"]
    assert data["count"] >= 6
    names = {t["name"] for t in data["tools"]}
    assert {"discover", "deps", "compose", "validate", "preflight", "gate"}.issubset(names)
    assert all(t["annotations"]["readOnlyHint"] is True for t in data["tools"])


def test_mcp_call_valid_tool_and_unknown_tool_error(repo_root: Path) -> None:
    validator = _envelope_validator(repo_root)
    runner = CliRunner()
    app = build_app()

    ok_res = runner.invoke(
        app,
        [
            "aiapps",
            "mcp",
            "call",
            "validate",
            "--args",
            '{"config_path": "onech.yaml"}',
            "--output",
            "json",
        ],
    )
    assert ok_res.exit_code == int(ExitCode.OK)
    ok_env = json.loads(ok_res.stdout)
    validator.validate(ok_env)
    assert ok_env["ok"] is True
    assert ok_env["data"]["tool"] == "validate"
    assert ok_env["data"]["arguments"] == {"config_path": "onech.yaml"}
    assert ok_env["data"]["status"] == "ready"

    err_res = runner.invoke(
        app,
        ["aiapps", "mcp", "call", "nonexistent_tool", "--output", "json"],
    )
    assert err_res.exit_code == int(ExitCode.NOT_FOUND)
    err_env = json.loads(err_res.stdout)
    validator.validate(err_env)
    assert err_env["ok"] is False
    assert err_env["exit_code"] == int(ExitCode.NOT_FOUND)
    assert err_env["error"]["code"] == "ONECH_MCP_TOOL_NOT_FOUND"


def test_ontology_check_valid_and_drift_mismatch_exit_10(repo_root: Path, tmp_path: Path) -> None:
    validator = _envelope_validator(repo_root)
    runner = CliRunner()
    app = build_app()

    ontology_file = tmp_path / "ontology.yaml"
    ontology_file.write_text(
        "\n".join(
            [
                'version: "1.0"',
                "namespace: finance",
                "terms:",
                "  - canonical: Purchase Order",
                "    domain: procurement",
                "    definition: Formal buyer commitment to acquire goods or services.",
                "    synonyms: [PO]",
                "metrics:",
                "  - name: open_po_count",
                "    domain: procurement",
                "    description: Count of open purchase orders for tenant.",
                "    sql: SELECT COUNT(*) FROM purchase_orders WHERE tenant_id = :tenant_id",
                "    unit: count",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    first = runner.invoke(
        app,
        ["aiapps", "ontology", "check", str(ontology_file), "--output", "json"],
    )
    assert first.exit_code == int(ExitCode.OK)
    first_env = json.loads(first.stdout)
    validator.validate(first_env)
    assert first_env["ok"] is True
    schema_hash = first_env["data"]["schema_hash"]
    assert schema_hash.startswith("sha256:")
    assert first_env["data"]["namespace"] == "finance"
    assert first_env["data"]["term_count"] == 1
    assert first_env["data"]["metric_count"] == 1

    # Matching lock-hash passes.
    matched = runner.invoke(
        app,
        [
            "aiapps",
            "ontology",
            "check",
            str(ontology_file),
            "--lock-hash",
            schema_hash,
            "--output",
            "json",
        ],
    )
    assert matched.exit_code == int(ExitCode.OK)
    matched_env = json.loads(matched.stdout)
    validator.validate(matched_env)
    assert matched_env["data"]["drift_checked"] is True
    assert matched_env["data"]["drift_ok"] is True

    # Mismatched lock-hash exits 10 (POLICY_CONFLICT).
    drifted = runner.invoke(
        app,
        [
            "aiapps",
            "ontology",
            "check",
            str(ontology_file),
            "--lock-hash",
            "sha256:" + ("0" * 64),
            "--output",
            "json",
        ],
    )
    assert drifted.exit_code == int(ExitCode.POLICY_CONFLICT)
    assert drifted.exit_code == 10
    drifted_env = json.loads(drifted.stdout)
    validator.validate(drifted_env)
    assert drifted_env["ok"] is False
    assert drifted_env["error"]["code"] == "ONECH_ONTOLOGY_DRIFT_DETECTED"


def test_feedback_cadence_zero_payloads_and_policy_residency(
    repo_root: Path, tmp_path: Path
) -> None:
    validator = _envelope_validator(repo_root)
    runner = CliRunner()
    app = build_app()

    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text("data_residency: region_only\nsector: general\n", encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "aiapps",
            "feedback",
            "cadence",
            "--policy",
            str(policy_file),
            "--model",
            "global.anthropic.claude-sonnet-4-5-20250929-v1:0",
            "--output",
            "json",
        ],
    )
    assert result.exit_code == int(ExitCode.OK)

    envelope = json.loads(result.stdout)
    validator.validate(envelope)
    assert envelope["ok"] is True
    data = envelope["data"]
    assert data["schema_version"] == "onech.evals-cadence/1"
    assert data["data_residency"] == "region_only"
    assert data["total_events"] == 0
    assert data["trace_refs"] == []
    # Residency filter rejects global.* under region_only.
    assert "global.anthropic.claude-sonnet-4-5-20250929-v1:0" in data["rejected_models"]
    # Zero raw or redacted production payloads or subject identifiers.
    assert "payload_text" not in data
    assert "raw_payload" not in data
    assert "redacted_payload" not in data
    assert "subject_id" not in data
