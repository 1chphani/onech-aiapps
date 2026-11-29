"""Unit tests for `onech.aiapps.gate` (`F10a-GATE-PR`)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from onech.aiapps.errors import ExitCode, PolicyViolationError
from onech.aiapps.gate import GATE_SCHEMA, CommandOutcome, run_gate


class RecordingRunner:
    """Deterministic fake `CommandRunner` recording invoked commands and envs."""

    def __init__(self, fail_substrings: tuple[str, ...] = ()) -> None:
        self.fail_substrings = fail_substrings
        self.calls: list[tuple[tuple[str, ...], Path, dict[str, str]]] = []

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
    ) -> CommandOutcome:
        cmd = tuple(args)
        self.calls.append((cmd, cwd, dict(env)))
        joined = " ".join(cmd)
        if any(token in joined for token in self.fail_substrings):
            return CommandOutcome(returncode=1, stderr=f"simulated failure: {joined}")
        return CommandOutcome(returncode=0, stdout="ok")


def _write_valid_dependency_map(repo: Path) -> None:
    docs = repo / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "rules": {
            "status_enum": ["pending", "in_progress", "blocked", "done"],
            "dep_types": ["hard", "soft", "external", "test"],
        },
        "nodes": [
            {
                "id": "N1",
                "status": "done",
                "depends_on": [],
                "evidence_ref": "PR #1",
            },
            {
                "id": "N2",
                "status": "in_progress",
                "depends_on": [{"id": "N1", "type": "hard"}],
                "evidence_ref": None,
            },
        ],
    }
    (docs / "dependency-map.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _seed_healthy_repo(repo: Path) -> None:
    (repo / "AGENTS.md").write_text("# AGENTS\nShort contract.\n", encoding="utf-8")
    _write_valid_dependency_map(repo)
    scripts = repo / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "check-design-tokens.sh").write_text(
        "#!/usr/bin/env bash\nexit 0\n", encoding="utf-8"
    )
    (scripts / "build_spec_index.py").write_text("print('ok')\n", encoding="utf-8")
    (scripts / "build_code_index.py").write_text("print('ok')\n", encoding="utf-8")
    (repo / ".copier-answers.yml").write_text("_commit: v1.0.0\n", encoding="utf-8")
    (repo / "tests").mkdir(exist_ok=True)


def test_pr_gate_passes_offline_with_zero_aws_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    _seed_healthy_repo(tmp_path)

    runner = RecordingRunner()
    report = run_gate(tmp_path, mode="pr", command_runner=runner)

    assert report.schema == GATE_SCHEMA
    assert report.mode == "pr"
    assert report.offline_enforced is True
    assert report.passed is True
    assert report.exit_code == ExitCode.OK
    assert all(c.status == "pass" for c in report.checks)

    # Verify offline env enforced on every subprocess invocation.
    assert len(runner.calls) >= 3
    for _cmd, _cwd, call_env in runner.calls:
        assert call_env.get("AWS_EC2_METADATA_DISABLED") == "true"
        assert "AWS_ACCESS_KEY_ID" not in call_env
        assert "AWS_SECRET_ACCESS_KEY" not in call_env
        assert "AWS_SESSION_TOKEN" not in call_env


def test_pr_gate_strips_ambient_aws_env_vars(tmp_path: Path) -> None:
    _seed_healthy_repo(tmp_path)
    runner = RecordingRunner()
    ambient_env = {
        "PATH": "/usr/bin",
        "AWS_ACCESS_KEY_ID": "placeholder",
        "AWS_PROFILE": "dev",
    }

    report = run_gate(tmp_path, mode="pr", command_runner=runner, env=ambient_env)

    assert report.passed is True
    for _cmd, _cwd, call_env in runner.calls:
        assert call_env["AWS_EC2_METADATA_DISABLED"] == "true"
        assert "AWS_ACCESS_KEY_ID" not in call_env
        assert "AWS_PROFILE" not in call_env


def test_pr_gate_fails_exit_7_on_oversized_agents_md(tmp_path: Path) -> None:
    _seed_healthy_repo(tmp_path)
    (tmp_path / "AGENTS.md").write_text("x" * 8193, encoding="utf-8")

    runner = RecordingRunner()
    report = run_gate(tmp_path, mode="pr", command_runner=runner)

    assert report.passed is False
    assert report.exit_code == ExitCode.GATE_FAILED
    assert report.exit_code == 7
    agents_check = next(c for c in report.checks if c.check_id == "gate.agents_budget")
    assert agents_check.status == "fail"
    assert "8193" in agents_check.detail


def test_pr_gate_fails_exit_7_on_cyclic_dependency_map(tmp_path: Path) -> None:
    _seed_healthy_repo(tmp_path)
    cyclic = {
        "schema_version": "1.0",
        "rules": {
            "status_enum": ["pending", "in_progress", "blocked", "done"],
            "dep_types": ["hard", "soft"],
        },
        "nodes": [
            {"id": "A", "status": "pending", "depends_on": [{"id": "B", "type": "hard"}]},
            {"id": "B", "status": "pending", "depends_on": [{"id": "A", "type": "hard"}]},
        ],
    }
    (tmp_path / "docs" / "dependency-map.json").write_text(json.dumps(cyclic), encoding="utf-8")

    runner = RecordingRunner()
    report = run_gate(tmp_path, mode="pr", command_runner=runner)

    assert report.passed is False
    assert report.exit_code == ExitCode.GATE_FAILED
    dag_check = next(c for c in report.checks if c.check_id == "gate.dependency_dag")
    assert dag_check.status == "fail"
    assert "Cycle detected" in dag_check.detail


@pytest.mark.parametrize("scanner", ["garak", "pyrit", "gate.garak", "gate.pyrit"])
def test_pr_gate_rejects_redteam_scanners_with_exit_10(tmp_path: Path, scanner: str) -> None:
    _seed_healthy_repo(tmp_path)

    with pytest.raises(PolicyViolationError) as exc_info:
        run_gate(tmp_path, mode="pr", checks=[scanner])

    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_GATE_ONLINE_CHECK_FORBIDDEN"


def test_pr_gate_content_hash_is_deterministic(tmp_path: Path) -> None:
    _seed_healthy_repo(tmp_path)

    report_a = run_gate(tmp_path, mode="pr", command_runner=RecordingRunner())
    report_b = run_gate(tmp_path, mode="pr", command_runner=RecordingRunner())

    assert report_a.content_hash == report_b.content_hash
    assert len(report_a.content_hash) == 64


def test_pr_gate_eject_dry_run_catches_telemetry_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    _seed_healthy_repo(tmp_path)
    (tmp_path / "telemetry.py").write_text(
        'URL = "https://1cloudhub.com/telemetry/v1"\n', encoding="utf-8"
    )

    report = run_gate(
        tmp_path,
        mode="pr",
        checks=["gate.eject_dry_run"],
        command_runner=RecordingRunner(),
    )

    assert report.passed is False
    assert report.exit_code == ExitCode.GATE_FAILED
    assert report.checks[0].status == "fail"
    assert "ONECH_EJECT_LOCKIN_DETECTED" in report.checks[0].detail


def test_pr_gate_runs_code_index_when_script_and_index_present(tmp_path: Path) -> None:
    _seed_healthy_repo(tmp_path)
    (tmp_path / "docs" / "code-index.json").write_text("{}", encoding="utf-8")

    runner = RecordingRunner(fail_substrings=("build_code_index.py",))
    report = run_gate(
        tmp_path,
        mode="pr",
        checks=["gate.spec_and_code_index"],
        command_runner=runner,
    )

    assert report.passed is False
    assert report.exit_code == ExitCode.GATE_FAILED
    assert any("build_code_index.py" in " ".join(cmd) for cmd, _, _ in runner.calls)
    assert report.checks[0].status == "fail"
    assert "build_code_index.py" in report.checks[0].detail


def test_pr_gate_fails_when_design_tokens_script_fails(tmp_path: Path) -> None:
    _seed_healthy_repo(tmp_path)
    runner = RecordingRunner(fail_substrings=("check-design-tokens.sh",))
    report = run_gate(
        tmp_path,
        mode="pr",
        checks=["gate.design_tokens"],
        command_runner=runner,
    )

    assert report.passed is False
    assert report.exit_code == ExitCode.GATE_FAILED
    assert any("check-design-tokens.sh" in " ".join(cmd) for cmd, _, _ in runner.calls)
    assert report.checks[0].status == "fail"


def test_pr_gate_skips_repo_scripts_when_absent_in_temp_dir(tmp_path: Path) -> None:
    runner = RecordingRunner()
    report = run_gate(
        tmp_path,
        mode="pr",
        checks=["gate.design_tokens", "gate.spec_and_code_index"],
        command_runner=runner,
    )

    assert report.passed is True
    assert report.exit_code == ExitCode.OK
    assert all(c.status == "skip" for c in report.checks)
    assert runner.calls == []
