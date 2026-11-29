#!/usr/bin/env python3
"""Verify installed Python package licences against licences.csv."""

from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LICENCES_CSV = ROOT / "licences.csv"

# Normalise verbose PyPI classifier strings emitted by pip-licenses into SPDX tokens.
NORMALISE_TOKENS: dict[str, str] = {
    "MIT License": "MIT",
    "MIT": "MIT",
    "Apache Software License": "Apache-2.0",
    "Apache 2.0": "Apache-2.0",
    "Apache-2.0": "Apache-2.0",
    "BSD License": "BSD-3-Clause",
    "BSD": "BSD-3-Clause",
    "BSD-3-Clause": "BSD-3-Clause",
    "BSD-2-Clause": "BSD-2-Clause",
    "ISC License (ISCL)": "ISC",
    "ISC": "ISC",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "MPL-2.0": "MPL-2.0",
    "Historical Permission Notice and Disclaimer (HPND)": "HPND",
    "HPND": "HPND",
    "Python Software Foundation License": "PSF-2.0",
    "PSF-2.0": "PSF-2.0",
    "Zope Public License": "ZPL-2.1",
    "ZPL-2.1": "ZPL-2.1",
    "MIT-0": "MIT-0",
    "0BSD": "0BSD",
    "CC0 1.0 Universal (CC0 1.0) Public Domain Dedication": "CC0-1.0",
    "CC0-1.0": "CC0-1.0",
    "The Unlicense (Unlicense)": "Unlicense",
    "Unlicense": "Unlicense",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0-only",
    "GNU Lesser General Public License v3 or later (LGPLv3+)": "LGPL-3.0-or-later",
    "LGPL-3.0-only": "LGPL-3.0-only",
    "LGPL-3.0-or-later": "LGPL-3.0-or-later",
    "GPL3": "GPL-3.0-only",
    "GPL-3.0-only": "GPL-3.0-only",
    "GPL-3.0-or-later": "GPL-3.0-or-later",
    "GPL2": "GPL-2.0-only",
    "GPL-2.0-only": "GPL-2.0-only",
    "GPL-2.0-or-later": "GPL-2.0-or-later",
    "GNU Affero General Public License v3 (AGPLv3)": "AGPL-3.0-only",
    "AGPL-3.0-only": "AGPL-3.0-only",
    "AGPL-3.0-or-later": "AGPL-3.0-or-later",
}

FORBIDDEN_SUBSTRINGS = (
    "AGPL",
    "Affero",
    "GNU General Public License",
    "GPL-3",
    "GPLv3",
    "GPL-2",
    "GPLv2",
)


def load_policy(
    path: Path = LICENCES_CSV,
) -> tuple[set[str], dict[str, set[str]], set[str]]:
    allowed: set[str] = set()
    exceptions: dict[str, set[str]] = {}
    forbidden: set[str] = set()
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            lic = row["licence"].strip()
            status = row["status"].strip()
            scope = row["package_scope"].strip().lower()
            if status == "allowed":
                allowed.add(lic)
            elif status == "exception":
                exceptions.setdefault(scope, set()).add(lic)
            elif status == "forbidden":
                forbidden.add(lic)
    return allowed, exceptions, forbidden


def _normalise_atom(raw: str) -> str:
    cleaned = raw.strip()
    while cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = cleaned[1:-1].strip()
    return NORMALISE_TOKENS.get(cleaned, cleaned)


def _is_forbidden_token(norm: str, forbidden: set[str]) -> bool:
    if norm in forbidden:
        return True
    lower = norm.lower()
    return any(bad.lower() in lower for bad in FORBIDDEN_SUBSTRINGS)


def _atom_allowed(
    pkg: str,
    atom: str,
    allowed: set[str],
    exceptions: dict[str, set[str]],
    forbidden: set[str],
) -> bool:
    norm = _normalise_atom(atom)
    if pkg in exceptions and norm in exceptions[pkg]:
        return True
    if _is_forbidden_token(norm, forbidden):
        return False
    return norm in allowed


def _expr_allowed(
    pkg: str,
    expr: str,
    allowed: set[str],
    exceptions: dict[str, set[str]],
    forbidden: set[str],
) -> bool:
    """Evaluate an SPDX-style expression with OR (disjunctive) and AND (conjunctive)."""
    or_branches = [b.strip() for b in re.split(r"\s+OR\s+", expr.strip()) if b.strip()]
    if not or_branches:
        return False
    for branch in or_branches:
        and_clauses = [c.strip() for c in re.split(r"\s+AND\s+", branch) if c.strip()]
        if and_clauses and all(
            _atom_allowed(pkg, clause, allowed, exceptions, forbidden) for clause in and_clauses
        ):
            return True
    return False


def is_allowed(
    pkg_name: str,
    raw_licence: str,
    allowed: set[str],
    exceptions: dict[str, set[str]],
    forbidden: set[str],
) -> bool:
    pkg = pkg_name.lower()
    if pkg in {"onech-aiapps", "onech-aiapps-cli"}:
        return True

    # pip-licenses --from=mixed joins multiple classifier/SPDX strings with '; '.
    # Reject immediately if any ';'-part is a forbidden copyleft licence without a package exception.
    semicolon_parts = [p.strip() for p in raw_licence.split(";") if p.strip()]
    if not semicolon_parts:
        return False

    for part in semicolon_parts:
        # If a ';'-separated entry is a single forbidden token (not an OR-choice with a permissive option),
        # reject unless explicitly excepted for this package.
        if " OR " not in part and " AND " not in part:
            norm = _normalise_atom(part)
            if _is_forbidden_token(norm, forbidden) and not (
                pkg in exceptions and norm in exceptions[pkg]
            ):
                return False

    # Every ';'-separated part must either be allowed or be a duplicate/classifier form alongside an allowed expression,
    # and NO part may fail a conjunctive AND check.
    any_ok = False
    for part in semicolon_parts:
        if " AND " in part:
            if not _expr_allowed(pkg, part, allowed, exceptions, forbidden):
                return False
            any_ok = True
        elif _expr_allowed(pkg, part, allowed, exceptions, forbidden):
            any_ok = True
    return any_ok


def main() -> int:
    allowed, exceptions, forbidden = load_policy()
    proc = subprocess.run(
        ["pip-licenses", "--format=json", "--from=mixed"],
        capture_output=True,
        text=True,
        check=True,
    )
    packages = json.loads(proc.stdout)
    violations: list[str] = []
    for entry in packages:
        name = entry["Name"]
        lic = entry["License"]
        if not is_allowed(name, lic, allowed, exceptions, forbidden):
            violations.append(f"{name}=={entry['Version']}: unapproved/forbidden licence {lic!r}")

    if violations:
        for v in violations:
            print(f"ERROR: {v}", file=sys.stderr)
        return 1
    print(f"✓ Licence check passed ({len(packages)} packages verified against licences.csv).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
