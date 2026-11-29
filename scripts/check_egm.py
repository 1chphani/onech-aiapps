#!/usr/bin/env python3
"""Validate EGM workflow scaffold, agent context budgets, and decision register.

Checks:
1. Root AGENTS.md exists and is <= 8192 bytes (8 KB agent context budget).
2. docs/spec-index.json is up to date (via scripts/build_spec_index.py --check).
3. Every workstream design doc in docs/designs/*.md (excluding SITEMAP.md)
   contains the `## Detailed Implementation Plan` boundary required by /egm:egm-review.
4. Every decision record in decisions/[0-9]*.md has valid YAML frontmatter
   status (proposed | taken | applied | superseded), is <= 4096 bytes, and is
   not left in `taken` (approved but not yet applied) state.

Usage:
    python3 scripts/check_egm.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
AGENTS_MD = REPO_ROOT / "AGENTS.md"
AGENTS_MAX_BYTES = 8192
DECISION_MAX_BYTES = 4096
DESIGNS_DIR = REPO_ROOT / "docs" / "designs"
DECISIONS_DIR = REPO_ROOT / "decisions"

VALID_DECISION_STATUSES = {"proposed", "taken", "applied", "superseded"}
PLAN_BOUNDARY_RE = re.compile(r"^##\s+Detailed Implementation Plan\s*$", re.MULTILINE)
FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
STATUS_RE = re.compile(r"^status:\s*([a-z_]+)\s*$", re.MULTILINE)
BULLET_STATUS_RE = re.compile(r"^-\s+\*\*Status:\*\*\s*`?([a-z_]+)`?\s*$", re.MULTILINE)


def check_agents_budget(errors: list[str]) -> None:
    if not AGENTS_MD.exists():
        errors.append("Missing root AGENTS.md.")
        return
    size = AGENTS_MD.stat().st_size
    if size > AGENTS_MAX_BYTES:
        errors.append(
            f"AGENTS.md is {size} bytes, exceeding the {AGENTS_MAX_BYTES}-byte (8 KB) budget."
        )


def check_spec_index(errors: list[str]) -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "build_spec_index.py"), "--check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        errors.append(f"Spec index check failed: {detail}")


def check_design_docs(errors: list[str]) -> None:
    if not DESIGNS_DIR.exists():
        errors.append("Missing docs/designs/ directory.")
        return
    for path in sorted(DESIGNS_DIR.glob("*.md")):
        if path.name == "SITEMAP.md":
            continue
        content = path.read_text(encoding="utf-8")
        if not PLAN_BOUNDARY_RE.search(content):
            errors.append(
                f"{path.relative_to(REPO_ROOT)}: missing `## Detailed Implementation Plan` "
                "boundary required by /egm:egm-review."
            )


def check_decisions(errors: list[str]) -> None:
    if not DECISIONS_DIR.exists():
        errors.append("Missing decisions/ directory.")
        return
    for path in sorted(DECISIONS_DIR.glob("[0-9]*.md")):
        rel = path.relative_to(REPO_ROOT)
        size = path.stat().st_size
        if size > DECISION_MAX_BYTES:
            errors.append(
                f"{rel}: {size} bytes exceeds the {DECISION_MAX_BYTES}-byte (4 KB) decision budget."
            )
        content = path.read_text(encoding="utf-8")
        status: str | None = None
        fm = FRONTMATTER_RE.match(content)
        if fm:
            status_match = STATUS_RE.search(fm.group(1))
            if status_match:
                status = status_match.group(1)
        if status is None:
            bullet_match = BULLET_STATUS_RE.search(content)
            if bullet_match:
                status = bullet_match.group(1)
        if status is None:
            errors.append(f"{rel}: missing `status:` in YAML frontmatter or `- **Status:**` metadata.")
            continue
        if status not in VALID_DECISION_STATUSES:
            errors.append(
                f"{rel}: invalid status `{status}` (expected one of {sorted(VALID_DECISION_STATUSES)})."
            )
        elif status == "taken":
            errors.append(
                f"{rel}: decision status is `taken` (not yet `applied`); apply it or mark `proposed`."
            )


def main() -> int:
    errors: list[str] = []
    check_agents_budget(errors)
    check_spec_index(errors)
    check_design_docs(errors)
    check_decisions(errors)

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    size = AGENTS_MD.stat().st_size
    print(f"OK: EGM checks passed (AGENTS.md = {size}/{AGENTS_MAX_BYTES} bytes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
