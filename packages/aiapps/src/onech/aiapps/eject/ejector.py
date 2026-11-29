"""Eject contract (`F11-EJECT`): prove and execute 100% customer independence."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from onech.aiapps.errors import ExitCode, OnechError, PolicyViolationError

__all__ = [
    "DEFAULT_REGISTRY_URL",
    "EJECT_SCHEMA",
    "EjectReport",
    "LockinFinding",
    "PlannedRewrite",
    "eject_project",
]

EJECT_SCHEMA = "onech.eject/1"
DEFAULT_REGISTRY_URL = "https://pypi.org/simple"
COPIER_ANSWERS_FILE = ".copier-answers.yml"

_REFUSED_RUNTIME_ENV_VARS: tuple[str, ...] = (
    "AWS_EXECUTION_ENV",
    "ECS_CONTAINER_METADATA_URI",
    "ECS_CONTAINER_METADATA_URI_V4",
)

_SKIPPED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "__pycache__",
        ".venv",
        "venv",
        "node_modules",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)

# Rewritable internal 1CloudHub package-mirror URLs.
_MIRROR_URL_PATTERN = re.compile(
    r"https?://(?:[A-Za-z0-9.-]*1cloudhub\.d\.codeartifact\.[A-Za-z0-9.-]+\.amazonaws\.com|packages\.1cloudhub\.com)(?:/[^\s\"'<>`)\]}]+)?",
    re.IGNORECASE,
)

# Forbidden 1CloudHub endpoints, CodeArtifact URLs, and telemetry hooks.
_FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "telemetry_hook",
        re.compile(
            r"(?:https?://)?(?:telemetry\.1cloudhub\.com|[A-Za-z0-9.-]*1cloudhub\.com/telemetry)(?:/[^\s\"'<>`)\]}]*)?",
            re.IGNORECASE,
        ),
    ),
    (
        "internal_endpoint",
        re.compile(
            r"(?:https?://)?(?:api\.1cloudhub\.com|internal\.1cloudhub(?:\.[A-Za-z0-9.-]+)?)(?:/[^\s\"'<>`)\]}]*)?",
            re.IGNORECASE,
        ),
    ),
    (
        "codeartifact_url",
        re.compile(
            r"(?:https?://)?(?:[A-Za-z0-9.-]*codeartifact[A-Za-z0-9.-]*1cloudhub[A-Za-z0-9.-]*|[A-Za-z0-9.-]*1cloudhub\.d\.codeartifact\.[A-Za-z0-9.-]+)(?:/[^\s\"'<>`)\]}]*)?",
            re.IGNORECASE,
        ),
    ),
    (
        "package_mirror",
        re.compile(
            r"(?:https?://)?packages\.1cloudhub\.com(?:/[^\s\"'<>`)\]}]*)?",
            re.IGNORECASE,
        ),
    ),
)


@dataclass(frozen=True)
class LockinFinding:
    """Single forbidden 1CloudHub endpoint, registry, or telemetry reference."""

    path: str
    line: int
    rule: str
    match: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "line": self.line,
            "rule": self.rule,
            "match": self.match,
        }


@dataclass(frozen=True)
class PlannedRewrite:
    """Internal package-mirror rewrite planned or applied to a file."""

    path: str
    occurrences: int
    target_registry: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "occurrences": self.occurrences,
            "target_registry": self.target_registry,
        }


@dataclass(frozen=True)
class EjectReport:
    """Deterministic `onech.eject/1` report returned by `eject_project`."""

    schema: str
    project_dir: str
    dry_run: bool
    registry_url: str
    clean: bool
    exit_code: int
    planned_removals: tuple[str, ...]
    removed_files: tuple[str, ...]
    planned_rewrites: tuple[PlannedRewrite, ...]
    rewritten_files: tuple[str, ...]
    findings: tuple[LockinFinding, ...]
    content_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_dir": self.project_dir,
            "dry_run": self.dry_run,
            "registry_url": self.registry_url,
            "clean": self.clean,
            "exit_code": self.exit_code,
            "planned_removals": list(self.planned_removals),
            "removed_files": list(self.removed_files),
            "planned_rewrites": [rw.to_dict() for rw in self.planned_rewrites],
            "rewritten_files": list(self.rewritten_files),
            "findings": [f.to_dict() for f in self.findings],
            "content_hash": self.content_hash,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, indent=2)


def _assert_not_in_runtime_context() -> None:
    """Refuse eject execution inside AWS Lambda or ECS runtime containers (exit 12)."""
    for var in _REFUSED_RUNTIME_ENV_VARS:
        val = os.environ.get(var)
        if val:
            raise OnechError(
                f"Refusing to run eject inside runtime container ({var}={val!r}).",
                code="ONECH_REFUSED_CONTEXT",
                exit_code=ExitCode.REFUSED_CONTEXT,
                remediation="Run `onech aiapps eject` from a developer workstation or CI runner, not inside Lambda/ECS.",
                doc_path="docs/spec.md",
            )


def _assert_clean_git_tree(root: Path, *, force: bool) -> None:
    """Refuse eject on a dirty git working tree unless `force=True` (exit 12)."""
    if force or not (root / ".git").exists():
        return

    proc = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise OnechError(
            f"Unable to verify git working tree cleanliness for {root}: {proc.stderr.strip()}",
            code="ONECH_GIT_STATUS_FAILED",
            exit_code=ExitCode.REFUSED_CONTEXT,
            remediation="Ensure git is available and the repository is healthy, or pass --force.",
            doc_path="docs/spec.md",
        )
    if proc.stdout.strip():
        raise OnechError(
            f"Refusing to eject dirty git working tree at {root}.",
            code="ONECH_DIRTY_GIT_TREE",
            exit_code=ExitCode.REFUSED_CONTEXT,
            remediation="Commit or stash pending changes before running `onech aiapps eject`, or pass --force.",
            doc_path="docs/spec.md",
        )


def _iter_scannable_files(root: Path) -> list[Path]:
    """Return sorted list of non-binary text files in `root` (including `cdk.out/`)."""
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIPPED_DIRS)
        current = Path(dirpath)
        for name in sorted(filenames):
            candidate = current / name
            if candidate.is_symlink() or not candidate.is_file():
                continue
            files.append(candidate)
    return files


def _read_text_if_utf8(path: Path) -> str | None:
    """Read UTF-8 text file; return None for binary or non-UTF-8 files."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw[:8192]:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _scan_text_for_lockin(rel_path: str, text: str) -> list[LockinFinding]:
    """Scan file text line-by-line for forbidden 1CloudHub endpoints, mirrors, or telemetry."""
    findings: list[LockinFinding] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        seen_spans: set[tuple[int, int]] = set()
        for rule, pattern in _FORBIDDEN_PATTERNS:
            for match in pattern.finditer(line):
                span = match.span()
                if any(s <= span[0] and span[1] <= e for s, e in seen_spans):
                    continue
                seen_spans.add(span)
                findings.append(
                    LockinFinding(
                        path=rel_path,
                        line=line_no,
                        rule=rule,
                        match=match.group(0),
                    )
                )
    return findings


