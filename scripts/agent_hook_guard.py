#!/usr/bin/env python3
"""PreToolUse hook guard for coding agents (Claude Code / compatible harnesses).

Enforces two mechanical guardrails without bloating AGENTS.md:
1. Blocks direct edits to Tier-0 protected paths (tests, golden evals, CI,
   bootstrap IAM/OIDC, policy/licence files, and hook/gate scripts) unless
   ONECH_ALLOW_PROTECTED_EDIT=1 is explicitly set by a human operator.
2. Blocks unbounded full-file reads of docs/spec.md (152 KB), nudging the
   agent to use `python3 scripts/select_context.py "<task>"` and read only
   the returned line range.

Reads hook JSON payload from stdin. Exits 0 to allow, 2 to block with feedback.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

PROTECTED_PREFIXES = (
    ".github/workflows/",
    ".github/CODEOWNERS",
    "scripts/check_egm.py",
    "scripts/agent_hook_guard.py",
    "scripts/emit_evidence.py",
    "infra/bootstrap/",
    "tests/",
    "evals/golden/",
    "policy.yaml",
    "licences.csv",
)

WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
READ_TOOLS = {"Read"}


def normalize_rel(file_path: str) -> str | None:
    if not file_path:
        return None
    p = Path(file_path)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(REPO_ROOT).as_posix()
        except ValueError:
            return None
    rel = p.as_posix()
    while rel.startswith("./"):
        rel = rel[2:]
    return rel


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0

    tool_name = str(payload.get("tool_name", ""))
    tool_input = payload.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return 0

    file_path = str(tool_input.get("file_path") or tool_input.get("path") or "")
    rel = normalize_rel(file_path)
    if not rel:
        return 0

    if tool_name in WRITE_TOOLS and os.environ.get("ONECH_ALLOW_PROTECTED_EDIT") != "1":
        for prefix in PROTECTED_PREFIXES:
            if rel == prefix or rel.startswith(prefix):
                print(
                    f"BLOCKED: `{rel}` is a Tier-0 protected path (see .github/CODEOWNERS). "
                    "Autonomous edits to tests, gates, CI, and IAM bootstrap are denied. "
                    "Ask a human operator or set ONECH_ALLOW_PROTECTED_EDIT=1 for approved changes.",
                    file=sys.stderr,
                )
                return 2

    if tool_name in READ_TOOLS and rel == "docs/spec.md":
        has_offset = tool_input.get("offset") is not None
        has_limit = tool_input.get("limit") is not None
        if not (has_offset or has_limit):
            print(
                "BLOCKED (context budget): Do not read all of `docs/spec.md` (152 KB). "
                'Run `python3 scripts/select_context.py "<short task>"` first, then read '
                "only the returned `start_line`/`end_line` range with offset and limit.",
                file=sys.stderr,
            )
            return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
