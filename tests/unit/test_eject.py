"""Unit tests for `onech.aiapps.eject` (`F11-EJECT`)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from onech.aiapps.eject import DEFAULT_REGISTRY_URL, EJECT_SCHEMA, eject_project
from onech.aiapps.errors import ExitCode, OnechError, PolicyViolationError


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "initial"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )


def _seed_clean_project(root: Path) -> None:
    (root / ".copier-answers.yml").write_text(
        "_commit: v1.0.0\ncustomer: acme\n",
        encoding="utf-8",
    )
    (root / "pyproject.toml").write_text(
        '[project]\nname = "acme-app"\nversion = "0.1.0"\n',
        encoding="utf-8",
    )
    (root / "app.py").write_text("print('hello acme')\n", encoding="utf-8")


def test_eject_dry_run_clean_project_keeps_copier_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    monkeypatch.delenv("ECS_CONTAINER_METADATA_URI", raising=False)
    monkeypatch.delenv("ECS_CONTAINER_METADATA_URI_V4", raising=False)
    _seed_clean_project(tmp_path)

    report = eject_project(tmp_path, dry_run=True)

    assert report.schema == EJECT_SCHEMA
    assert report.exit_code == ExitCode.OK
    assert report.clean is True
    assert report.dry_run is True
    assert report.planned_removals == (".copier-answers.yml",)
    assert report.removed_files == ()
    assert (tmp_path / ".copier-answers.yml").is_file()


def test_eject_real_deletes_copier_answers_and_rewrites_mirrors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    _seed_clean_project(tmp_path)
    (tmp_path / "uv.toml").write_text(
        'index-url = "https://1cloudhub.d.codeartifact.ap-southeast-1.amazonaws.com/pypi/onech/simple/"\n'
        'extra-index-url = "https://packages.1cloudhub.com/simple"\n',
        encoding="utf-8",
    )

    custom_registry = "https://artifacts.customer.internal/pypi/simple"
    report = eject_project(tmp_path, dry_run=False, registry_url=custom_registry)

    assert report.exit_code == ExitCode.OK
    assert report.clean is True
    assert report.removed_files == (".copier-answers.yml",)
    assert not (tmp_path / ".copier-answers.yml").exists()
    assert report.rewritten_files == ("uv.toml",)
    assert len(report.planned_rewrites) == 1
    assert report.planned_rewrites[0].occurrences == 2

    rewritten = (tmp_path / "uv.toml").read_text(encoding="utf-8")
    assert "1cloudhub" not in rewritten
    assert rewritten.count(custom_registry) == 2


def test_eject_real_uses_default_pypi_registry_when_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    _seed_clean_project(tmp_path)
    (tmp_path / "pip.conf").write_text(
        "[global]\nindex-url = https://packages.1cloudhub.com/simple\n",
        encoding="utf-8",
    )

    report = eject_project(tmp_path, dry_run=False)

    assert report.exit_code == ExitCode.OK
    assert report.registry_url == DEFAULT_REGISTRY_URL
    assert DEFAULT_REGISTRY_URL in (tmp_path / "pip.conf").read_text(encoding="utf-8")


def test_eject_dry_run_mirror_requires_registry_or_fails_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    _seed_clean_project(tmp_path)
    (tmp_path / "pip.conf").write_text(
        "[global]\nindex-url = https://packages.1cloudhub.com/simple\n",
        encoding="utf-8",
    )

    # Without --registry, dry-run reports unrewritten 1CloudHub mirror as lock-in (exit 10).
    with pytest.raises(PolicyViolationError) as exc_info:
        eject_project(tmp_path, dry_run=True)
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_EJECT_LOCKIN_DETECTED"

    # With --registry, dry-run plans the rewrite without modifying the file and exits 0.
    report = eject_project(tmp_path, dry_run=True, registry_url="https://pypi.org/simple")
    assert report.exit_code == ExitCode.OK
    assert len(report.planned_rewrites) == 1
    assert "packages.1cloudhub.com" in (tmp_path / "pip.conf").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("rel_path", "content"),
    [
        ("app.py", 'TELEMETRY_URL = "https://1cloudhub.com/telemetry/v1/events"\n'),
        ("config.yaml", "endpoint: https://api.1cloudhub.com/v1/status\n"),
        ("cdk.out/template.json", '{"endpoint": "https://internal.1cloudhub.net/hook"}\n'),
    ],
)
@pytest.mark.parametrize("dry_run", [True, False])
def test_eject_fails_exit_10_on_remaining_telemetry_or_endpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    rel_path: str,
    content: str,
    dry_run: bool,
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    _seed_clean_project(tmp_path)
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")

    with pytest.raises(PolicyViolationError) as exc_info:
        eject_project(tmp_path, dry_run=dry_run)

    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_EJECT_LOCKIN_DETECTED"


def test_eject_refuses_dirty_git_tree_unless_forced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    _seed_clean_project(tmp_path)
    _init_git_repo(tmp_path)

    # Make the working tree dirty.
    (tmp_path / "uncommitted.txt").write_text("dirty\n", encoding="utf-8")

    with pytest.raises(OnechError) as exc_info:
        eject_project(tmp_path, dry_run=True)
    assert exc_info.value.exit_code == ExitCode.REFUSED_CONTEXT
    assert exc_info.value.code == "ONECH_DIRTY_GIT_TREE"

    # --force overrides dirty tree check.
    report = eject_project(tmp_path, dry_run=True, force=True)
    assert report.exit_code == ExitCode.OK


def test_eject_refuses_lambda_and_ecs_runtime_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_clean_project(tmp_path)
    monkeypatch.setenv("AWS_EXECUTION_ENV", "AWS_Lambda_python3.14")

    with pytest.raises(OnechError) as exc_info:
        eject_project(tmp_path, dry_run=True)
    assert exc_info.value.exit_code == ExitCode.REFUSED_CONTEXT
    assert exc_info.value.code == "ONECH_REFUSED_CONTEXT"
