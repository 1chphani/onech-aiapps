"""Bounded `@step` circuit-breaker decorator and Step Functions `JobsClient` (`M8-JOBS`)."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable, Mapping
from functools import wraps
from typing import Any, Protocol, TypeVar, cast

import boto3  # pyright: ignore[reportMissingTypeStubs]
from botocore.exceptions import BotoCoreError, ClientError  # pyright: ignore[reportMissingTypeStubs]
from pydantic import BaseModel, ConfigDict

from onech.aiapps.errors import (
    ConfigError,
    DeadlineExceededError,
    ExternalServiceError,
    LoopDetectedError,
    MaxHopsExceededError,
    QuotaExceededError,
)
from onech.aiapps.jobs.envelope import ExecutionLimits, StepEnvelope

__all__ = [
    "JobExecution",
    "JobsClient",
    "StepFunctionsClientProtocol",
    "compute_loop_hash",
    "step",
]

InT = TypeVar("InT")
OutT = TypeVar("OutT")

_SAFE_EXEC_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def compute_loop_hash(step_id: str, input_sha256: str) -> str:
    """Compute deterministic loop-detection hash for `(step_id, input_sha256)`."""
    return hashlib.sha256(f"{step_id}:{input_sha256}".encode()).hexdigest()


def step(
    step_id: str,
    *,
    limits: ExecutionLimits | None = None,
    clock: Callable[[], float] | None = None,
) -> Callable[
    [Callable[[StepEnvelope[InT]], StepEnvelope[OutT]]],
    Callable[[StepEnvelope[InT]], StepEnvelope[OutT]],
]:
    """Decorate a `StepEnvelope` handler with hop, loop, budget, and deadline circuit breakers."""
    if not step_id.strip():
        raise ConfigError(
            "step_id must be a non-empty string.",
            code="ONECH_STEP_ID_INVALID",
            remediation="Pass a non-empty step_id to @step(step_id).",
        )

    active_limits = limits if limits is not None else ExecutionLimits()
    now_fn = clock if clock is not None else time.time

    def decorator(
        fn: Callable[[StepEnvelope[InT]], StepEnvelope[OutT]],
    ) -> Callable[[StepEnvelope[InT]], StepEnvelope[OutT]]:
        @wraps(fn)
        def wrapper(envelope: StepEnvelope[InT]) -> StepEnvelope[OutT]:
            ctx = envelope.ctx

            if ctx.hop_count >= active_limits.max_hops:
                raise MaxHopsExceededError(
                    f"Step {step_id!r} blocked: hop_count={ctx.hop_count} reached "
                    f"max_hops={active_limits.max_hops}.",
                    remediation="Review workflow topology or increase ExecutionLimits.max_hops.",
                    doc_path="docs/spec.md",
                )

            if len(ctx.parent_hashes) >= active_limits.max_steps:
                raise MaxHopsExceededError(
                    f"Step {step_id!r} blocked: executed steps={len(ctx.parent_hashes)} reached "
                    f"max_steps={active_limits.max_steps}.",
                    remediation="Review workflow DAG depth or increase ExecutionLimits.max_steps.",
                    doc_path="docs/spec.md",
                )

            loop_hash = compute_loop_hash(step_id, envelope.input_sha256())
            if loop_hash in ctx.parent_hashes:
                raise LoopDetectedError(
                    f"Loop detected at step {step_id!r}: repeated (step_id, input_sha256) hash "
                    f"{loop_hash[:16]}... already present in parent_hashes.",
                    remediation="Route to DLQ/HITL and inspect why identical input re-entered this step.",
                    doc_path="docs/spec.md",
                )

            if ctx.budget_remaining_usd <= 0.0:
                raise QuotaExceededError(
                    f"Step {step_id!r} blocked: budget_remaining_usd={ctx.budget_remaining_usd} <= 0.",
                    remediation="Increase run budget or inspect step cost usage.",
                    doc_path="docs/spec.md",
                )

            now_epoch = now_fn()
            if now_epoch > ctx.deadline_epoch_s:
                raise DeadlineExceededError(
                    f"Step {step_id!r} blocked: current epoch {int(now_epoch)} exceeded "
                    f"deadline_epoch_s={ctx.deadline_epoch_s}.",
                    remediation="Inspect upstream latency or extend deadline_epoch_s.",
                    doc_path="docs/spec.md",
                )

            next_ctx = ctx.model_copy(
                update={
                    "step_id": step_id,
                    "hop_count": ctx.hop_count + 1,
                    "parent_hashes": (*ctx.parent_hashes, loop_hash),
                }
            )
            next_envelope = envelope.model_copy(update={"ctx": next_ctx})
            result = fn(next_envelope)

            if (
                result.ctx.hop_count < next_ctx.hop_count
                or loop_hash not in result.ctx.parent_hashes
            ):
                merged_hashes = (
                    result.ctx.parent_hashes
                    if loop_hash in result.ctx.parent_hashes
                    else (*result.ctx.parent_hashes, loop_hash)
                )
                result = result.model_copy(
                    update={
                        "ctx": result.ctx.model_copy(
                            update={
                                "step_id": step_id,
                                "hop_count": max(result.ctx.hop_count, next_ctx.hop_count),
                                "parent_hashes": merged_hashes,
                                "tenant_id": ctx.tenant_id,
                                "trace_id": ctx.trace_id,
                                "run_id": ctx.run_id,
                            }
                        )
                    }
                )
            return result

        return wrapper

    return decorator


class StepFunctionsClientProtocol(Protocol):
    """Minimal boto3 Step Functions client surface required by `JobsClient`."""

    def start_execution(
        self,
        *,
        stateMachineArn: str,
        name: str,
        input: str,
    ) -> dict[str, Any]: ...

    def describe_execution(self, *, executionArn: str) -> dict[str, Any]: ...

    def send_task_success(self, *, taskToken: str, output: str) -> dict[str, Any]: ...

    def send_task_failure(
        self,
        *,
        taskToken: str,
        error: str,
        cause: str,
    ) -> dict[str, Any]: ...


class JobExecution(BaseModel):
    """Normalized Step Functions execution status."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_arn: str
    run_id: str
    kind: str
    status: str
    output: dict[str, Any] | None = None
    error: str | None = None
    cause: str | None = None


