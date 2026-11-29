"""Bounded MCP tool harness backed by read-only `onech aiapps` CLI commands (`P3-MCP-HARNESS`)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from onech.aiapps.errors import (
    ConfigError,
    ExitCode,
    OnechError,
    PolicyViolationError,
    QuotaExceededError,
)

__all__ = [
    "DEFAULT_MCP_TOOL_NAMES",
    "McpHarness",
    "McpInvocationResult",
    "McpToolDefinition",
]

McpToolEffect = Literal["read", "write", "outbound"]
McpHandler = Callable[[dict[str, Any]], dict[str, Any]]

DEFAULT_MCP_TOOL_NAMES: tuple[str, ...] = (
    "discover",
    "deps",
    "compose",
    "validate",
    "preflight",
    "gate",
)


class McpToolDefinition(BaseModel):
    """MCP tool descriptor with explicit effect classification and JSON Schema inputs."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    effect: McpToolEffect = "read"
    requires_hitl: bool = False
    cli_command: str = Field(min_length=1)
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        }
    )

    @field_validator("name", "description", "cli_command")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must be a non-empty string")
        return cleaned

    def to_mcp_descriptor(self) -> dict[str, Any]:
        """Serialize to an MCP-compatible JSON schema tool descriptor."""
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {
                "effect": self.effect,
                "readOnlyHint": self.effect == "read",
                "destructiveHint": self.effect in {"write", "outbound"},
                "requiresHitl": self.requires_hitl,
                "cliCommand": self.cli_command,
            },
        }


