"""Unit tests for `onech.aiapps.generate` (F9-GENERATE)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from onech.aiapps.errors import ExitCode, OnechError
from onech.aiapps.generate import (
    GENERATE_MANIFEST_SCHEMA,
    PROTECTED_PATHS,
    generate_project,
)
from onech.aiapps.validate.checker import MAX_AGENTS_MD_BYTES

FIXED_CLOCK = lambda: datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)  # noqa: E731


def _write_onech_yaml(path: Path, customer: str = "acme") -> Path:
    payload: dict[str, Any] = {
        "version": 1,
        "customer": customer,
        "account_id": "123456789012",
        "aiapps": {
            "profile": "standard",
            "region": "ap-southeast-1",
            "llm": {
                "models": {
                    "chat": {"id": "anthropic.claude-sonnet-5"},
                }
            },
            "apps": [{"recipe": "website-chatbot"}],
        },
    }
    path.write_text(yaml.safe_dump(payload, sort_keys=True), encoding="utf-8")
    return path


def _write_deps_json(path: Path, leaves: list[dict[str, Any]]) -> Path:
    payload: dict[str, Any] = {
        "schema": "onech.deps/1",
        "nodes": [],
        "edges": [],
        "leaves": leaves,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def test_generate_pre_generate_blocker_exits_11(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    onech_path = _write_onech_yaml(tmp_path / "onech.yaml")
    deps_path = _write_deps_json(
        tmp_path / "deps.json",
        [
            {
                "id": "leaf.repo.target",
                "phase": "pre_generate",
                "owner": "customer",
                "status": "unknown",
                "blocking": True,
            },
            {
                "id": "leaf.ci.connection",
                "phase": "pre_generate",
                "owner": "1cloudhub",
                "status": "provided",
                "blocking": True,
            },
        ],
    )

    with pytest.raises(OnechError) as exc_info:
        generate_project(onech_path, deps_path, tmp_path / "out", clock=FIXED_CLOCK)

    err = exc_info.value
    assert err.exit_code == ExitCode.GAPS_FOUND
    assert int(err.exit_code) == 11
    assert "customer" in err.cause
    assert "leaf.repo.target" in err.cause
    assert "1cloudhub" in err.cause
    assert "leaf.ci.connection" in err.cause


def test_generate_pre_deploy_blockers_do_not_block_generate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    onech_path = _write_onech_yaml(tmp_path / "onech.yaml")
    deps_path = _write_deps_json(
        tmp_path / "deps.json",
        [
            {
                "id": "leaf.repo.target",
                "phase": "pre_generate",
                "owner": "customer",
                "status": "verified",
                "blocking": True,
            },
            {
                "id": "leaf.network.vpc",
                "phase": "pre_deploy",
                "owner": "customer",
                "status": "unknown",
                "blocking": True,
            },
            {
                "id": "leaf.sap.endpoint_secret",
                "phase": "pre_deploy",
                "owner": "customer",
                "status": "unknown",
                "blocking": True,
            },
        ],
    )
    out_dir = tmp_path / "generated"

    res = generate_project(onech_path, deps_path, out_dir, clock=FIXED_CLOCK)
    assert res.exit_code == 0
    assert res.schema == GENERATE_MANIFEST_SCHEMA
    assert res.dry_run is False
    assert (out_dir / "CODEOWNERS").is_file()
    assert (out_dir / ".gitleaks.toml").is_file()
    assert (out_dir / ".github" / "branch-protection.json").is_file()
    assert (out_dir / "AGENTS.md").is_file()
    assert (out_dir / "generate-manifest.json").is_file()


def test_generate_refuses_aws_execution_env_exit_12(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AWS_EXECUTION_ENV", "AWS_Lambda_python3.14")
    onech_path = _write_onech_yaml(tmp_path / "onech.yaml")
    deps_path = _write_deps_json(tmp_path / "deps.json", [])

    with pytest.raises(OnechError) as exc_info:
        generate_project(onech_path, deps_path, tmp_path / "out", clock=FIXED_CLOCK)

    assert exc_info.value.exit_code == ExitCode.REFUSED_CONTEXT
    assert int(exc_info.value.exit_code) == 12


def test_generate_dry_run_writes_zero_files_and_matches_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    onech_path = _write_onech_yaml(tmp_path / "onech.yaml")
    deps_path = _write_deps_json(
        tmp_path / "deps.json",
        [
            {
                "id": "leaf.repo.target",
                "phase": "pre_generate",
                "owner": "customer",
                "status": "waived",
                "blocking": True,
            }
        ],
    )
    out_dir = tmp_path / "dry_out"

    dry = generate_project(onech_path, deps_path, out_dir, dry_run=True, clock=FIXED_CLOCK)
    assert dry.exit_code == 0
    assert dry.dry_run is True
    assert dry.written_files == ()
    assert len(dry.planned_files) > 0
    assert "generate-manifest.json" in dry.planned_files
    assert not out_dir.exists()

    real = generate_project(onech_path, deps_path, out_dir, dry_run=False, clock=FIXED_CLOCK)
    assert real.exit_code == 0
    assert real.written_files == dry.planned_files
    assert real.content_hash == dry.content_hash


def test_generate_governance_files_and_deterministic_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    onech_path = _write_onech_yaml(tmp_path / "onech.yaml")
    deps_path = _write_deps_json(tmp_path / "deps.json", [])

    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"

    r1 = generate_project(onech_path, deps_path, out1, clock=FIXED_CLOCK)
    r2 = generate_project(onech_path, deps_path, out2, clock=FIXED_CLOCK)

    # Deterministic content_hash across two runs
    assert r1.content_hash == r2.content_hash
    assert r1.content_hash.startswith("sha256:")

    # CODEOWNERS protects all required governance paths
    codeowners = (out1 / "CODEOWNERS").read_text(encoding="utf-8")
    for protected in PROTECTED_PATHS:
        assert f"/{protected}" in codeowners

    # AGENTS.md respects <= 8192 byte budget
    agents_bytes = (out1 / "AGENTS.md").stat().st_size
    assert agents_bytes == r1.agents_md_bytes
    assert agents_bytes <= MAX_AGENTS_MD_BYTES

    # Manifest carries matching content_hash and valid JSON
    manifest = json.loads((out1 / "generate-manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == GENERATE_MANIFEST_SCHEMA
    assert manifest["content_hash"] == r1.content_hash
    assert manifest["customer"] == "acme"

    # Branch protection JSON is valid and enforces gate + CODEOWNERS
    bp = json.loads((out1 / ".github" / "branch-protection.json").read_text(encoding="utf-8"))
    assert bp["required_pull_request_reviews"]["require_code_owner_reviews"] is True
    assert "onech-aiapps-gate" in bp["required_status_checks"]["contexts"]
