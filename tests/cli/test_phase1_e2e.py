"""End-to-end Stage 0 -> Gate CLI golden flow and < 100ms --help performance test."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from typer.testing import CliRunner

from onech.aiapps_cli.main import build_app

FIXED_TS = "2026-11-29T12:00:00Z"


def _envelope_validator(repo_root: Path) -> Draft202012Validator:
    contracts_dir = repo_root / "contracts/v1"
    resources: list[tuple[str, Resource[Any]]] = []
    for schema_path in sorted(contracts_dir.glob("*.schema.json")):
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        res = Resource.from_contents(schema)
        resources.append((schema["$id"], res))
        resources.append((schema_path.name, res))
    reg = Registry().with_resources(resources)
    envelope_schema = json.loads(
        (contracts_dir / "cli-envelope.schema.json").read_text(encoding="utf-8")
    )
    return Draft202012Validator(envelope_schema, registry=reg)


def _assert_valid_json_envelope(
    raw_stdout: str,
    validator: Draft202012Validator,
    *,
    expected_command: str,
) -> dict[str, Any]:
    envelope: dict[str, Any] = json.loads(raw_stdout)
    validator.validate(envelope)
    assert envelope["command"] == expected_command
    assert envelope["ok"] is True
    assert envelope["exit_code"] == 0
    assert str(envelope["content_hash"]).startswith("sha256:")
    return envelope


def test_phase1_stage0_to_gate_golden_flow(
    repo_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run full Stage 0 -> Stage 1 -> Validate -> Preflight -> Generate -> Eject -> Gate flow."""
    # Strip any ambient AWS credentials to prove offline zero-cred execution.
    for var in (
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_PROFILE",
        "AWS_DEFAULT_PROFILE",
    ):
        monkeypatch.delenv(var, raising=False)

    validator = _envelope_validator(repo_root)
    runner = CliRunner()
    app = build_app()

    # 1. Stage 0: discover --from-file ... --out environment.yaml
    inputs_dir = tmp_path / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    questionnaire = tmp_path / "questionnaire.yaml"
    questionnaire.write_text(
        yaml.safe_dump(
            {
                "region": "ap-southeast-1",
                "aws_account_id": "123456789012",
                "network": {
                    "vpc_id": "vpc-0123456789abcdef0",
                    "private_subnet_ids": ["subnet-0aaa1111", "subnet-0bbb2222"],
                    "egress": "network_firewall",
                },
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    env_yaml_path = inputs_dir / "environment.yaml"

    res_discover = runner.invoke(
        app,
        [
            "aiapps",
            "discover",
            "--from-file",
            str(questionnaire),
            "--out",
            str(env_yaml_path),
            "--clock",
            FIXED_TS,
            "--non-interactive",
            "--output",
            "json",
        ],
    )
    assert res_discover.exit_code == 0, res_discover.stdout
    _assert_valid_json_envelope(
        res_discover.stdout, validator, expected_command="onech aiapps discover"
    )
    assert env_yaml_path.is_file()

    # Prepare remaining Stage 1 inputs alongside discovered environment.yaml
    (inputs_dir / "requirements.yaml").write_text(
        yaml.safe_dump(
            {
                "apps": [{"recipe": "doc-ai-erp", "review": "required"}],
                "languages": ["en"],
                "profile": "standard",
                "repo": {
                    "provider": "github",
                    "url": "https://github.com/acme-sg/doc-ai-erp",
                    "owner": "acme-sg",
                    "visibility": "private",
                    "default_branch": "main",
                },
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    (inputs_dir / "policy.yaml").write_text(
        yaml.safe_dump(
            {
                "data_residency": "region_only",
                "sector": "general",
                "geo_allowed": [],
                "judge_models_allowed": [],
                "models_signed_opt_in": [],
                "models_with_transfer_assessment": [],
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    (inputs_dir / "customer.json").write_text(
        json.dumps(
            {
                "customer_id": "acme-sg",
                "name": "Acme Pte Ltd",
                "aws_account_id": "123456789012",
                "region": "ap-southeast-1",
                "sector": "general",
            },
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    # 2. Stage 1: compose --inputs ... --out build/
    build_dir = tmp_path / "build"
    res_compose = runner.invoke(
        app,
        [
            "aiapps",
            "compose",
            "--inputs",
            str(inputs_dir),
            "--out",
            str(build_dir),
            "--clock",
            FIXED_TS,
            "--non-interactive",
            "--json",
        ],
    )
    assert res_compose.exit_code == 0, res_compose.stdout
    _assert_valid_json_envelope(
        res_compose.stdout, validator, expected_command="onech aiapps compose"
    )
    onech_yaml = build_dir / "onech.yaml"
    deps_json = build_dir / "deps.json"
    assert onech_yaml.is_file()
    assert deps_json.is_file()

    # 3. Validate: validate --config build/onech.yaml --deps build/deps.json
    res_validate = runner.invoke(
        app,
        [
            "aiapps",
            "validate",
            "--config",
            str(onech_yaml),
            "--deps",
            str(deps_json),
            "--json",
        ],
    )
    assert res_validate.exit_code == 0, res_validate.stdout
    val_env = _assert_valid_json_envelope(
        res_validate.stdout, validator, expected_command="onech aiapps validate"
    )
    assert val_env["data"]["valid"] is True

    # 4. Preflight: preflight --config build/onech.yaml --env-file environment.yaml --mode deploy
    res_preflight = runner.invoke(
        app,
        [
            "aiapps",
            "preflight",
            "--config",
            str(onech_yaml),
            "--env-file",
            str(env_yaml_path),
            "--mode",
            "deploy",
            "--json",
        ],
    )
    assert res_preflight.exit_code == 0, res_preflight.stdout
    pre_env = _assert_valid_json_envelope(
        res_preflight.stdout, validator, expected_command="onech aiapps preflight"
    )
    assert pre_env["data"]["passed"] is True
    assert len(pre_env["data"]["checks"]) == 10

    # 5. Generate: generate --config ... --deps ... --template recipes/doc-ai-erp --out generated/
    generated_dir = tmp_path / "generated"
    template_dir = repo_root / "recipes" / "doc-ai-erp"
    res_generate = runner.invoke(
        app,
        [
            "aiapps",
            "generate",
            "--config",
            str(onech_yaml),
            "--deps",
            str(deps_json),
            "--template",
            str(template_dir),
            "--out",
            str(generated_dir),
            "--clock",
            FIXED_TS,
            "--json",
        ],
    )
    assert res_generate.exit_code == 0, res_generate.stdout
    gen_env = _assert_valid_json_envelope(
        res_generate.stdout, validator, expected_command="onech aiapps generate"
    )
    assert (generated_dir / ".copier-answers.yml").is_file()
    assert (generated_dir / "AGENTS.md").is_file()
    assert (generated_dir / "CODEOWNERS").is_file()
    assert gen_env["data"]["agents_md_bytes"] <= 8192

    # 6a. Eject dry-run: exits 0 and preserves .copier-answers.yml
    res_eject_dry = runner.invoke(
        app,
        [
            "aiapps",
            "eject",
            "--dir",
            str(generated_dir),
            "--dry-run",
            "--json",
        ],
    )
    assert res_eject_dry.exit_code == 0, res_eject_dry.stdout
    dry_env = _assert_valid_json_envelope(
        res_eject_dry.stdout, validator, expected_command="onech aiapps eject"
    )
    assert dry_env["data"]["dry_run"] is True
    assert dry_env["data"]["clean"] is True
    assert (generated_dir / ".copier-answers.yml").is_file()

    # 6b. Real eject --force: exits 0 and removes .copier-answers.yml
    res_eject_real = runner.invoke(
        app,
        [
            "aiapps",
            "eject",
            "--dir",
            str(generated_dir),
            "--force",
            "--json",
        ],
    )
    assert res_eject_real.exit_code == 0, res_eject_real.stdout
    eject_env = _assert_valid_json_envelope(
        res_eject_real.stdout, validator, expected_command="onech aiapps eject"
    )
    assert eject_env["data"]["clean"] is True
    assert ".copier-answers.yml" in eject_env["data"]["removed_files"]
    assert not (generated_dir / ".copier-answers.yml").exists()

    # 7. Offline PR gate: gate --mode pr --dir generated/ (zero AWS creds)
    res_gate = runner.invoke(
        app,
        [
            "aiapps",
            "gate",
            "--mode",
            "pr",
            "--dir",
            str(generated_dir),
            "--json",
        ],
    )
    assert res_gate.exit_code == 0, res_gate.stdout
    gate_env = _assert_valid_json_envelope(
        res_gate.stdout, validator, expected_command="onech aiapps gate"
    )
    assert gate_env["data"]["passed"] is True
    assert gate_env["data"]["offline_enforced"] is True

    # Bonus: pricing sync subcommand emits valid envelope
    res_pricing = runner.invoke(
        app,
        [
            "aiapps",
            "pricing",
            "sync",
            "--region",
            "ap-southeast-1",
            "--json",
        ],
    )
    assert res_pricing.exit_code == 0, res_pricing.stdout
    pricing_env = _assert_valid_json_envelope(
        res_pricing.stdout, validator, expected_command="onech aiapps pricing sync"
    )
    assert pricing_env["data"]["region"] == "ap-southeast-1"


def test_venv_onech_aiapps_help_stays_under_100ms(repo_root: Path) -> None:
    """Subprocess timing check: `.venv/bin/onech aiapps --help` must complete in < 100 ms."""
    onech_bin = repo_root / ".venv" / "bin" / "onech"
    assert onech_bin.is_file(), f"Expected installed CLI entrypoint at {onech_bin}"

    # Warm OS page cache once, then measure subprocess wall time.
    subprocess.run([str(onech_bin), "aiapps", "--help"], capture_output=True, text=True, check=True)

    t0 = time.perf_counter()
    proc = subprocess.run(
        [str(onech_bin), "aiapps", "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert "onech aiapps" in proc.stdout
    assert "preflight" in proc.stdout
    assert "generate" in proc.stdout
    assert "eject" in proc.stdout
    assert "gate" in proc.stdout
    assert "pricing" in proc.stdout
    assert elapsed_ms < 100.0, f"`onech aiapps --help` took {elapsed_ms:.1f} ms (>= 100 ms)"
