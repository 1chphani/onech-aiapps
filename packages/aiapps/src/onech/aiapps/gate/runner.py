"""Offline PR quality gate runner (`F10a-GATE-PR`)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, cast, runtime_checkable

from onech.aiapps.eject.ejector import eject_project
from onech.aiapps.errors import ConfigError, ExitCode, OnechError, PolicyViolationError
from onech.aiapps.validate.checker import MAX_AGENTS_MD_BYTES

__all__ = [
    "DEFAULT_PR_CHECKS",
    "GATE_SCHEMA",
    "CommandOutcome",
    "CommandRunner",
    "GateCheckResult",
    "GateCheckStatus",
    "GateMode",
    "GateReport",
    "SubprocessCommandRunner",
    "run_gate",
]

GATE_SCHEMA = "onech.gate/1"

GateMode = Literal["pr", "deploy", "nightly"]
GateCheckStatus = Literal["pass", "fail", "skip"]

DEFAULT_PR_CHECKS: tuple[str, ...] = (
    "gate.agents_budget",
    "gate.dependency_dag",
    "gate.design_tokens",
    "gate.spec_and_code_index",
    "gate.eject_dry_run",
    "gate.tests",
)

_VALID_MODES: frozenset[str] = frozenset({"pr", "deploy", "nightly"})

# Online / red-team scanners strictly forbidden in offline `pr` mode.
_PR_FORBIDDEN_CHECK_TOKENS: tuple[str, ...] = (
    "garak",
    "pyrit",
    "redteam",
    "red_team",
    "delete_subject",
)

_AWS_CREDENTIAL_ENV_VARS: tuple[str, ...] = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_PROFILE",
    "AWS_DEFAULT_PROFILE",
    "AWS_WEB_IDENTITY_TOKEN_FILE",
    "AWS_SHARED_CREDENTIALS_FILE",
    "AWS_CONFIG_FILE",
    "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
    "AWS_CONTAINER_CREDENTIALS_FULL_URI",
)


@dataclass(frozen=True)
class CommandOutcome:
    """Result of executing an external check command."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


@runtime_checkable
class CommandRunner(Protocol):
    """Injectable command runner for deterministic offline unit tests."""

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
    ) -> CommandOutcome:
        """Execute `args` in `cwd` with the provided environment."""
        ...


class SubprocessCommandRunner:
    """Default `CommandRunner` backed by `subprocess.run`."""

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
    ) -> CommandOutcome:
        proc = subprocess.run(
            list(args),
            cwd=cwd,
            env=dict(env),
            capture_output=True,
            text=True,
            check=False,
        )
        return CommandOutcome(
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )


@dataclass(frozen=True)
class GateCheckResult:
    """Outcome of a single quality gate check."""

    check_id: str
    status: GateCheckStatus
    detail: str
    remediation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "status": self.status,
            "detail": self.detail,
            "remediation": self.remediation,
        }


@dataclass(frozen=True)
class GateReport:
    """Deterministic `onech.gate/1` report returned by `run_gate`."""

    schema: str
    mode: GateMode
    repo_dir: str
    offline_enforced: bool
    passed: bool
    exit_code: int
    checks: tuple[GateCheckResult, ...]
    content_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "mode": self.mode,
            "repo_dir": self.repo_dir,
            "offline_enforced": self.offline_enforced,
            "passed": self.passed,
            "exit_code": self.exit_code,
            "checks": [c.to_dict() for c in self.checks],
            "content_hash": self.content_hash,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, indent=2)


def _build_offline_env(base_env: Mapping[str, str] | None) -> dict[str, str]:
    """Return a copy of the environment with AWS credentials stripped and IMDS disabled."""
    env_dict = dict(os.environ if base_env is None else base_env)
    for var in _AWS_CREDENTIAL_ENV_VARS:
        env_dict.pop(var, None)
    env_dict["AWS_EC2_METADATA_DISABLED"] = "true"
    return env_dict


