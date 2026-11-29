"""L3 CLI compose determinism, exit-code artifact contract, --dry-run, and AWS_EXECUTION_ENV tests."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from onech.aiapps.errors import ExitCode
from onech.aiapps_cli.main import build_app, entry_point

FIXED_TS = "2026-11-29T12:00:00Z"


def _write_inputs(
    inputs_dir: Path,
    *,
    include_repo: bool = True,
    visibility: str = "private",
    include_network: bool = True,
) -> None:
    inputs_dir.mkdir(parents=True, exist_ok=True)
    req: dict[str, Any] = {
        "apps": [{"recipe": "doc-ai-erp", "review": "required"}],
        "languages": ["en"],
        "profile": "standard",
    }
    if include_repo:
        req["repo"] = {
            "provider": "github",
            "url": "https://github.com/acme-sg/doc-ai-erp",
            "owner": "acme-sg",
            "visibility": visibility,
            "default_branch": "main",
        }
    env: dict[str, Any] = {
        "region": "ap-southeast-1",
        "aws_account_id": "123456789012",
        "discovery_method": "questionnaire",
        "_source": {"region": "questionnaire", "aws_account_id": "questionnaire"},
    }
    if include_network:
        env["network"] = {
            "vpc_id": "vpc-0123456789abcdef0",
            "private_subnet_ids": ["subnet-0aaa1111", "subnet-0bbb2222"],
            "egress": "network_firewall",
        }
        env["_source"]["network"] = "questionnaire"

    policy = {
        "data_residency": "region_only",
        "sector": "general",
        "geo_allowed": [],
        "judge_models_allowed": [],
        "models_signed_opt_in": [],
        "models_with_transfer_assessment": [],
    }
    customer = {
        "customer_id": "acme-sg",
        "name": "Acme Pte Ltd",
        "aws_account_id": "123456789012",
        "region": "ap-southeast-1",
        "sector": "general",
    }

    (inputs_dir / "requirements.yaml").write_text(
        yaml.safe_dump(req, sort_keys=True), encoding="utf-8"
    )
    (inputs_dir / "environment.yaml").write_text(
        yaml.safe_dump(env, sort_keys=True), encoding="utf-8"
    )
    (inputs_dir / "policy.yaml").write_text(
        yaml.safe_dump(policy, sort_keys=True), encoding="utf-8"
    )
    (inputs_dir / "customer.json").write_text(
        json.dumps(customer, indent=2, sort_keys=True), encoding="utf-8"
    )


def test_compose_run_twice_byte_identical_and_same_content_hash(tmp_path: Path) -> None:
    inputs_dir = tmp_path / "inputs"
    out_a = tmp_path / "out_a"
    out_b = tmp_path / "out_b"
    _write_inputs(inputs_dir)

    runner = CliRunner()
    app = build_app()

    res_a = runner.invoke(
        app,
        [
            "aiapps",
            "compose",
            "--inputs",
            str(inputs_dir),
            "--out",
            str(out_a),
            "--clock",
            FIXED_TS,
            "--output",
            "json",
        ],
    )
    res_b = runner.invoke(
        app,
        [
            "aiapps",
            "compose",
            "--inputs",
            str(inputs_dir),
            "--out",
            str(out_b),
            "--clock",
            FIXED_TS,
            "--output",
            "json",
        ],
    )

    assert res_a.exit_code == 0
    assert res_b.exit_code == 0
    env_a = json.loads(res_a.stdout)
    env_b = json.loads(res_b.stdout)
    assert env_a["content_hash"] == env_b["content_hash"]
    assert env_a["data"]["compose_hash"] == env_b["data"]["compose_hash"]

    expected_files = ["bom.json", "composition.md", "deps.json", "gaps.yaml", "onech.yaml"]
    for fname in expected_files:
        assert (out_a / fname).read_bytes() == (out_b / fname).read_bytes()


def test_compose_public_repo_exits_10_writes_only_composition_md(tmp_path: Path) -> None:
    inputs_dir = tmp_path / "inputs"
    out_dir = tmp_path / "out"
    _write_inputs(inputs_dir, visibility="public")

    runner = CliRunner()
    app = build_app()
    res = runner.invoke(
        app,
        [
            "aiapps",
            "compose",
            "--inputs",
            str(inputs_dir),
            "--out",
            str(out_dir),
            "--clock",
            FIXED_TS,
            "--json",
        ],
    )
    assert res.exit_code == int(ExitCode.POLICY_CONFLICT)
    envelope = json.loads(res.stdout)
    assert envelope["ok"] is False
    assert envelope["exit_code"] == 10
    assert envelope["error"]["code"] == "ONECH_PUBLIC_REPO_FORBIDDEN"
    assert sorted(p.name for p in out_dir.iterdir()) == ["composition.md"]


def test_compose_missing_repo_exits_11_with_gaps(tmp_path: Path) -> None:
    inputs_dir = tmp_path / "inputs"
    out_dir = tmp_path / "out"
    _write_inputs(inputs_dir, include_repo=False)

    runner = CliRunner()
    app = build_app()
    res = runner.invoke(
        app,
        [
            "aiapps",
            "compose",
            "--inputs",
            str(inputs_dir),
            "--out",
            str(out_dir),
            "--clock",
            FIXED_TS,
            "--json",
        ],
    )
    assert res.exit_code == int(ExitCode.GAPS_FOUND)
    envelope = json.loads(res.stdout)
    assert envelope["exit_code"] == 11
    assert envelope["data"]["blocking_count"] >= 1
    assert (out_dir / "onech.yaml").is_file()
    gaps = yaml.safe_load((out_dir / "gaps.yaml").read_text(encoding="utf-8"))
    assert gaps["blocking_count"] >= 1


def test_compose_dry_run_writes_zero_files(tmp_path: Path) -> None:
    inputs_dir = tmp_path / "inputs"
    out_dir = tmp_path / "out"
    _write_inputs(inputs_dir)

    runner = CliRunner()
    app = build_app()
    res = runner.invoke(
        app,
        [
            "aiapps",
            "compose",
            "--inputs",
            str(inputs_dir),
            "--out",
            str(out_dir),
            "--dry-run",
            "--clock",
            FIXED_TS,
            "--json",
        ],
    )
    assert res.exit_code == 0
    envelope = json.loads(res.stdout)
    assert envelope["data"]["dry_run"] is True
    assert envelope["data"]["written_files"] == []
    assert not out_dir.exists()


def test_compose_refuses_aws_execution_env_exit_12(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs_dir = tmp_path / "inputs"
    out_dir = tmp_path / "out"
    _write_inputs(inputs_dir)
    monkeypatch.setenv("AWS_EXECUTION_ENV", "AWS_Lambda_python3.14")

    runner = CliRunner()
    app = build_app()
    res = runner.invoke(
        app,
        [
            "aiapps",
            "compose",
            "--inputs",
            str(inputs_dir),
            "--out",
            str(out_dir),
            "--json",
        ],
    )
    assert res.exit_code == int(ExitCode.REFUSED_CONTEXT)
    envelope = json.loads(res.stdout)
    assert envelope["exit_code"] == 12
    assert envelope["error"]["code"] == "ONECH_REFUSED_CONTEXT"
    assert not out_dir.exists()


def test_help_fast_path_under_100ms(capsys: pytest.CaptureFixture[str]) -> None:
    t0 = time.perf_counter()
    entry_point(["aiapps", "--help"])
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    captured = capsys.readouterr()
    assert "onech aiapps" in captured.out
    assert elapsed_ms < 100.0
