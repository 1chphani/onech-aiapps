#!/usr/bin/env python3
"""Build a zero-dependency Python AST symbol, import, and reverse-dependency index.

Designed for cloud/ephemeral coding agents: uses Python stdlib `ast` only, runs
in milliseconds with zero downloads, and writes a deterministic JSON graph to
`docs/code-index.json` (used by `scripts/select_context.py` and directly by agents).

Usage:
    python3 scripts/build_code_index.py          # writes docs/code-index.json
    python3 scripts/build_code_index.py --check  # exits 1 if docs/code-index.json is stale
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "docs" / "code-index.json"

SCAN_ROOTS = ("packages", "infra", "migrations", "scripts")
SKIP_DIRS = {"__pycache__", ".venv", "venv", "node_modules", "cdk.out", "dist", "build"}


def first_doc_line(node: ast.AST) -> str:
    doc = ast.get_docstring(node)
    if not doc:
        return ""
    line = " ".join(doc.strip().splitlines()[0].split())
    return line[:157] + "..." if len(line) > 160 else line


def module_name_for(rel_path: Path) -> str:
    parts = list(rel_path.with_suffix("").parts)
    # Normalize `packages/<pkg>/src/<mod>` -> `<mod>`
    if len(parts) >= 4 and parts[0] == "packages" and parts[2] == "src":
        parts = parts[3:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def collect_calls(node: ast.AST) -> list[str]:
    calls: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name):
                calls.add(func.id)
            elif isinstance(func, ast.Attribute):
                calls.add(func.attr)
    return sorted(calls)


def collect_imports(tree: ast.Module) -> list[str]:
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level
            mod = node.module or ""
            base = f"{prefix}{mod}" if mod else prefix
            if base:
                imports.add(base)
    return sorted(imports)


def extract_symbols(tree: ast.Module) -> list[dict[str, Any]]:
    symbols: list[dict[str, Any]] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a.arg for a in node.args.args]
            symbols.append(
                {
                    "name": node.name,
                    "kind": "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function",
                    "start_line": node.lineno,
                    "end_line": node.end_lineno or node.lineno,
                    "args": args,
                    "doc": first_doc_line(node),
                    "calls": collect_calls(node)[:20],
                }
            )
        elif isinstance(node, ast.ClassDef):
            methods: list[dict[str, Any]] = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.append(
                        {
                            "name": item.name,
                            "start_line": item.lineno,
                            "end_line": item.end_lineno or item.lineno,
                            "args": [a.arg for a in item.args.args if a.arg != "self"],
                        }
                    )
            bases = [ast.unparse(b) for b in node.bases]
            symbols.append(
                {
                    "name": node.name,
                    "kind": "class",
                    "start_line": node.lineno,
                    "end_line": node.end_lineno or node.lineno,
                    "bases": bases,
                    "doc": first_doc_line(node),
                    "methods": methods,
                }
            )
    return symbols


def discover_python_files(repo_root: Path) -> list[Path]:
    found: list[Path] = []
    for root_name in SCAN_ROOTS:
        root_dir = repo_root / root_name
        if not root_dir.is_dir():
            continue
        for path in sorted(root_dir.rglob("*.py")):
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            found.append(path)
    return found


def build_code_index(repo_root: Path) -> dict[str, Any]:
    files = discover_python_files(repo_root)
    modules: list[dict[str, Any]] = []
    mod_to_file: dict[str, str] = {}

    for path in files:
        rel = path.relative_to(repo_root)
        rel_posix = rel.as_posix()
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        try:
            tree = ast.parse(source, filename=rel_posix)
        except SyntaxError as exc:
            modules.append(
                {
                    "file": rel_posix,
                    "module": module_name_for(rel),
                    "line_count": len(lines),
                    "summary": f"SyntaxError: {exc.msg}",
                    "imports": [],
                    "imported_by": [],
                    "symbols": [],
                }
            )
            continue

        mod_name = module_name_for(rel)
        if mod_name:
            mod_to_file[mod_name] = rel_posix

        modules.append(
            {
                "file": rel_posix,
                "module": mod_name,
                "line_count": len(lines),
                "summary": first_doc_line(tree),
                "imports": collect_imports(tree),
                "imported_by": [],
                "symbols": extract_symbols(tree),
            }
        )

    # Populate reverse-dependency edges (`imported_by`) across internal repo modules.
    reverse: dict[str, set[str]] = {m["file"]: set() for m in modules}
    for m in modules:
        src_file = m["file"]
        for imp in m["imports"]:
            for known_mod, target_file in mod_to_file.items():
                if target_file == src_file:
                    continue
                if imp == known_mod or imp.startswith(f"{known_mod}.") or known_mod.startswith(f"{imp}."):
                    reverse[target_file].add(src_file)

    for m in modules:
        m["imported_by"] = sorted(reverse[m["file"]])

    return {
        "schema_version": "1",
        "module_count": len(modules),
        "modules": modules,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help="Output path (default: docs/code-index.json)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail with exit code 1 if output file differs from generated index",
    )
    args = parser.parse_args(argv)

    payload = build_code_index(REPO_ROOT)
    rendered = json.dumps(payload, indent=2, sort_keys=False) + "\n"

    if args.check:
        if not args.out.is_file() or args.out.read_text(encoding="utf-8") != rendered:
            print(
                f"ERROR: {args.out} is out of date. Run: python3 scripts/build_code_index.py",
                file=sys.stderr,
            )
            return 1
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(rendered, encoding="utf-8")
    print(f"Wrote {payload['module_count']} Python modules to {args.out.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