def _validate_mode_and_checks(
    mode: str, checks: Sequence[str] | None
) -> tuple[GateMode, tuple[str, ...]]:
    if mode not in _VALID_MODES:
        raise ConfigError(
            f"Unsupported gate mode: {mode!r}.",
            code="ONECH_GATE_INVALID_MODE",
            valid_values=sorted(_VALID_MODES),
            remediation="Pass --mode pr, --mode deploy, or --mode nightly.",
            doc_path="docs/spec.md",
        )
    typed_mode = cast(GateMode, mode)

    if checks is None:
        return typed_mode, DEFAULT_PR_CHECKS

    selected = tuple(checks)
    if typed_mode == "pr":
        for check_id in selected:
            lowered = check_id.lower()
            if any(token in lowered for token in _PR_FORBIDDEN_CHECK_TOKENS):
                raise PolicyViolationError(
                    f"Check {check_id!r} requires online/red-team execution and is forbidden in offline `pr` gate mode.",
                    code="ONECH_GATE_ONLINE_CHECK_FORBIDDEN",
                    exit_code=ExitCode.POLICY_CONFLICT,
                    remediation="Run red-team scanners (`garak`/`pyrit`) and live probes only in `--mode nightly`.",
                    doc_path="docs/spec.md",
                )

    unknown = [c for c in selected if c not in DEFAULT_PR_CHECKS]
    if unknown:
        raise ConfigError(
            f"Unknown gate check(s): {', '.join(unknown)}.",
            code="ONECH_GATE_UNKNOWN_CHECK",
            valid_values=list(DEFAULT_PR_CHECKS),
            remediation="Use supported check IDs from DEFAULT_PR_CHECKS.",
            doc_path="docs/spec.md",
        )
    return typed_mode, selected


def _check_agents_budget(repo_dir: Path) -> GateCheckResult:
    agents_path = repo_dir / "AGENTS.md"
    if not agents_path.is_file():
        return GateCheckResult(
            check_id="gate.agents_budget",
            status="skip",
            detail="AGENTS.md not present; budget check skipped.",
        )

    size_bytes = agents_path.stat().st_size
    if size_bytes > MAX_AGENTS_MD_BYTES:
        return GateCheckResult(
            check_id="gate.agents_budget",
            status="fail",
            detail=f"AGENTS.md is {size_bytes} bytes, exceeding the {MAX_AGENTS_MD_BYTES}-byte budget.",
            remediation=f"Trim AGENTS.md to <= {MAX_AGENTS_MD_BYTES} bytes.",
        )
    return GateCheckResult(
        check_id="gate.agents_budget",
        status="pass",
        detail=f"AGENTS.md is {size_bytes} bytes (<= {MAX_AGENTS_MD_BYTES} bytes).",
    )


def _validate_dependency_map_file(map_path: Path) -> list[str]:
    """Validate `docs/dependency-map.json` acyclicity and hard-dependency ordering."""
    errors: list[str] = []
    try:
        data: Any = json.loads(map_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"Unable to parse {map_path.name}: {exc}"]

    if not isinstance(data, dict):
        return ["dependency-map.json root must be a JSON object."]

    data_dict = cast(dict[str, Any], data)
    rules_raw = data_dict.get("rules", {})
    rules = cast(dict[str, Any], rules_raw) if isinstance(rules_raw, dict) else {}
    valid_statuses = {s for s in rules.get("status_enum", []) if isinstance(s, str)}
    valid_dep_types = {t for t in rules.get("dep_types", []) if isinstance(t, str)}

    nodes_raw = data_dict.get("nodes", [])
    if not isinstance(nodes_raw, list):
        return ["dependency-map.json `nodes` must be a JSON list."]

    by_id: dict[str, dict[str, Any]] = {}
    for raw_node in cast(list[Any], nodes_raw):
        if not isinstance(raw_node, dict):
            errors.append(f"Node entry must be an object: {raw_node!r}")
            continue
        node = cast(dict[str, Any], raw_node)
        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id:
            errors.append(f"Node missing valid string id: {node!r}")
            continue
        if node_id in by_id:
            errors.append(f"Duplicate node id: {node_id}")
        by_id[node_id] = node

        status = node.get("status")
        if valid_statuses and status not in valid_statuses:
            errors.append(
                f"Node {node_id}: invalid status {status!r} (allowed: {sorted(valid_statuses)})"
            )
        if status == "done" and not node.get("evidence_ref"):
            errors.append(f"Node {node_id} is 'done' but missing non-empty evidence_ref")

    indegree: dict[str, int] = dict.fromkeys(by_id, 0)
    adj: dict[str, list[str]] = {nid: [] for nid in by_id}

    for node_id, node in by_id.items():
        deps = node.get("depends_on", [])
        if not isinstance(deps, list):
            errors.append(f"Node {node_id}: depends_on must be a list")
            continue
        for raw_dep in cast(list[Any], deps):
            if not isinstance(raw_dep, dict):
                errors.append(f"Node {node_id}: dependency entry must be an object")
                continue
            dep = cast(dict[str, Any], raw_dep)
            dep_id = dep.get("id")
            dep_type = dep.get("type")
            if not isinstance(dep_id, str) or dep_id not in by_id:
                errors.append(f"Node {node_id}: dangling dependency {dep_id!r}")
                continue
            if valid_dep_types and dep_type not in valid_dep_types:
                errors.append(f"Node {node_id}: invalid dep type {dep_type!r} on {dep_id}")
            adj[dep_id].append(node_id)
            indegree[node_id] += 1

            node_status = node.get("status")
            if node_status in {"done", "in_progress"} and dep_type == "hard":
                dep_status = by_id[dep_id].get("status")
                if dep_status != "done":
                    errors.append(
                        f"Node {node_id} is {node_status!r} but hard dependency {dep_id} is {dep_status!r}"
                    )

    queue: deque[str] = deque(nid for nid, deg in indegree.items() if deg == 0)
    visited = 0
    while queue:
        cur = queue.popleft()
        visited += 1
        for nxt in adj[cur]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    if visited != len(by_id):
        cycle_nodes = sorted(nid for nid, deg in indegree.items() if deg > 0)
        errors.append(f"Cycle detected in dependency-map.json involving: {', '.join(cycle_nodes)}")

    return errors


