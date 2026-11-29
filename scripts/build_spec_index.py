#!/usr/bin/env python3
"""Build a deterministic heading index for onech-aiapps markdown docs.

Usage:
    python3 scripts/build_spec_index.py          # writes docs/spec-index.json
    python3 scripts/build_spec_index.py --check  # exits 1 if docs/spec-index.json is stale
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "docs" / "spec-index.json"

CORE_DOCS = [
    "docs/spec.md",
    "docs/deployment-architecture.md",
    "docs/roadmap.md",
    "docs/test-plan.md",
    "docs/tech-stack.md",
    "docs/ux-spec.md",
    "docs/dependency-map.md",
    "docs/versions.md",
    "docs/verified-facts.md",
]

HEADING_RE = re.compile(r"^(#{1,3})\s+(.*\S)\s*$")
FENCE_RE = re.compile(r"^(`{3,}|~{3,})")


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "section"


def extract_summary(lines: list[str]) -> str:
    """Return the first meaningful prose line from a section body."""
    in_fence = False
    for raw in lines:
        stripped = raw.strip()
        if FENCE_RE.match(stripped):
            in_fence = not in_fence
            continue
        if in_fence or not stripped:
            continue
        if stripped.startswith(("|", "---", "```", "<!--", "&#91;")):
            continue
        cleaned = re.sub(r"\s+", " ", stripped)
        cleaned = cleaned.replace("**", "").replace("`", "")
        return cleaned[:177] + "..." if len(cleaned) > 180 else cleaned
    return ""


def index_markdown_file(path: Path, rel_path: str) -> list[dict[str, object]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    headings: list[tuple[int, int, str]] = []  # (line_no_1idx, level, title)
    in_fence = False

    for idx, line in enumerate(lines, start=1):
        if FENCE_RE.match(line.strip()):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = HEADING_RE.match(line)
        if match:
            level = len(match.group(1))
            title = match.group(2).strip()
            headings.append((idx, level, title))

    file_prefix = slugify(path.stem)
    entries: list[dict[str, object]] = []
    seen_ids: dict[str, int] = {}

    if not headings:
        entries.append(
            {
                "id": file_prefix,
                "file": rel_path,
                "heading": path.name,
                "level": 1,
                "start_line": 1,
                "end_line": len(lines),
                "line_count": len(lines),
                "summary": extract_summary(lines),
            }
        )
        return entries

    # Track parent heading titles for breadcrumb context.
    stack: dict[int, str] = {}
    section_headings = [h for h in headings if h[1] in (2, 3)]
    if not section_headings:
        section_headings = headings

    for i, (start_line, level, title) in enumerate(section_headings):
        stack[level] = title
        for deeper in [k for k in stack if k > level]:
            del stack[deeper]

        end_line = len(lines)
        for next_line, next_level, _ in section_headings[i + 1 :]:
            if next_level <= level:
                end_line = next_line - 1
                break
        # Keep summary scoped to direct body before any child subheading.
        direct_end = (
            section_headings[i + 1][0] - 1
            if i + 1 < len(section_headings)
            else len(lines)
        )
        body = lines[start_line : min(end_line, direct_end)]

        breadcrumb = " > ".join(stack[k] for k in sorted(stack))
        base_id = f"{file_prefix}:{slugify(title)}"
        count = seen_ids.get(base_id, 0)
        seen_ids[base_id] = count + 1
        entry_id = base_id if count == 0 else f"{base_id}-{count + 1}"

        entries.append(
            {
                "id": entry_id,
                "file": rel_path,
                "heading": breadcrumb,
                "level": level,
                "start_line": start_line,
                "end_line": end_line,
                "line_count": max(1, end_line - start_line + 1),
                "summary": extract_summary(body),
            }
        )

    return entries


def build_index(repo_root: Path) -> dict[str, object]:
    files: list[str] = list(CORE_DOCS)
    designs_dir = repo_root / "docs" / "designs"
    if designs_dir.is_dir():
        for design_file in sorted(designs_dir.glob("*.md")):
            files.append(design_file.relative_to(repo_root).as_posix())

    decisions_dir = repo_root / "decisions"
    if decisions_dir.is_dir():
        for decision_file in sorted(decisions_dir.glob("*.md")):
            files.append(decision_file.relative_to(repo_root).as_posix())

    entries: list[dict[str, object]] = []
    for rel_path in files:
        full_path = repo_root / rel_path
        if full_path.is_file():
            entries.extend(index_markdown_file(full_path, rel_path))

    return {
        "schema_version": "1",
        "entries": entries,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help="Output path (default: docs/spec-index.json)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail with exit code 1 if output file differs from generated index",
    )
    args = parser.parse_args(argv)

    payload = build_index(REPO_ROOT)
    rendered = json.dumps(payload, indent=2, sort_keys=False) + "\n"

    if args.check:
        if not args.out.is_file() or args.out.read_text(encoding="utf-8") != rendered:
            print(
                f"ERROR: {args.out} is out of date. Run: python3 scripts/build_spec_index.py",
                file=sys.stderr,
            )
            return 1
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(rendered, encoding="utf-8")
    print(f"Wrote {len(payload['entries'])} sections to {args.out.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
