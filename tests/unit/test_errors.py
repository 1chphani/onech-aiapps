"""L1 Unit Tests for onech.aiapps.errors (15-code ExitCode enum, http_status, and error.schema.json)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from onech.aiapps.errors import (
    EXIT_CODE_HTTP_STATUS,
    AuthError,
    ConfigError,
    DeadlineExceededError,
    ExitCode,
    ExternalServiceError,
    LoopDetectedError,
    MaxHopsExceededError,
    OnechError,
    PolicyViolationError,
    QuotaExceededError,
    ResidencyError,
)


def test_all_15_exit_codes_present_and_mapped() -> None:
    expected_codes = {0, 1, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 64, 130}
    actual_codes = {int(c) for c in ExitCode}
    assert actual_codes == expected_codes
    assert set(EXIT_CODE_HTTP_STATUS.keys()) == set(ExitCode)


@pytest.mark.parametrize(
    ("exit_code", "expected_http"),
    [
        (ExitCode.OK, None),
        (ExitCode.INTERNAL_ERROR, 500),
        (ExitCode.NOT_FOUND, 404),
        (ExitCode.AUTH, 401),
        (ExitCode.RETRYABLE, 503),
        (ExitCode.UNHEALTHY, 503),
        (ExitCode.GATE_FAILED, 422),
        (ExitCode.POLICY_CONFLICT, 409),
        (ExitCode.GAPS_FOUND, 422),
        (ExitCode.REFUSED_CONTEXT, 403),
        (ExitCode.APPROVAL_MISSING, 403),
        (ExitCode.VERSION_SKEW, 409),
        (ExitCode.DESTRUCTIVE_BLOCKED, 409),
        (ExitCode.USAGE, 400),
        (ExitCode.INTERRUPTED, 499),
    ],
)
def test_onech_error_validates_against_error_schema(
    repo_root: Path, exit_code: ExitCode, expected_http: int | None
) -> None:
    schema = json.loads((repo_root / "contracts/v1/error.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)

    err = OnechError(
        cause="Simulated failure for contract test.",
        code="ONECH_TEST_ERROR",
        exit_code=exit_code,
        valid_values=["a", "b"],
        remediation="Fix the simulated condition.",
        doc_path="docs/spec.md",
    )
    payload = err.to_dict()
    assert payload["http_status"] == expected_http
    validator.validate(payload)


def test_core_error_subclasses_defaults_and_overrides() -> None:
    assert ConfigError("bad yaml").exit_code == ExitCode.USAGE
    assert PolicyViolationError("conflict").exit_code == ExitCode.POLICY_CONFLICT
    assert ResidencyError("global model blocked").exit_code == ExitCode.POLICY_CONFLICT
    assert QuotaExceededError("budget hit").http_status == 429
    assert AuthError("missing token").http_status == 401
    assert AuthError("missing role", http_status=403).http_status == 403
    assert ExternalServiceError("bedrock throttled").retryable is True
    assert LoopDetectedError("cycle").exit_code == ExitCode.POLICY_CONFLICT
    assert MaxHopsExceededError("hops > 10").exit_code == ExitCode.POLICY_CONFLICT
    assert DeadlineExceededError("timeout").http_status == 504