def _check_dependency_dag(repo_dir: Path) -> GateCheckResult:
    map_path = repo_dir / "docs" / "dependency-map.json"
    if not map_path.is_file():
        return GateCheckResult(
            check_id="gate.dependency_dag",
            status="skip",
            detail="docs/dependency-map.json not present; DAG check skipped.",
        )

    errors = _validate_dependency_map_file(map_path)
    if errors:
        return GateCheckResult(
            check_id="gate.dependency_dag",
            status="fail",
            detail="; ".join(errors),
            remediation="Fix cycles, dangling edges, or hard-dependency ordering in docs/dependency-map.json.",
        )
    return GateCheckResult(
        check_id="gate.dependency_dag",
        status="pass",
        detail="docs/dependency-map.json is acyclic and hard dependencies are ordered.",
    )


def _check_design_tokens(
    repo_dir: Path, runner: CommandRunner, env: Mapping[str, str]
) -> GateCheckResult:
    script = repo_dir / "scripts" / "check-design-tokens.sh"
    if not script.is_file():
        return GateCheckResult(
            check_id="gate.design_tokens",
            status="skip",
            detail="scripts/check-design-tokens.sh not present; design token check skipped.",
        )

    outcome = runner.run(["bash", "scripts/check-design-tokens.sh"], cwd=repo_dir, env=env)
    if outcome.returncode != 0:
        msg = (outcome.stderr or outcome.stdout).strip() or "Design token guardrail failed."
        return GateCheckResult(
            check_id="gate.design_tokens",
            status="fail",
            detail=msg,
            remediation="Remove hardcoded hex colors, rounded-* classes, and banned internal jargon from UI files.",
        )
    return GateCheckResult(
        check_id="gate.design_tokens",
        status="pass",
        detail="Hexel design token and UX guardrails passed.",
    )


def _check_spec_and_code_index(
    repo_dir: Path, runner: CommandRunner, env: Mapping[str, str]
) -> GateCheckResult:
    scripts: list[str] = []
    if (repo_dir / "scripts/build_spec_index.py").is_file():
        scripts.append("scripts/build_spec_index.py")
    if (repo_dir / "scripts/build_code_index.py").is_file() and (
        repo_dir / "docs/code-index.json"
    ).is_file():
        scripts.append("scripts/build_code_index.py")
    if not scripts:
        return GateCheckResult(
            check_id="gate.spec_and_code_index",
            status="skip",
            detail="Index builder scripts not present; index freshness check skipped.",
        )

    failures: list[str] = []
    for rel in scripts:
        outcome = runner.run([sys.executable, rel, "--check"], cwd=repo_dir, env=env)
        if outcome.returncode != 0:
            detail = (outcome.stderr or outcome.stdout).strip() or f"exit {outcome.returncode}"
            failures.append(f"{rel}: {detail}")

    if failures:
        return GateCheckResult(
            check_id="gate.spec_and_code_index",
            status="fail",
            detail="; ".join(failures),
            remediation="Regenerate docs/spec-index.json and docs/code-index.json using the index builder scripts.",
        )
    return GateCheckResult(
        check_id="gate.spec_and_code_index",
        status="pass",
        detail=f"Index freshness verified for {', '.join(scripts)}.",
    )