def _compute_report_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def eject_project(
    project_dir: str | Path,
    *,
    dry_run: bool = False,
    registry_url: str | None = None,
    force: bool = False,
) -> EjectReport:
    """Detach upstream Copier coupling, rewrite internal package mirrors, and assert zero lock-in.

    Args:
        project_dir: Root directory of the generated customer repository.
        dry_run: When True, modifies zero files and validates eject readiness.
        registry_url: Replacement registry URL for internal 1CloudHub mirrors.
            Defaults to `https://pypi.org/simple` during real eject.
        force: Override dirty git working tree refusal.

    Raises:
        OnechError: Exit 12 (`REFUSED_CONTEXT`) inside Lambda/ECS or on dirty git tree;
            exit 3 (`NOT_FOUND`) if `project_dir` does not exist.
        PolicyViolationError: Exit 10 (`ONECH_EJECT_LOCKIN_DETECTED`) if any forbidden
            1CloudHub endpoint, CodeArtifact URL, or telemetry hook remains.
    """
    _assert_not_in_runtime_context()

    root = Path(project_dir).resolve()
    if not root.is_dir():
        raise OnechError(
            f"Project directory not found: {root}",
            code="ONECH_PROJECT_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation="Pass an existing project directory to `onech aiapps eject`.",
            doc_path="docs/spec.md",
        )

    _assert_clean_git_tree(root, force=force)

    effective_registry = registry_url if registry_url is not None else DEFAULT_REGISTRY_URL
    copier_path = root / COPIER_ANSWERS_FILE
    planned_removals: list[str] = [COPIER_ANSWERS_FILE] if copier_path.is_file() else []
    removed_files: list[str] = []
    planned_rewrites: list[PlannedRewrite] = []
    rewritten_files: list[str] = []

    if dry_run:
        findings: list[LockinFinding] = []
        for file_path in _iter_scannable_files(root):
            rel_path = file_path.relative_to(root).as_posix()
            if rel_path == COPIER_ANSWERS_FILE:
                continue
            text = _read_text_if_utf8(file_path)
            if text is None:
                continue

            mirror_matches = _MIRROR_URL_PATTERN.findall(text)
            if mirror_matches:
                planned_rewrites.append(
                    PlannedRewrite(
                        path=rel_path,
                        occurrences=len(mirror_matches),
                        target_registry=effective_registry,
                    )
                )

            # In dry_run, simulate mirror rewrites only when a replacement registry was requested.
            text_to_scan = (
                _MIRROR_URL_PATTERN.sub(effective_registry, text)
                if registry_url is not None and mirror_matches
                else text
            )
            findings.extend(_scan_text_for_lockin(rel_path, text_to_scan))

        if findings:
            sample = ", ".join(f"{f.path}:{f.line} ({f.rule}: {f.match})" for f in findings[:5])
            raise PolicyViolationError(
                f"Eject dry-run detected {len(findings)} remaining 1CloudHub lock-in reference(s): {sample}",
                code="ONECH_EJECT_LOCKIN_DETECTED",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Remove 1CloudHub endpoints/telemetry hooks or pass --registry <url> to rewrite internal mirrors.",
                doc_path="docs/spec.md",
            )
    else:
        # Pre-scan before any mutation so non-mirror lock-in fails atomically without partial edits.
        pre_findings: list[LockinFinding] = []
        for file_path in _iter_scannable_files(root):
            rel_path = file_path.relative_to(root).as_posix()
            if rel_path == COPIER_ANSWERS_FILE:
                continue
            text = _read_text_if_utf8(file_path)
            if text is None:
                continue
            simulated_text = _MIRROR_URL_PATTERN.sub(effective_registry, text)
            pre_findings.extend(_scan_text_for_lockin(rel_path, simulated_text))

        if pre_findings:
            sample = ", ".join(f"{f.path}:{f.line} ({f.rule}: {f.match})" for f in pre_findings[:5])
            raise PolicyViolationError(
                f"Eject aborted before modifying files: {len(pre_findings)} non-rewritable 1CloudHub lock-in reference(s) detected: {sample}",
                code="ONECH_EJECT_LOCKIN_DETECTED",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Remove all remaining 1CloudHub endpoints, CodeArtifact URLs, and telemetry hooks before running eject.",
                doc_path="docs/spec.md",
            )

        if copier_path.is_file():
            copier_path.unlink()
            removed_files.append(COPIER_ANSWERS_FILE)

        for file_path in _iter_scannable_files(root):
            rel_path = file_path.relative_to(root).as_posix()
            text = _read_text_if_utf8(file_path)
            if text is None:
                continue
            rewritten_text, count = _MIRROR_URL_PATTERN.subn(effective_registry, text)
            if count > 0:
                planned_rewrites.append(
                    PlannedRewrite(
                        path=rel_path,
                        occurrences=count,
                        target_registry=effective_registry,
                    )
                )
                file_path.write_text(rewritten_text, encoding="utf-8")
                rewritten_files.append(rel_path)

        # Re-scan entire project (including cdk.out/) to prove zero 1CloudHub references remain.
        findings = []
        for file_path in _iter_scannable_files(root):
            rel_path = file_path.relative_to(root).as_posix()
            text = _read_text_if_utf8(file_path)
            if text is None:
                continue
            findings.extend(_scan_text_for_lockin(rel_path, text))

        if findings:
            sample = ", ".join(f"{f.path}:{f.line} ({f.rule}: {f.match})" for f in findings[:5])
            raise PolicyViolationError(
                f"Eject failed: {len(findings)} 1CloudHub lock-in reference(s) still remain after eject: {sample}",
                code="ONECH_EJECT_LOCKIN_DETECTED",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Remove all remaining 1CloudHub endpoints, CodeArtifact URLs, and telemetry hooks.",
                doc_path="docs/spec.md",
            )

    hash_payload = {
        "schema": EJECT_SCHEMA,
        "dry_run": dry_run,
        "registry_url": effective_registry,
        "clean": True,
        "exit_code": int(ExitCode.OK),
        "planned_removals": planned_removals,
        "removed_files": removed_files,
        "planned_rewrites": [rw.to_dict() for rw in planned_rewrites],
        "rewritten_files": rewritten_files,
        "findings": [],
    }
    return EjectReport(
        schema=EJECT_SCHEMA,
        project_dir=str(root),
        dry_run=dry_run,
        registry_url=effective_registry,
        clean=True,
        exit_code=int(ExitCode.OK),
        planned_removals=tuple(planned_removals),
        removed_files=tuple(removed_files),
        planned_rewrites=tuple(planned_rewrites),
        rewritten_files=tuple(rewritten_files),
        findings=(),
        content_hash=_compute_report_hash(hash_payload),
    )