def _sanitize_execution_name(kind: str, run_id: str) -> str:
    raw = f"{kind}-{run_id}"
    sanitized = _SAFE_EXEC_NAME_RE.sub("-", raw).strip("-")
    if not sanitized:
        sanitized = "onech-job"
    return sanitized[:80]


class JobsClient:
    """Thin AWS Step Functions workflow client supporting injectable boto3 clients."""

    def __init__(
        self,
        *,
        sfn_client: StepFunctionsClientProtocol | Any | None = None,
        region_name: str | None = None,
    ) -> None:
        self._sfn_client: Any = sfn_client
        self._region_name = region_name

    def _client(self) -> Any:
        if self._sfn_client is None:
            boto3_mod: Any = boto3
            self._sfn_client = boto3_mod.client("stepfunctions", region_name=self._region_name)
        return self._sfn_client

    def start(
        self,
        state_machine_arn: str,
        kind: str,
        envelope: StepEnvelope[Any],
        *,
        execution_name: str | None = None,
    ) -> JobExecution:
        """Validate `envelope` against `step.schema.json` and start a Step Functions execution."""
        if not state_machine_arn.strip():
            raise ConfigError(
                "state_machine_arn must be a non-empty ARN.",
                code="ONECH_JOBS_ARN_INVALID",
            )
        if not kind.strip():
            raise ConfigError(
                "kind must be a non-empty job kind identifier.",
                code="ONECH_JOBS_KIND_INVALID",
            )

        contract_dict = envelope.to_contract_dict(validate=True)
        name = execution_name or _sanitize_execution_name(kind, envelope.ctx.run_id)
        try:
            response = self._client().start_execution(
                stateMachineArn=state_machine_arn,
                name=name,
                input=json.dumps(contract_dict, sort_keys=True),
            )
        except (ClientError, BotoCoreError) as exc:
            raise ExternalServiceError(
                f"Step Functions start_execution failed: {exc}",
                code="ONECH_JOBS_START_FAILED",
                remediation="Verify state_machine_arn, IAM permissions, and execution name uniqueness.",
            ) from exc

        return JobExecution(
            execution_arn=str(response["executionArn"]),
            run_id=envelope.ctx.run_id,
            kind=kind,
            status="RUNNING",
        )

    def wait_for_human(self, task_token: str, review_id: str) -> dict[str, str]:
        """Build a structured callback handoff record pausing a Step Functions task for HITL."""
        if not task_token.strip():
            raise ConfigError(
                "task_token must be non-empty when waiting for human review.",
                code="ONECH_JOBS_TASK_TOKEN_INVALID",
            )
        if not review_id.strip():
            raise ConfigError(
                "review_id must be non-empty when waiting for human review.",
                code="ONECH_JOBS_REVIEW_ID_INVALID",
            )
        return {
            "status": "WAITING_FOR_HUMAN",
            "task_token": task_token,
            "review_id": review_id,
        }

    def complete(
        self,
        task_token: str,
        output: Mapping[str, Any] | StepEnvelope[Any],
    ) -> dict[str, Any]:
        """Resume a paused Step Functions callback task via `send_task_success`."""
        if not task_token.strip():
            raise ConfigError(
                "task_token must be non-empty.",
                code="ONECH_JOBS_TASK_TOKEN_INVALID",
            )
        serialized_output = (
            output.to_contract_dict(validate=True)
            if isinstance(output, StepEnvelope)
            else dict(output)
        )
        try:
            self._client().send_task_success(
                taskToken=task_token,
                output=json.dumps(serialized_output, sort_keys=True),
            )
        except (ClientError, BotoCoreError) as exc:
            raise ExternalServiceError(
                f"Step Functions send_task_success failed: {exc}",
                code="ONECH_JOBS_COMPLETE_FAILED",
            ) from exc
        return {"status": "COMPLETED", "output": serialized_output}

    def status(self, execution_arn: str) -> JobExecution:
        """Query the current execution status from Step Functions."""
        if not execution_arn.strip():
            raise ConfigError(
                "execution_arn must be non-empty.",
                code="ONECH_JOBS_ARN_INVALID",
            )
        try:
            response = self._client().describe_execution(executionArn=execution_arn)
        except (ClientError, BotoCoreError) as exc:
            raise ExternalServiceError(
                f"Step Functions describe_execution failed: {exc}",
                code="ONECH_JOBS_STATUS_FAILED",
            ) from exc

        run_id = ""
        raw_input = response.get("input")
        if isinstance(raw_input, str) and raw_input.strip():
            try:
                parsed_input: Any = json.loads(raw_input)
                if isinstance(parsed_input, dict):
                    input_dict = cast(dict[str, Any], parsed_input)
                    ctx_obj: Any = input_dict.get("ctx")
                    if isinstance(ctx_obj, dict):
                        ctx_dict = cast(dict[str, Any], ctx_obj)
                        maybe_run_id = ctx_dict.get("run_id")
                        if isinstance(maybe_run_id, str):
                            run_id = maybe_run_id
            except json.JSONDecodeError:
                pass

        parsed_output: dict[str, Any] | None = None
        raw_output = response.get("output")
        if isinstance(raw_output, str) and raw_output.strip():
            try:
                loaded: Any = json.loads(raw_output)
                parsed_output = (
                    cast(dict[str, Any], loaded) if isinstance(loaded, dict) else {"value": loaded}
                )
            except json.JSONDecodeError:
                parsed_output = {"raw": raw_output}

        exec_name = str(response.get("name", ""))
        kind = exec_name.split("-", 1)[0] if "-" in exec_name else exec_name

        return JobExecution(
            execution_arn=str(response["executionArn"]),
            run_id=run_id or exec_name,
            kind=kind,
            status=str(response["status"]),
            output=parsed_output,
            error=response.get("error"),
            cause=response.get("cause"),
        )
