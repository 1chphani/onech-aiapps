"""L3 CLI 15-code exit matrix validated against `contracts/v1/cli-envelope.schema.json`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import typer
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from typer.testing import CliRunner

from onech.aiapps.errors import ExitCode, OnechError
from onech.aiapps_cli.main import build_app, entry_point, run_with_error_handling


def _envelope_validator(repo_root: Path) -> Draft202012Validator:
    contracts_dir = repo_root / "contracts/v1"
    resources: list[tuple[str, Resource[Any]]] = []
    for schema_path in sorted(contracts_dir.glob("*.schema.json")):
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        res = Resource.from_contents(schema)
        resources.append((schema["$id"], res))
        resources.append((schema_path.name, res))
    registry = Registry().with_resources(resources)
    envelope_schema = json.loads(
        (contracts_dir / "cli-envelope.schema.json").read_text(encoding="utf-8")
    )
    return Draft202012Validator(envelope_schema, registry=registry)


@pytest.mark.parametrize("expected_code", list(ExitCode))
def test_all_15_exit_codes_emit_valid_cli_envelope(
    repo_root: Path, expected_code: ExitCode
) -> None:
    """Exercise all 15 canonical ExitCode values through the shared CLI error handler."""
    validator = _envelope_validator(repo_root)
    runner = CliRunner()
    app = build_app()

    @app.command("_test-exit")
    def _test_exit_cmd() -> None:
        def _action() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            if expected_code == ExitCode.OK:
                return (ExitCode.OK, {"status": "ok"}, None, None)
            if expected_code == ExitCode.INTERRUPTED:
                raise KeyboardInterrupt()
            if expected_code == ExitCode.INTERNAL_ERROR:
                raise RuntimeError("simulated internal failure")
            raise OnechError(
                f"Simulated error for {expected_code.name}.",
                code=f"ONECH_{expected_code.name}",
                exit_code=expected_code,
                remediation="Follow documented remediation.",
            )

        code = run_with_error_handling(
            command="onech aiapps _test-exit",
            output_mode="json",
            fn=_action,
        )
        raise typer.Exit(code=code)

    result = runner.invoke(app, ["_test-exit"])
    assert result.exit_code == int(expected_code)

    envelope = json.loads(result.stdout)
    validator.validate(envelope)
    assert envelope["exit_code"] == int(expected_code)
    assert envelope["ok"] is (expected_code == ExitCode.OK)
    if expected_code == ExitCode.OK:
        assert envelope["error"] is None
    else:
        assert envelope["error"] is not None
        assert envelope["error"]["exit_code"] == int(expected_code)


def test_live_cli_usage_error_maps_click_exit_2_to_64(
    repo_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Invalid CLI flags must map Click/Typer exit 2 -> canonical ExitCode.USAGE (64)."""
    validator = _envelope_validator(repo_root)
    with pytest.raises(SystemExit) as exc_info:
        entry_point(["aiapps", "compose", "--unknown-flag", "--json"])
    assert exc_info.value.code == int(ExitCode.USAGE)

    captured = capsys.readouterr()
    envelope = json.loads(captured.out)
    validator.validate(envelope)
    assert envelope["exit_code"] == 64
    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "ONECH_CLI_USAGE"
    assert "ERROR [ONECH_CLI_USAGE]" in captured.err


def test_live_cli_not_found_exits_3(repo_root: Path, tmp_path: Path) -> None:
    validator = _envelope_validator(repo_root)
    runner = CliRunner()
    app = build_app()
    missing = tmp_path / "does-not-exist.yaml"

    result = runner.invoke(app, ["aiapps", "validate", "--config", str(missing), "--json"])
    assert result.exit_code == int(ExitCode.NOT_FOUND)
    envelope = json.loads(result.stdout)
    validator.validate(envelope)
    assert envelope["exit_code"] == 3
    assert envelope["error"]["code"] == "ONECH_CONFIG_NOT_FOUND"
