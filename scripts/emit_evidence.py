#!/usr/bin/env python3
"""Emit a deterministic, commit-bound proof-of-outcome evidence bundle (evidence.json).

Runs repository verification checks, classifies changed files against Tier-0
protected paths, and writes a canonical JSON report with a SHA-256 content hash
so GitHub Artifact Attestations and downstream deploy jobs can verify exact
gate outcomes for GITHUB_SHA.

Usage:
    python3 scripts/emit_evidence.py --out evidence.json [--base-ref origin/main]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

TIER0_PREFIXES = (
    ".github/workflows/",
    ".github/CODEOWNERS",
    "scripts/check_egm.py",
    "scripts/agent_hook_guard.py",
    "scripts/emit_evidence.py",
    "infra/bootstrap/",
    "tests/",
    "evals/golden/",
    "contracts/",
    "decisions/",
    "policy.yaml",
    "licences.csv",
    "docs/spec.md",
    "docs/test-plan.md",
)


def run_cmd(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
    output = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode, output


def git_head_sha() -> str:
    env_sha = os.environ.get("GITHUB_SHA")
    if env_sha:
        return env_sha
    code, out = run_cmd(["git", "rev-parse", "HEAD"])
    return out.splitlines()[0] if code == 0 and out else "unknown"


def changed_files(base_ref: str | None) -> list[str]:
    if base_ref:
        code, out = run_cmd(["git", "diff", "--name-only", f"{base_ref}...HEAD"])
        if code == 0:
            return sorted(line.strip() for line in out.splitlines() if line.strip())
    code, out = run_cmd(["git", "diff", "--name-only", "HEAD~1", "HEAD"])
    if code == 0:
        return sorted(line.strip() for line in out.splitlines() if line.strip())
    return []


def is_tier0(path: str) -> bool:
    return any(path == p or path.startswith(p) for p in TIER0_PREFIXES)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("evidence.json"))
    parser.add_argument("--base-ref", default=None)
    args = parser.parse_args(argv)

    checks: list[dict[str, object]] = []

    egm_code, egm_out = run_cmd([sys.executable, str(REPO_ROOT / "scripts" / "check_egm.py")])
    checks.append(
        {
            "name": "egm_and_agent_hygiene",
            "passed": egm_code == 0,
            "exit_code": egm_code,
            "summary": egm_out.splitlines()[0] if egm_out else "",
        }
    )

    touched = changed_files(args.base_ref)
    tier0_touched = [p for p in touched if is_tier0(p)]
    all_passed = all(bool(c["passed"]) for c in checks)

    body: dict[str, object] = {
        "schema_version": "onech.evidence/1",
        "commit_sha": git_head_sha(),
        "all_checks_passed": all_passed,
        "risk_tier": "tier0_human_required" if tier0_touched else "tier1_autonomous_eligible",
        "tier0_paths_touched": tier0_touched,
        "checks": checks,
    }

    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    body["content_sha256"] = hashlib.sha256(canonical).hexdigest()

    args.out.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(body, indent=2, sort_keys=True))
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
