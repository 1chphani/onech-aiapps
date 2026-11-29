"""Canonical JSON envelope renderer, human formatter, and stderr logger for `onech aiapps`."""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Any

from onech.aiapps.errors import ExitCode, OnechError

__all__ = [
    "build_envelope",
    "compute_content_hash",
    "emit_error",
    "emit_result",
    "log_stderr",
    "resolve_output_mode",
]


def resolve_output_mode(output: str | None, json_flag: bool) -> str:
    """Resolve output mode (`json` | `human`); defaults to `json` when stdout is not a TTY."""
    if json_flag:
        return "json"
    if output is not None:
        normalized = output.strip().lower()
        if normalized in {"json", "human"}:
            return normalized
        raise OnechError(
            f"Unsupported --output format {output!r}.",
            code="ONECH_OUTPUT_FORMAT_INVALID",
            exit_code=ExitCode.USAGE,
            valid_values=["human", "json"],
            remediation="Pass --output json or --output human.",
        )
    return "human" if sys.stdout.isatty() else "json"


def compute_content_hash(
    *,
    command: str,
    ok: bool,
    exit_code: int,
    data: dict[str, Any] | None,
    error: dict[str, Any] | None,
) -> str:
    """Compute canonical SHA-256 hash over envelope fields (excluding `content_hash`)."""
    payload = {
        "schema_version": "1.0",
        "command": command,
        "ok": ok,
        "exit_code": exit_code,
        "data": data,
        "error": error,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def build_envelope(
    *,
    command: str,
    exit_code: ExitCode | int,
    data: dict[str, Any] | None = None,
    error: OnechError | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct a canonical dict conforming to `contracts/v1/cli-envelope.schema.json`."""
    code_int = int(exit_code)
    ok = code_int == int(ExitCode.OK)
    err_dict: dict[str, Any] | None = error.to_dict() if isinstance(error, OnechError) else error
    content_hash = compute_content_hash(
        command=command,
        ok=ok,
        exit_code=code_int,
        data=data,
        error=err_dict,
    )
    return {
        "schema_version": "1.0",
        "command": command,
        "ok": ok,
        "exit_code": code_int,
        "content_hash": content_hash,
        "data": data,
        "error": err_dict,
    }


def log_stderr(message: str) -> None:
    """Write diagnostic log lines strictly to stderr (never stdout)."""
    sys.stderr.write(f"{message}\n")


def emit_result(
    *,
    command: str,
    exit_code: ExitCode | int,
    data: dict[str, Any] | None,
    output_mode: str,
    error: OnechError | dict[str, Any] | None = None,
    human_text: str | None = None,
) -> dict[str, Any]:
    """Emit either canonical JSON envelope or human-readable output to stdout."""
    envelope = build_envelope(
        command=command,
        exit_code=exit_code,
        data=data,
        error=error,
    )
    if output_mode == "json":
        sys.stdout.write(json.dumps(envelope, sort_keys=True, indent=2) + "\n")
    else:
        if human_text is not None:
            sys.stdout.write(human_text.rstrip("\n") + "\n")
        elif error is not None:
            err_obj = error.to_dict() if isinstance(error, OnechError) else error
            sys.stdout.write(
                f"[{err_obj['code']}] {err_obj['cause']}\nRemediation: {err_obj['remediation']}\n"
            )
        else:
            sys.stdout.write(json.dumps(data or {}, sort_keys=True, indent=2) + "\n")
    return envelope


def emit_error(
    *,
    command: str,
    error: OnechError,
    output_mode: str,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Emit a structured error envelope and log summary to stderr."""
    log_stderr(f"ERROR [{error.code}] (exit {int(error.exit_code)}): {error.cause}")
    return emit_result(
        command=command,
        exit_code=error.exit_code,
        data=data,
        error=error,
        output_mode=output_mode,
    )
