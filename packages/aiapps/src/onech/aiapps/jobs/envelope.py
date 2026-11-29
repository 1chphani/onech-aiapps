"""Frozen Pydantic v2 `StepEnvelope[T]` contract matching `contracts/v1/step.schema.json`."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, Generic, Literal, TypeVar

import jsonschema
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from onech.aiapps.errors import ConfigError

__all__ = [
    "MAX_INLINE_PAYLOAD_BYTES",
    "STEP_SCHEMA_VERSION",
    "ArtifactRef",
    "ExecutionLimits",
    "StepContext",
    "StepEnvelope",
    "StepUsage",
]

STEP_SCHEMA_VERSION: Literal["onech.step/1"] = "onech.step/1"
MAX_INLINE_PAYLOAD_BYTES: int = 32 * 1024

T = TypeVar("T")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StepContext(_StrictModel):
    """Execution context propagated across every Step Functions hop."""

    run_id: str = Field(min_length=1)
    step_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    causation_id: str = Field(min_length=1)
    hop_count: int = Field(default=0, ge=0, le=20)
    budget_remaining_usd: float = Field(ge=0.0)
    deadline_epoch_s: int = Field(ge=0)
    parent_hashes: tuple[str, ...] = ()

    @field_validator("parent_hashes")
    @classmethod
    def _validate_parent_hashes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for entry in value:
            if not entry:
                raise ValueError("parent_hashes entries must be non-empty strings.")
        return value


class ArtifactRef(_StrictModel):
    """S3 claim-check reference used when payloads exceed the 32 KB inline limit."""

    bucket: str = Field(min_length=1)
    key: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_type: str = Field(min_length=1)
    size_bytes: int = Field(ge=0)


class StepUsage(_StrictModel):
    """Token, cost, and latency accounting for a single step."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    duration_ms: int | None = Field(default=None, ge=0)


class ExecutionLimits(_StrictModel):
    """Circuit-breaker bounds enforced by `@step`."""

    max_hops: int = Field(default=10, ge=1, le=20)
    max_steps: int = Field(default=10, ge=1)
    max_budget_usd: float = Field(default=1.0, gt=0.0)


@lru_cache(maxsize=1)
def _step_schema_validator() -> Draft202012Validator:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "contracts" / "v1" / "step.schema.json"
        if candidate.is_file():
            schema = json.loads(candidate.read_text(encoding="utf-8"))
            return Draft202012Validator(schema)
    fallback = Path.cwd() / "contracts" / "v1" / "step.schema.json"
    schema = json.loads(fallback.read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def _canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode(
        "utf-8"
    )


class StepEnvelope(BaseModel, Generic[T]):  # noqa: UP046
    """Bounded Step Functions DAG envelope (`onech.step/1`).

    Carries either an inline `payload` (< 32 KB serialized JSON) or an S3
    `artifact_ref` claim-check, never both and never neither.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    schema_version: Literal["onech.step/1"] = Field(
        default=STEP_SCHEMA_VERSION,
        alias="schema",
        serialization_alias="schema",
    )
    ctx: StepContext
    payload: T | None = None
    artifact_ref: ArtifactRef | None = None
    usage: StepUsage = Field(default_factory=StepUsage)

    @model_validator(mode="after")
    def _validate_payload_or_artifact_ref(self) -> StepEnvelope[T]:
        has_payload = self.payload is not None
        has_artifact = self.artifact_ref is not None
        if has_payload == has_artifact:
            raise ValueError("Exactly one of `payload` or `artifact_ref` must be set.")
        if has_payload:
            serialized = _canonical_json_bytes(self.model_dump(mode="json")["payload"])
            if len(serialized) >= MAX_INLINE_PAYLOAD_BYTES:
                raise ValueError(
                    f"Inline payload is {len(serialized)} bytes, exceeding the "
                    f"{MAX_INLINE_PAYLOAD_BYTES}-byte (< 32 KB) limit; "
                    "store large payloads in S3 and pass `artifact_ref`."
                )
        return self

    def input_sha256(self) -> str:
        """Return deterministic SHA-256 hex digest of the payload or artifact reference."""
        if self.artifact_ref is not None:
            return self.artifact_ref.sha256
        serialized = _canonical_json_bytes(self.model_dump(mode="json")["payload"])
        return hashlib.sha256(serialized).hexdigest()

    def to_contract_dict(self, *, validate: bool = True) -> dict[str, Any]:
        """Serialize to a `contracts/v1/step.schema.json`-conformant dict."""
        data: dict[str, Any] = {
            "schema": self.schema_version,
            "ctx": self.ctx.model_dump(mode="json"),
            "usage": self.usage.model_dump(mode="json", exclude_none=True),
        }
        if self.payload is not None:
            data["payload"] = self.model_dump(mode="json")["payload"]
        elif self.artifact_ref is not None:
            data["artifact_ref"] = self.artifact_ref.model_dump(mode="json")

        if validate:
            validator: Any = _step_schema_validator()
            try:
                validator.validate(data)
            except jsonschema.ValidationError as exc:
                raise ConfigError(
                    f"StepEnvelope failed step.schema.json validation: {exc.message}",
                    code="ONECH_STEP_SCHEMA_INVALID",
                    remediation="Ensure StepEnvelope fields conform to contracts/v1/step.schema.json.",
                    doc_path="contracts/v1/step.schema.json",
                ) from exc
        return data

    @classmethod
    def from_contract_dict(cls, data: Mapping[str, Any]) -> StepEnvelope[T]:
        """Validate a raw dict against `contracts/v1/step.schema.json` and parse into `StepEnvelope`."""
        raw = dict(data)
        validator: Any = _step_schema_validator()
        try:
            validator.validate(raw)
        except jsonschema.ValidationError as exc:
            raise ConfigError(
                f"StepEnvelope input failed step.schema.json validation: {exc.message}",
                code="ONECH_STEP_SCHEMA_INVALID",
                remediation="Ensure input conforms to contracts/v1/step.schema.json.",
                doc_path="contracts/v1/step.schema.json",
            ) from exc
        return cls.model_validate(raw)
