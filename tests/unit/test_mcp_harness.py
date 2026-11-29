"""Unit tests for `onech.aiapps.mcp` (`P3-MCP-HARNESS`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from onech.aiapps.errors import ExitCode, PolicyViolationError, QuotaExceededError
from onech.aiapps.mcp import (
    DEFAULT_MCP_TOOL_NAMES,
    McpHarness,
    McpInvocationResult,
    McpToolDefinition,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_ENVELOPE_SCHEMA_PATH = REPO_ROOT / "contracts" / "v1" / "cli-envelope.schema.json"
ERROR_SCHEMA_PATH = REPO_ROOT / "contracts" / "v1" / "error.schema.json"


def _validate_cli_envelope(envelope: dict[str, Any]) -> None:
    schema = json.loads(CLI_ENVELOPE_SCHEMA_PATH.read_text(encoding="utf-8"))
    error_schema = json.loads(ERROR_SCHEMA_PATH.read_text(encoding="utf-8"))
    # Resolve local $ref to error.schema.json offline without network access
    schema["properties"]["error"]["anyOf"][1] = error_schema
    validator: Any = jsonschema.Draft202012Validator(schema)
    errors = list(validator.iter_errors(envelope))
    assert not errors, "cli-envelope.schema.json violations: " + "; ".join(
        e.message for e in errors
    )


def test_mcp_harness_registers_six_readonly_cli_tools() -> None:
    """Default McpHarness registers discover, deps, compose, validate, preflight, gate as read-only."""
    harness = McpHarness()
    tools = harness.list_tools()
    names = [t["name"] for t in tools]
    assert set(names) == set(DEFAULT_MCP_TOOL_NAMES)
    assert names == sorted(DEFAULT_MCP_TOOL_NAMES)

    for descriptor in tools:
        assert descriptor["annotations"]["effect"] == "read"
        assert descriptor["annotations"]["readOnlyHint"] is True
        assert descriptor["annotations"]["destructiveHint"] is False
        assert descriptor["inputSchema"]["type"] == "object"


def test_mcp_harness_call_tool_returns_valid_cli_envelope() -> None:
    """call_tool returns deterministic McpInvocationResult matching cli-envelope.schema.json."""
    harness = McpHarness(
        handlers={
            "validate": lambda args: {
                "config_path": args.get("config_path", "onech.yaml"),
                "valid": True,
            },
        }
    )
    result = harness.call_tool("validate", {"config_path": "onech.yaml"})
    assert isinstance(result, McpInvocationResult)
    assert result.ok is True
    assert result.exit_code == 0
    assert result.command == "onech aiapps validate"
    assert result.data == {"config_path": "onech.yaml", "valid": True}
    assert result.error is None
    _validate_cli_envelope(result.to_envelope())


def test_mcp_harness_unknown_tool_returns_not_found_envelope() -> None:
    """Calling an unregistered tool returns a schema-valid NOT_FOUND error envelope."""
    harness = McpHarness()
    result = harness.call_tool("does_not_exist", {})
    assert result.ok is False
    assert result.exit_code == int(ExitCode.NOT_FOUND)
    assert result.error is not None
    assert result.error["code"] == "ONECH_MCP_TOOL_NOT_FOUND"
    _validate_cli_envelope(result.to_envelope())


def test_mcp_harness_rejects_write_or_outbound_tools_without_hitl() -> None:
    """Registering write or outbound MCP tools without requires_hitl=True raises PolicyViolationError."""
    harness = McpHarness()
    for bad_effect in ("write", "outbound"):
        tool = McpToolDefinition(
            name=f"bad_{bad_effect}",
            description="Unsafe destructive tool",
            effect=bad_effect,
            requires_hitl=False,
            cli_command=f"onech aiapps {bad_effect}",
        )
        with pytest.raises(PolicyViolationError) as exc_info:
            harness.register_tool(tool, lambda args: {"ok": True})
        assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
        assert exc_info.value.code == "ONECH_MCP_WRITE_TOOL_FORBIDDEN"


def test_mcp_harness_enforces_payload_cap_and_session_quota() -> None:
    """call_tool enforces max_payload_bytes and max_calls_per_session circuit breaker."""
    harness = McpHarness(max_payload_bytes=256, max_calls_per_session=2)

    # Payload cap exceeded
    with pytest.raises(PolicyViolationError) as exc_payload:
        harness.call_tool("discover", {"requirements_path": "x" * 300})
    assert exc_payload.value.code == "ONECH_MCP_PAYLOAD_TOO_LARGE"
    assert harness.calls_used == 0

    # Session call quota circuit breaker
    assert harness.call_tool("discover", {"requirements_path": "req.yaml"}).ok is True
    assert harness.call_tool("gate", {"mode": "pr"}).ok is True
    assert harness.calls_used == 2

    with pytest.raises(QuotaExceededError) as exc_quota:
        harness.call_tool("validate", {"config_path": "onech.yaml"})
    assert exc_quota.value.code == "ONECH_MCP_SESSION_QUOTA_EXCEEDED"
    assert exc_quota.value.http_status == 429

    harness.reset_session()
    assert harness.calls_used == 0
    assert harness.call_tool("validate", {"config_path": "onech.yaml"}).ok is True
