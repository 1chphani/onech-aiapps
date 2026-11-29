#!/usr/bin/env python3
"""Select relevant repo files and spec sections for a task using TypeSafe AI (Jev).

Reads TYPESAFE_API_KEY from the environment (never printed or persisted).
Falls back cleanly to deterministic local lexical scoring when TYPESAFE_API_KEY
is unset, --offline is passed, or api.typesafe.ai is unreachable.

Usage:
    python3 scripts/select_context.py "implement region residency validator"
    python3 scripts/select_context.py "compose exit codes" --top-k 6 --threshold 0.5
    python3 scripts/select_context.py "auth jwt" --offline
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INDEX = REPO_ROOT / "docs" / "spec-index.json"
DEFAULT_CODE_INDEX = REPO_ROOT / "docs" / "code-index.json"
TYPESAFE_ENDPOINT = "https://api.typesafe.ai/v1/systemone"

TOKEN_RE = re.compile(r"[a-z0-9_]+")
STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "use",
    "we",
    "with",
}


def tokenize(text: str) -> set[str]:
    return {t for t in TOKEN_RE.findall(text.lower()) if len(t) > 1 and t not in STOPWORDS}


def load_candidates(index_path: Path, code_index_path: Path = DEFAULT_CODE_INDEX) -> list[dict[str, Any]]:
    if not index_path.is_file():
        raise FileNotFoundError(
            f"Index not found at {index_path}. Run: python3 scripts/build_spec_index.py"
        )
    data = json.loads(index_path.read_text(encoding="utf-8"))
    candidates: list[dict[str, Any]] = list(data.get("entries", []))

    if code_index_path.is_file():
        code_data = json.loads(code_index_path.read_text(encoding="utf-8"))
        for mod in code_data.get("modules", []):
            sym_names = [s["name"] for s in mod.get("symbols", [])]
            sym_preview = ", ".join(sym_names[:12])
            summary_parts = [p for p in [mod.get("summary", ""), f"Symbols: {sym_preview}" if sym_preview else ""] if p]
            candidates.append(
                {
                    "id": f"code:{mod['file']}",
                    "file": mod["file"],
                    "heading": mod.get("module") or mod["file"],
                    "level": 1,
                    "start_line": 1,
                    "end_line": mod.get("line_count"),
                    "line_count": mod.get("line_count"),
                    "summary": " | ".join(summary_parts),
                }
            )

    # Also include top-level non-doc manifests/contracts/decisions as they appear.
    extra_globs = [
        "contracts/**/*.json",
        "regions/*.json",
        "decisions/*.md",
    ]
    seen_files = {c["file"] for c in candidates}
    for pattern in extra_globs:
        for path in sorted(REPO_ROOT.glob(pattern)):
            rel = path.relative_to(REPO_ROOT).as_posix()
            if rel in seen_files:
                continue
            candidates.append(
                {
                    "id": f"file:{rel}",
                    "file": rel,
                    "heading": path.name,
                    "level": 1,
                    "start_line": 1,
                    "end_line": None,
                    "line_count": None,
                    "summary": f"Repository file {rel}",
                }
            )
    return candidates


def score_offline(task: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    task_tokens = tokenize(task)
    scored: list[dict[str, Any]] = []
    for item in candidates:
        heading_tokens = tokenize(f"{item['file']} {item['heading']}")
        summary_tokens = tokenize(str(item.get("summary", "")))
        if not task_tokens:
            score = 0.0
        else:
            heading_hits = len(task_tokens & heading_tokens)
            summary_hits = len(task_tokens & summary_tokens)
            raw = (2.0 * heading_hits + summary_hits) / (2.0 * len(task_tokens))
            score = round(min(1.0, raw), 4)
        scored.append({**item, "score": score})
    return scored


def score_with_jev(
    task: str,
    candidates: list[dict[str, Any]],
    *,
    api_key: str,
    model: str,
    batch_size: int,
    timeout_s: float,
) -> tuple[list[dict[str, Any]], str]:
    """Score each candidate via TypeSafe Jev parallel Noul questions."""
    scored: list[dict[str, Any]] = []
    resolved_model = model

    for start in range(0, len(candidates), batch_size):
        batch = candidates[start : start + batch_size]
        questions: dict[str, dict[str, str]] = {}
        for idx, item in enumerate(batch):
            loc = (
                f"L{item['start_line']}-L{item['end_line']}"
                if item.get("end_line")
                else "full file"
            )
            summary = item.get("summary") or ""
            questions[f"q_{idx}"] = {
                "type": "noul",
                "instructions": (
                    f"A coding agent needs to read '{item['file']}' "
                    f"({item['heading']}, {loc}) to complete the task. "
                    f"Summary: {summary}"
                ),
            }

        body = json.dumps(
            {
                "model": model,
                "state": {
                    "repository": "onech-aiapps",
                    "task": task,
                },
                "questions": questions,
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            TYPESAFE_ENDPOINT,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        resolved_model = str(payload.get("model", resolved_model))
        answers = payload.get("answers", {})
        for idx, item in enumerate(batch):
            ans = answers.get(f"q_{idx}", {})
            noul_val = float(ans.get("noul", 0.0))
            scored.append({**item, "score": round(noul_val, 4)})

    return scored, resolved_model


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", help="Short description of the coding or design task")
    parser.add_argument(
        "--index",
        type=Path,
        default=DEFAULT_INDEX,
        help="Path to spec-index.json (default: docs/spec-index.json)",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=8,
        help="Maximum number of entries to return (default: 8)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.5,
        help="Minimum relevance score 0..1 when using Jev (default: 0.5)",
    )
    parser.add_argument(
        "--model",
        default="jev-latest",
        help="TypeSafe Jev model ID (default: jev-latest)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=25,
        help="Parallel Noul questions per Jev request (default: 25)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="HTTP timeout in seconds per Jev request (default: 30)",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Force local deterministic fallback without calling api.typesafe.ai",
    )
    args = parser.parse_args(argv)

    candidates = load_candidates(args.index)
    api_key = "" if args.offline else os.environ.get("TYPESAFE_API_KEY", "").strip()

    mode = "offline_fallback"
    model_used: str | None = None

    if api_key:
        try:
            scored, model_used = score_with_jev(
                args.task,
                candidates,
                api_key=api_key,
                model=args.model,
                batch_size=args.batch_size,
                timeout_s=args.timeout,
            )
            mode = "typesafe_jev"
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
            print(
                f"WARN: TypeSafe Jev call failed ({type(exc).__name__}); "
                "falling back to local lexical scoring.",
                file=sys.stderr,
            )
            scored = score_offline(args.task, candidates)
    else:
        scored = score_offline(args.task, candidates)

    scored.sort(key=lambda x: (-x["score"], x["file"], x.get("start_line") or 0))
    if mode == "typesafe_jev":
        selected = [x for x in scored if x["score"] >= args.threshold][: args.top_k]
    else:
        selected = [x for x in scored if x["score"] > 0][: args.top_k]

    output = {
        "schema_version": "1",
        "mode": mode,
        "model": model_used,
        "task": args.task,
        "selected": [
            {
                "id": item["id"],
                "file": item["file"],
                "heading": item["heading"],
                "start_line": item["start_line"],
                "end_line": item["end_line"],
                "score": item["score"],
            }
            for item in selected
        ],
    }
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
