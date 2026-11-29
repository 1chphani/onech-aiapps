"""Structured errors and canonical 15-code CLI exit matrix for `onech.aiapps`."""

from __future__ import annotations

from enum import IntEnum
from typing import Any

__all__ = [
    "EXIT_CODE_HTTP_STATUS",
    "AuthError",
    "ConfigError",
    "DeadlineExceededError",
    "ExitCode",
    "ExternalServiceError",
    "LoopDetectedError",
    "MaxHopsExceededError",
    "OnechError",
    "PolicyViolationError",
    "QuotaExceededError",
    "ResidencyError",
]


class ExitCode(IntEnum):
    """Canonical 15-code CLI exit matrix (docs/spec.md §CLI for agents)."""

    OK = 0
    INTERNAL_ERROR = 1
    NOT_FOUND = 3
    AUTH = 4
    RETRYABLE = 5
    UNHEALTHY = 6
    GATE_FAILED = 7
    POLICY_CONFLICT = 10
    GAPS_FOUND = 11
    REFUSED_CONTEXT = 12
    APPROVAL_MISSING = 13
    VERSION_SKEW = 14
    DESTRUCTIVE_BLOCKED = 15
    USAGE = 64
    INTERRUPTED = 130


EXIT_CODE_HTTP_STATUS: dict[ExitCode, int | None] = {
    ExitCode.OK: None,
    ExitCode.INTERNAL_ERROR: 500,
    ExitCode.NOT_FOUND: 404,
    ExitCode.AUTH: 401,
    ExitCode.RETRYABLE: 503,
    ExitCode.UNHEALTHY: 503,
    ExitCode.GATE_FAILED: 422,
    ExitCode.POLICY_CONFLICT: 409,
    ExitCode.GAPS_FOUND: 422,
    ExitCode.REFUSED_CONTEXT: 403,
    ExitCode.APPROVAL_MISSING: 403,
    ExitCode.VERSION_SKEW: 409,
    ExitCode.DESTRUCTIVE_BLOCKED: 409,
    ExitCode.USAGE: 400,
    ExitCode.INTERRUPTED: 499,
}


class OnechError(Exception):
    """Structured SDK error matching `contracts/v1/error.schema.json`."""

    default_code: str = "ONECH_INTERNAL_ERROR"
    default_exit_code: ExitCode = ExitCode.INTERNAL_ERROR
    default_retryable: bool = False

    def __init__(
        self,
        cause: str,
        *,
        code: str | None = None,
        exit_code: ExitCode | None = None,
        http_status: int | None = None,
        valid_values: list[str] | tuple[str, ...] | None = None,
        remediation: str = "Inspect the cause and consult the referenced documentation.",
        doc_path: str = "docs/spec.md",
        retryable: bool | None = None,
    ) -> None:
        self.code = code or self.default_code
        self.exit_code = exit_code if exit_code is not None else self.default_exit_code
        self.http_status = (
            http_status if http_status is not None else EXIT_CODE_HTTP_STATUS[self.exit_code]
        )
        self.cause = cause
        self.valid_values: list[str] = list(valid_values) if valid_values is not None else []
        self.remediation = remediation
        self.doc_path = doc_path
        self.retryable = self.default_retryable if retryable is None else retryable
        super().__init__(f"[{self.code}] {self.cause}")

    def to_dict(self) -> dict[str, Any]:
        """Serialize error to a dict conforming to `contracts/v1/error.schema.json`."""
        return {
            "code": self.code,
            "exit_code": int(self.exit_code),
            "http_status": self.http_status,
            "cause": self.cause,
            "valid_values": list(self.valid_values),
            "remediation": self.remediation,
            "doc_path": self.doc_path,
            "retryable": self.retryable,
        }


class ConfigError(OnechError):
    """Invalid configuration schema or value."""

    default_code = "ONECH_CONFIG_INVALID"
    default_exit_code = ExitCode.USAGE


class PolicyViolationError(OnechError):
    """Policy conflict or out-of-scope workflow."""

    default_code = "ONECH_POLICY_CONFLICT"
    default_exit_code = ExitCode.POLICY_CONFLICT


class ResidencyError(PolicyViolationError):
    """Model or service violates configured `data_residency` or sector rules."""

    default_code = "ONECH_RESIDENCY_VIOLATION"
    default_exit_code = ExitCode.POLICY_CONFLICT


class QuotaExceededError(OnechError):
    """Per-tenant, per-run, or per-session budget/quota exceeded."""

    default_code = "ONECH_QUOTA_EXCEEDED"
    default_exit_code = ExitCode.POLICY_CONFLICT

    def __init__(self, cause: str, **kwargs: Any) -> None:
        kwargs.setdefault("http_status", 429)
        super().__init__(cause, **kwargs)


class AuthError(OnechError):
    """Authentication (401) or authorization/RBAC (403) failure."""

    default_code = "ONECH_AUTH_FAILED"
    default_exit_code = ExitCode.AUTH


class ExternalServiceError(OnechError):
    """Transient or downstream AWS/ERP/IdP service error."""

    default_code = "ONECH_EXTERNAL_SERVICE_ERROR"
    default_exit_code = ExitCode.RETRYABLE
    default_retryable = True


class LoopDetectedError(PolicyViolationError):
    """Repeated `(step_id, input_sha256)` or `(tool_name, args_hash)` cycle detected."""

    default_code = "ONECH_LOOP_DETECTED"
    default_exit_code = ExitCode.POLICY_CONFLICT


class MaxHopsExceededError(PolicyViolationError):
    """Pipeline `hop_count` exceeded `ExecutionLimits.max_hops`."""

    default_code = "ONECH_MAX_HOPS_EXCEEDED"
    default_exit_code = ExitCode.POLICY_CONFLICT


class DeadlineExceededError(OnechError):
    """Pipeline or step exceeded its hard `deadline_epoch_s`."""

    default_code = "ONECH_DEADLINE_EXCEEDED"
    default_exit_code = ExitCode.RETRYABLE

    def __init__(self, cause: str, **kwargs: Any) -> None:
        kwargs.setdefault("http_status", 504)
        super().__init__(cause, **kwargs)
