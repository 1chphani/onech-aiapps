"""Unit tests for `onech.aiapps.jobs` (`M8-JOBS`): StepEnvelope contract, @step circuit breakers, and moto Step Functions."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from unittest.mock import MagicMock

import boto3
import pytest
from moto import mock_aws
from pydantic import ValidationError

from onech.aiapps.errors import (
    DeadlineExceededError,
    ExitCode,
    LoopDetectedError,
    MaxHopsExceededError,
    QuotaExceededError,
)
from onech.aiapps.jobs import (
    MAX_INLINE_PAYLOAD_BYTES,
    ArtifactRef,
    ExecutionLimits,
    JobsClient,
    StepContext,
    StepEnvelope,
    StepUsage,
    compute_loop_hash,
    step,
)


def _sample_ctx(**overrides: Any) -> StepContext:
    base: dict[str, Any] = {
        "run_id": "run_01JTEST0001",
        "step_id": "ingest",
        "tenant_id": "t_acme_sg",
        "trace_id": "tr_01JTEST0001",
        "causation_id": "evt_01JTEST0001",
        "hop_count": 0,
        "budget_remaining_usd": 1.0,
        "deadline_epoch_s": 2_000_000_000,
        "parent_hashes": (),
    }
    base.update(overrides)
    return StepContext(**base)


def test_step_envelope_inline_contract_roundtrip() -> None:
    env: StepEnvelope[dict[str, Any]] = StepEnvelope(
        ctx=_sample_ctx(),
        payload={"document_id": "doc_123", "pages": [1, 2]},
        usage=StepUsage(input_tokens=120, output_tokens=45, cost_usd=0.002, duration_ms=150),
    )
    contract = env.to_contract_dict(validate=True)
    assert contract["schema"] == "onech.step/1"
    assert "payload" in contract
    assert "artifact_ref" not in contract

    parsed: StepEnvelope[dict[str, Any]] = StepEnvelope.from_contract_dict(contract)
    assert parsed == env


def test_step_envelope_artifact_ref_contract_roundtrip() -> None:
    digest = hashlib.sha256(b"large-pdf-bytes").hexdigest()
    ref = ArtifactRef(
        bucket="onech-artifacts-ap-southeast-1",
        key="tenants/t_acme_sg/docs/doc_123.pdf",
        sha256=digest,
        content_type="application/pdf",
        size_bytes=524_288,
    )
    env: StepEnvelope[Any] = StepEnvelope(ctx=_sample_ctx(), artifact_ref=ref)
    contract = env.to_contract_dict(validate=True)
    assert "artifact_ref" in contract
    assert "payload" not in contract
    assert env.input_sha256() == digest

    parsed: StepEnvelope[Any] = StepEnvelope.from_contract_dict(contract)
    assert parsed == env


def test_step_envelope_enforces_exclusive_payload_or_artifact_ref() -> None:
    digest = hashlib.sha256(b"x").hexdigest()
    ref = ArtifactRef(
        bucket="b",
        key="k",
        sha256=digest,
        content_type="application/octet-stream",
        size_bytes=1,
    )
    with pytest.raises(ValidationError, match="Exactly one"):
        StepEnvelope(ctx=_sample_ctx())

    with pytest.raises(ValidationError, match="Exactly one"):
        StepEnvelope(ctx=_sample_ctx(), payload={"ok": True}, artifact_ref=ref)


def test_step_envelope_rejects_inline_payload_over_32kb() -> None:
    oversized = {"blob": "a" * MAX_INLINE_PAYLOAD_BYTES}
    with pytest.raises(ValidationError, match="32 KB"):
        StepEnvelope(ctx=_sample_ctx(), payload=oversized)


def test_step_decorator_advances_hop_count_and_parent_hashes() -> None:
    @step("extract", limits=ExecutionLimits(max_hops=5), clock=lambda: 1_900_000_000.0)
    def extract(env: StepEnvelope[dict[str, Any]]) -> StepEnvelope[dict[str, Any]]:
        return StepEnvelope(
            ctx=env.ctx,
            payload={"extracted": True, "source": env.payload},
            usage=StepUsage(input_tokens=50, output_tokens=10, cost_usd=0.001),
        )

    initial: StepEnvelope[dict[str, Any]] = StepEnvelope(
        ctx=_sample_ctx(hop_count=1),
        payload={"doc": "inv_01"},
    )
    expected_hash = compute_loop_hash("extract", initial.input_sha256())
    out = extract(initial)

    assert out.ctx.step_id == "extract"
    assert out.ctx.hop_count == 2
    assert out.ctx.parent_hashes == (expected_hash,)
    assert out.to_contract_dict(validate=True)["ctx"]["hop_count"] == 2


def test_step_circuit_breaker_max_hops() -> None:
    @step("classify", limits=ExecutionLimits(max_hops=3), clock=lambda: 1_900_000_000.0)
    def classify(env: StepEnvelope[dict[str, Any]]) -> StepEnvelope[dict[str, Any]]:
        return env

    env: StepEnvelope[dict[str, Any]] = StepEnvelope(
        ctx=_sample_ctx(hop_count=3),
        payload={"x": 1},
    )
    with pytest.raises(MaxHopsExceededError) as exc_info:
        classify(env)
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT


def test_step_circuit_breaker_loop_detected() -> None:
    @step("reconcile", limits=ExecutionLimits(max_hops=10), clock=lambda: 1_900_000_000.0)
    def reconcile(env: StepEnvelope[dict[str, Any]]) -> StepEnvelope[dict[str, Any]]:
        return env

    first: StepEnvelope[dict[str, Any]] = StepEnvelope(
        ctx=_sample_ctx(),
        payload={"invoice": "INV-1"},
    )
    after_first = reconcile(first)
    # Re-entering the same step with identical payload must trigger LoopDetectedError
    with pytest.raises(LoopDetectedError) as exc_info:
        reconcile(after_first)
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT


def test_step_circuit_breaker_quota_exceeded() -> None:
    @step("llm_extract", clock=lambda: 1_900_000_000.0)
    def llm_extract(env: StepEnvelope[dict[str, Any]]) -> StepEnvelope[dict[str, Any]]:
        return env

    env: StepEnvelope[dict[str, Any]] = StepEnvelope(
        ctx=_sample_ctx(budget_remaining_usd=0.0),
        payload={"doc": "d1"},
    )
    with pytest.raises(QuotaExceededError) as exc_info:
        llm_extract(env)
    assert exc_info.value.http_status == 429


def test_step_circuit_breaker_deadline_exceeded() -> None:
    @step("slow_step", clock=lambda: 2_000_000_100.0)
    def slow_step(env: StepEnvelope[dict[str, Any]]) -> StepEnvelope[dict[str, Any]]:
        return env

    env: StepEnvelope[dict[str, Any]] = StepEnvelope(
        ctx=_sample_ctx(deadline_epoch_s=2_000_000_000),
        payload={"doc": "d1"},
    )
    with pytest.raises(DeadlineExceededError) as exc_info:
        slow_step(env)
    assert exc_info.value.http_status == 504


@mock_aws
def test_jobs_client_start_and_status_with_moto() -> None:
    region = "ap-southeast-1"
    iam = boto3.client("iam", region_name=region)
    trust_policy = json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": "states.amazonaws.com"},
                    "Action": "sts:AssumeRole",
                }
            ],
        }
    )
    role_arn = iam.create_role(
        RoleName="onech-sfn-test-role",
        AssumeRolePolicyDocument=trust_policy,
    )["Role"]["Arn"]

    sfn = boto3.client("stepfunctions", region_name=region)
    definition = json.dumps(
        {
            "StartAt": "PassStep",
            "States": {"PassStep": {"Type": "Pass", "End": True}},
        }
    )
    sm_arn = sfn.create_state_machine(
        name="onech-invoice-pipeline",
        definition=definition,
        roleArn=role_arn,
    )["stateMachineArn"]

    jobs = JobsClient(sfn_client=sfn)
    env: StepEnvelope[dict[str, Any]] = StepEnvelope(
        ctx=_sample_ctx(run_id="run_moto_001"),
        payload={"document_id": "doc_moto_001"},
    )

    started = jobs.start(sm_arn, "invoice", env)
    assert started.execution_arn
    assert started.run_id == "run_moto_001"
    assert started.kind == "invoice"

    described = jobs.status(started.execution_arn)
    assert described.execution_arn == started.execution_arn
    assert described.run_id == "run_moto_001"
    assert described.status in ("RUNNING", "SUCCEEDED")


def test_jobs_client_wait_for_human_and_complete() -> None:
    mock_sfn = MagicMock()
    mock_sfn.send_task_success.return_value = {}
    jobs = JobsClient(sfn_client=mock_sfn)

    handoff = jobs.wait_for_human("tok_abc123", "rev_001")
    assert handoff == {
        "status": "WAITING_FOR_HUMAN",
        "task_token": "tok_abc123",
        "review_id": "rev_001",
    }

    res = jobs.complete("tok_abc123", {"approved": True, "review_id": "rev_001"})
    assert res["status"] == "COMPLETED"
    mock_sfn.send_task_success.assert_called_once()