class McpInvocationResult(BaseModel):
    """Structured tool invocation result matching `contracts/v1/cli-envelope.schema.json`."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    command: str = Field(min_length=1)
    ok: bool
    exit_code: int
    content_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    data: dict[str, Any] | None = None
    error: dict[str, Any] | None = None

    def to_envelope(self) -> dict[str, Any]:
        """Return a plain dict conforming to `contracts/v1/cli-envelope.schema.json`."""
        return self.model_dump(mode="json")


def _compute_envelope_hash(
    *,
    command: str,
    ok: bool,
    exit_code: int,
    data: dict[str, Any] | None,
    error: dict[str, Any] | None,
) -> str:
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


def _make_envelope(
    *,
    command: str,
    exit_code: ExitCode | int,
    data: dict[str, Any] | None = None,
    error: OnechError | dict[str, Any] | None = None,
) -> McpInvocationResult:
    code_int = int(exit_code)
    ok = code_int == int(ExitCode.OK)
    err_dict: dict[str, Any] | None = error.to_dict() if isinstance(error, OnechError) else error
    return McpInvocationResult(
        schema_version="1.0",
        command=command,
        ok=ok,
        exit_code=code_int,
        content_hash=_compute_envelope_hash(
            command=command,
            ok=ok,
            exit_code=code_int,
            data=data,
            error=err_dict,
        ),
        data=data,
        error=err_dict,
    )


def _default_cli_tool_definitions() -> list[McpToolDefinition]:
    return [
        McpToolDefinition(
            name="discover",
            description="Inspect a requirements file or repository and identify candidate capabilities (read-only).",
            effect="read",
            cli_command="onech aiapps discover",
            input_schema={
                "type": "object",
                "properties": {
                    "requirements_path": {"type": "string", "minLength": 1},
                    "format": {"type": "string", "enum": ["json", "human"]},
                },
                "additionalProperties": False,
            },
        ),
        McpToolDefinition(
            name="deps",
            description="Resolve required packages, extras, and pre-generate/pre-deploy gates (read-only).",
            effect="read",
            cli_command="onech aiapps deps",
            input_schema={
                "type": "object",
                "properties": {
                    "config_path": {"type": "string", "minLength": 1},
                    "phase": {"type": "string", "enum": ["pre_generate", "pre_deploy"]},
                },
                "additionalProperties": False,
            },
        ),
        McpToolDefinition(
            name="compose",
            description="Compose a deterministic solution blueprint from requirements (read-only dry-run).",
            effect="read",
            cli_command="onech aiapps compose",
            input_schema={
                "type": "object",
                "properties": {
                    "requirements_path": {"type": "string", "minLength": 1},
                    "dry_run": {"type": "boolean"},
                },
                "additionalProperties": False,
            },
        ),
        McpToolDefinition(
            name="validate",
            description="Validate onech.yaml, residency rules, and contracts offline (read-only).",
            effect="read",
            cli_command="onech aiapps validate",
            input_schema={
                "type": "object",
                "properties": {
                    "config_path": {"type": "string", "minLength": 1},
                },
                "additionalProperties": False,
            },
        ),
        McpToolDefinition(
            name="preflight",
            description="Run preflight policy, dependency, and environment readiness checks (read-only).",
            effect="read",
            cli_command="onech aiapps preflight",
            input_schema={
                "type": "object",
                "properties": {
                    "config_path": {"type": "string", "minLength": 1},
                    "offline": {"type": "boolean"},
                },
                "additionalProperties": False,
            },
        ),
        McpToolDefinition(
            name="gate",
            description="Run the offline PR verification gate (L0-L5b, zero AWS credentials, read-only).",
            effect="read",
            cli_command="onech aiapps gate",
            input_schema={
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["pr", "release"]},
                },
                "additionalProperties": False,
            },
        ),
    ]


def _make_default_handler(tool: McpToolDefinition) -> McpHandler:
    def _handler(arguments: dict[str, Any]) -> dict[str, Any]:
        return {
            "tool": tool.name,
            "cli_command": tool.cli_command,
            "effect": tool.effect,
            "arguments": dict(arguments),
            "status": "ready",
        }

    return _handler


class McpHarness:
    """Bounded MCP tool harness with payload caps, read-only default tools, and session quotas."""

    def __init__(
        self,
        *,
        max_payload_bytes: int = 65_536,
        max_calls_per_session: int = 20,
        handlers: Mapping[str, McpHandler] | None = None,
    ) -> None:
        if max_payload_bytes < 128:
            raise ConfigError(
                f"max_payload_bytes must be >= 128; got {max_payload_bytes}.",
                code="ONECH_MCP_CONFIG_INVALID",
                remediation="Set max_payload_bytes to at least 128 bytes.",
            )
        if max_calls_per_session < 1:
            raise ConfigError(
                f"max_calls_per_session must be >= 1; got {max_calls_per_session}.",
                code="ONECH_MCP_CONFIG_INVALID",
                remediation="Set max_calls_per_session to a positive integer.",
            )

        self._max_payload_bytes = max_payload_bytes
        self._max_calls_per_session = max_calls_per_session
        self._calls_used = 0
        self._tools: dict[str, McpToolDefinition] = {}
        self._handlers: dict[str, McpHandler] = {}

        custom_handlers = dict(handlers or {})
        for tool in _default_cli_tool_definitions():
            handler = custom_handlers.get(tool.name, _make_default_handler(tool))
            self.register_tool(tool, handler)

    @property
    def max_payload_bytes(self) -> int:
        """Return the maximum permitted serialized argument/response payload in bytes."""
        return self._max_payload_bytes

    @property
    def max_calls_per_session(self) -> int:
        """Return the maximum number of tool calls permitted per session."""
        return self._max_calls_per_session

    @property
    def calls_used(self) -> int:
        """Return the number of tool calls executed in the current session."""
        return self._calls_used

    def reset_session(self) -> None:
        """Reset the session call counter."""
        self._calls_used = 0

    def register_tool(self, tool: McpToolDefinition, handler: McpHandler) -> None:
        """Register a bounded MCP tool, rejecting write/outbound tools without HITL."""
        if tool.effect in {"write", "outbound"} and not tool.requires_hitl:
            raise PolicyViolationError(
                f"MCP tool {tool.name!r} with effect={tool.effect!r} requires HITL approval "
                "(requires_hitl=True).",
                code="ONECH_MCP_WRITE_TOOL_FORBIDDEN",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation=(
                    "Keep MCP tools read-only (effect='read') or explicitly set requires_hitl=True."
                ),
            )
        if not callable(handler):
            raise ConfigError(
                f"Handler for MCP tool {tool.name!r} must be callable.",
                code="ONECH_MCP_HANDLER_INVALID",
                remediation="Provide a callable handler accepting dict[str, Any].",
            )
        self._tools[tool.name] = tool
        self._handlers[tool.name] = handler

    def list_tools(self) -> list[dict[str, Any]]:
        """Return MCP-compatible JSON schema descriptors sorted deterministically by name."""
        return [self._tools[name].to_mcp_descriptor() for name in sorted(self._tools)]

    def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
    ) -> McpInvocationResult:
        """Invoke a registered MCP tool under session quota and payload-size circuit breakers."""
        if self._calls_used >= self._max_calls_per_session:
            raise QuotaExceededError(
                f"MCP session call limit reached ({self._calls_used}/{self._max_calls_per_session}).",
                code="ONECH_MCP_SESSION_QUOTA_EXCEEDED",
                remediation="Start a new session or raise max_calls_per_session within policy bounds.",
            )

        tool = self._tools.get(name)
        if tool is None:
            not_found = OnechError(
                f"Unknown MCP tool {name!r}.",
                code="ONECH_MCP_TOOL_NOT_FOUND",
                exit_code=ExitCode.NOT_FOUND,
                valid_values=sorted(self._tools),
                remediation="Call list_tools() to discover registered MCP tools.",
            )
            return _make_envelope(
                command=f"onech aiapps mcp {name}",
                exit_code=ExitCode.NOT_FOUND,
                data=None,
                error=not_found,
            )

        args_dict: dict[str, Any] = dict(arguments) if arguments is not None else {}
        encoded_args = json.dumps(args_dict, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(encoded_args) > self._max_payload_bytes:
            raise PolicyViolationError(
                f"MCP tool {name!r} argument payload ({len(encoded_args)} bytes) exceeds "
                f"max_payload_bytes ({self._max_payload_bytes}).",
                code="ONECH_MCP_PAYLOAD_TOO_LARGE",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Reduce argument payload size or pass file paths instead of inline blobs.",
            )

        if tool.effect in {"write", "outbound"}:
            proposer = str(args_dict.get("proposer_id", "")).strip()
            approver = str(args_dict.get("approver_id", "")).strip()
            approved = bool(args_dict.get("hitl_approved", False))
            if not approved or not proposer or not approver or proposer == approver:
                raise PolicyViolationError(
                    f"MCP tool {name!r} with effect={tool.effect!r} requires valid HITL approval "
                    "(hitl_approved=True and proposer_id != approver_id).",
                    code="ONECH_MCP_HITL_REQUIRED",
                    exit_code=ExitCode.APPROVAL_MISSING,
                    remediation="Obtain distinct human approver sign-off before invoking write/outbound tools.",
                )

        self._calls_used += 1
        handler = self._handlers[name]
        try:
            raw_result = handler(args_dict)
        except OnechError as err:
            return _make_envelope(
                command=tool.cli_command,
                exit_code=err.exit_code,
                data=None,
                error=err,
            )

        encoded_res = json.dumps(raw_result, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(encoded_res) > self._max_payload_bytes:
            raise PolicyViolationError(
                f"MCP tool {name!r} response payload ({len(encoded_res)} bytes) exceeds "
                f"max_payload_bytes ({self._max_payload_bytes}).",
                code="ONECH_MCP_RESPONSE_TOO_LARGE",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Paginate or summarize tool output within max_payload_bytes.",
            )

        return _make_envelope(
            command=tool.cli_command,
            exit_code=ExitCode.OK,
            data=raw_result,
            error=None,
        )