def _check_eject_dry_run(repo_dir: Path) -> GateCheckResult:
    if not (repo_dir / ".copier-answers.yml").is_file():
        return GateCheckResult(
            check_id="gate.eject_dry_run",
            status="skip",
            detail=".copier-answers.yml not present; eject dry-run skipped.",
        )

    try:
        report = eject_project(repo_dir, dry_run=True)
    except OnechError as exc:
        return GateCheckResult(
            check_id="gate.eject_dry_run",
            status="fail",
            detail=f"[{exc.code}] {exc.cause}",
            remediation=exc.remediation,
        )

    return GateCheckResult(
        check_id="gate.eject_dry_run",
        status="pass",
        detail=f"Eject dry-run passed cleanly (hash={report.content_hash[:12]}).",
    )


def _check_tests(
    repo_dir: Path,
    runner: CommandRunner,
    env: Mapping[str, str],
    *,
    custom_runner: bool,
) -> GateCheckResult:
    if not custom_runner and not (repo_dir / "tests").is_dir():
        return GateCheckResult(
            check_id="gate.tests",
            status="skip",
            detail="tests/ directory not present; pytest check skipped.",
        )

    args = [sys.executable, "-m", "pytest", "-m", "not nightly and not integration", "-q"]
    outcome = runner.run(args, cwd=repo_dir, env=env)
    if outcome.returncode != 0:
        msg = (outcome.stderr or outcome.stdout).strip() or f"pytest exited {outcome.returncode}."
        return GateCheckResult(
            check_id="gate.tests",
            status="fail",
            detail=msg,
            remediation="Fix failing offline tests before merging.",
        )
    return GateCheckResult(
        check_id="gate.tests",
        status="pass",
        detail="Offline pytest suite passed.",
    )


def _compute_gate_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def run_gate(
    repo_dir: str | Path,
    *,
    mode: GateMode = "pr",
    checks: Sequence[str] | None = None,
    command_runner: CommandRunner | None = None,
    env: Mapping[str, str] | None = None,
) -> GateReport:
    """Run composable quality gates for `repo_dir`.

    In `mode == "pr"`, enforces strictly offline execution (`AWS_EC2_METADATA_DISABLED=true`,
    AWS credentials stripped, zero Bedrock calls, and `garak`/`pyrit` rejected with exit 10).
    """
    typed_mode, selected_checks = _validate_mode_and_checks(mode, checks)

    root = Path(repo_dir).resolve()
    if not root.is_dir():
        raise OnechError(
            f"Repository directory not found: {root}",
            code="ONECH_REPO_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation="Pass an existing repository root directory to `onech aiapps gate`.",
            doc_path="docs/spec.md",
        )

    offline_enforced = typed_mode == "pr"
    exec_env = (
        _build_offline_env(env) if offline_enforced else dict(os.environ if env is None else env)
    )
    custom_runner = command_runner is not None
    runner: CommandRunner = SubprocessCommandRunner() if command_runner is None else command_runner

    results: list[GateCheckResult] = []
    for check_id in selected_checks:
        if check_id == "gate.agents_budget":
            results.append(_check_agents_budget(root))
        elif check_id == "gate.dependency_dag":
            results.append(_check_dependency_dag(root))
        elif check_id == "gate.design_tokens":
            results.append(_check_design_tokens(root, runner, exec_env))
        elif check_id == "gate.spec_and_code_index":
            results.append(_check_spec_and_code_index(root, runner, exec_env))
        elif check_id == "gate.eject_dry_run":
            results.append(_check_eject_dry_run(root))
        elif check_id == "gate.tests":
            results.append(_check_tests(root, runner, exec_env, custom_runner=custom_runner))

    passed = all(r.status != "fail" for r in results)
    exit_code = int(ExitCode.OK) if passed else int(ExitCode.GATE_FAILED)

    hash_payload = {
        "schema": GATE_SCHEMA,
        "mode": typed_mode,
        "offline_enforced": offline_enforced,
        "passed": passed,
        "exit_code": exit_code,
        "checks": [r.to_dict() for r in results],
    }
    return GateReport(
        schema=GATE_SCHEMA,
        mode=typed_mode,
        repo_dir=str(root),
        offline_enforced=offline_enforced,
        passed=passed,
        exit_code=exit_code,
        checks=tuple(results),
        content_hash=_compute_gate_hash(hash_payload),
    )
