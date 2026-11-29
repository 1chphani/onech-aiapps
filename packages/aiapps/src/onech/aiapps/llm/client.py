"""AWS Bedrock-only LLM runtime with residency enforcement, quotas, Guardrails, and M5a log scrubbing (`M6-LLM`)."""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, cast

from pydantic import BaseModel, ValidationError

from onech.aiapps.compose.pricing import PricingResolution, resolve_pricing
from onech.aiapps.config.models import LlmConfig, PolicyConfig
from onech.aiapps.config.region import RegionSnapshot, load_region_snapshot, validate_model_policy
from onech.aiapps.errors import (
    AuthError,
    ConfigError,
    ExternalServiceError,
    QuotaExceededError,
)
from onech.aiapps.pii.deterministic import scrub_text

__all__ = [
    "ClassifyResult",
    "ExtractResult",
    "GuardrailRef",
    "LlmClient",
    "LlmResponse",
    "PromptTemplate",
    "TenantUsageSummary",
    "TokenUsage",
    "UsageRecord",
    "classify",
    "converse",
    "extract",
    "get_prompt",
    "model_for",
    "usage",
]

logger = logging.getLogger("onech.aiapps.llm")

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class GuardrailRef:
    """AWS Bedrock Guardrail runtime reference."""

    guardrail_identifier: str
    guardrail_version: str
    trace: str = "enabled"

    def to_bedrock_config(self) -> dict[str, str]:
        return {
            "guardrailIdentifier": self.guardrail_identifier,
            "guardrailVersion": self.guardrail_version,
            "trace": self.trace,
        }


@dataclass(frozen=True)
class TokenUsage:
    """Token counts returned by Bedrock Converse."""

    input_tokens: int
    output_tokens: int
    total_tokens: int


@dataclass(frozen=True)
class LlmResponse:
    """Structured response from `onech.aiapps.llm.converse`."""

    text: str
    usage: TokenUsage
    cost_usd: float
    model_id: str
    guardrail_action: str | None = None
    trace_id: str = ""


@dataclass(frozen=True)
class ExtractResult[TModel: BaseModel]:
    """Typed structured extraction result paired with its underlying `LlmResponse`."""

    data: TModel
    response: LlmResponse


@dataclass(frozen=True)
class ClassifyResult:
    """Classification label result paired with its underlying `LlmResponse`."""

    label: str
    confidence: float | None
    response: LlmResponse


def _empty_any_dict() -> dict[str, Any]:
    return {}


@dataclass(frozen=True)
class PromptTemplate:
    """Versioned prompt retrieved from Bedrock Prompt Management or local registry."""

    key: str
    version: str
    text: str
    system: str | None = None
    model_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=_empty_any_dict)


@dataclass(frozen=True)
class UsageRecord:
    """Single tenant-tagged LLM invocation usage & cost record."""

    tenant_id: str
    task: str
    model_id: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    trace_id: str
    run_id: str | None = None
    session_id: str | None = None


@dataclass(frozen=True)
class TenantUsageSummary:
    """Aggregated token usage and USD spend for a single tenant."""

    tenant_id: str
    call_count: int
    total_input_tokens: int
    total_output_tokens: int
    total_cost_usd: float
    records: tuple[UsageRecord, ...]


def _as_str_mapping(value: Any) -> dict[str, Any] | None:
    if isinstance(value, Mapping):
        raw = cast(Mapping[Any, Any], value)
        return {str(k): v for k, v in raw.items()}
    return None


def _as_any_list(value: Any) -> list[Any] | None:
    if isinstance(value, list):
        return cast(list[Any], value)
    return None


def _validate_tenant_id(tenant_id: str | None) -> str:
    if tenant_id is None or not tenant_id.strip():
        raise AuthError(
            "tenant_id must be a non-empty string for all LLM invocations.",
            code="ONECH_TENANT_REQUIRED",
            http_status=403,
            remediation="Pass a validated non-empty tenant_id from the authenticated Principal.",
            doc_path="decisions/0001-pooled-control-plane-default.md",
        )
    return tenant_id.strip()


def _default_bedrock_runtime_client(region: str) -> Any:
    import boto3  # type: ignore[import-untyped]

    boto_any: Any = boto3
    return boto_any.client("bedrock-runtime", region_name=region)


def _default_bedrock_agent_client(region: str) -> Any:
    import boto3  # type: ignore[import-untyped]

    boto_any: Any = boto3
    return boto_any.client("bedrock-agent", region_name=region)


def _normalize_messages(
    messages: str | Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    if isinstance(messages, str):
        return [{"role": "user", "content": [{"text": messages}]}]

    normalized: list[dict[str, Any]] = []
    for msg in messages:
        role = str(msg.get("role", "user"))
        content = msg.get("content", "")
        if isinstance(content, str):
            blocks: list[dict[str, Any]] = [{"text": content}]
        elif isinstance(content, list):
            blocks = []
            for b in cast(list[Any], content):
                mapped = _as_str_mapping(b)
                blocks.append(mapped if mapped is not None else {"text": str(b)})
        else:
            blocks = [{"text": str(content)}]
        normalized.append({"role": role, "content": blocks})
    return normalized


def _extract_prompt_preview(messages: Sequence[Mapping[str, Any]]) -> str:
    parts: list[str] = []
    for msg in messages:
        content_list = _as_any_list(msg.get("content"))
        if content_list is None:
            continue
        for block in content_list:
            mapped = _as_str_mapping(block)
            if mapped is not None and "text" in mapped:
                parts.append(str(mapped["text"]))
    return "\n".join(parts)


def _extract_response_text(raw: Mapping[str, Any]) -> str:
    output = _as_str_mapping(raw.get("output"))
    if output is None:
        return ""
    message = _as_str_mapping(output.get("message"))
    if message is None:
        return ""
    content = _as_any_list(message.get("content"))
    if content is None:
        return ""
    texts: list[str] = []
    for block in content:
        mapped = _as_str_mapping(block)
        if mapped is not None and "text" in mapped:
            texts.append(str(mapped["text"]))
    return "".join(texts)


def _extract_guardrail_action(raw: Mapping[str, Any]) -> str | None:
    trace = _as_str_mapping(raw.get("trace"))
    if trace is not None:
        gr_trace = _as_str_mapping(trace.get("guardrail"))
        if gr_trace is not None and gr_trace.get("action") is not None:
            return str(gr_trace["action"])
    stop_reason = raw.get("stopReason")
    if isinstance(stop_reason, str) and stop_reason.lower() == "guardrail_intervened":
        return "GUARDRAIL_INTERVENED"
    return None


def _strip_json_fences(raw_text: str) -> str:
    stripped = raw_text.strip()
    match = _JSON_FENCE_RE.search(stripped)
    if match is not None:
        return match.group(1).strip()
    return stripped


class LlmClient:
    """AWS Bedrock-only LLM runtime enforcing residency, quotas, Guardrails, and M5a log scrubbing."""

    def __init__(
        self,
        llm_config: LlmConfig,
        *,
        policy: PolicyConfig | None = None,
        region: str = "ap-southeast-1",
        guardrail: GuardrailRef | None = None,
        bedrock_runtime_client: Any | None = None,
        bedrock_agent_client: Any | None = None,
        local_prompts: Mapping[tuple[str, str], PromptTemplate] | None = None,
        region_snapshot: RegionSnapshot | None = None,
        pricing: PricingResolution | None = None,
        today: date | None = None,
    ) -> None:
        self.llm_config = llm_config
        self.policy = policy if policy is not None else PolicyConfig()
        self.region = region
        self.default_guardrail = guardrail
        self._runtime_client: Any | None = bedrock_runtime_client
        self._agent_client: Any | None = bedrock_agent_client
        self._local_prompts: dict[tuple[str, str], PromptTemplate] = (
            dict(local_prompts) if local_prompts is not None else {}
        )
        self._region_snapshot = (
            region_snapshot if region_snapshot is not None else load_region_snapshot(region)
        )
        self._pricing = pricing if pricing is not None else resolve_pricing(region, today=today)
        self._today = today
        self._usage_records: list[UsageRecord] = []

    @property
    def runtime_client(self) -> Any:
        if self._runtime_client is None:
            self._runtime_client = _default_bedrock_runtime_client(self.region)
        return self._runtime_client

    @property
    def agent_client(self) -> Any:
        if self._agent_client is None:
            self._agent_client = _default_bedrock_agent_client(self.region)
        return self._agent_client

    def model_for(self, task: str) -> str:
        """Resolve the configured Bedrock model ID for `task`."""
        spec = self.llm_config.models.get(task)
        if spec is None:
            raise ConfigError(
                f"No LLM model configured for task {task!r}.",
                code="ONECH_LLM_TASK_UNKNOWN",
                valid_values=sorted(self.llm_config.models.keys()),
                remediation=f"Add task {task!r} under aiapps.llm.models in onech.yaml.",
                doc_path="docs/spec.md",
            )
        return spec.id

    def _quota_enforced(self) -> bool:
        if self.llm_config.quota is None:
            return True
        return self.llm_config.quota.enforce == "server"

    def _compute_cost_usd(self, model_id: str, input_tokens: int, output_tokens: int) -> float:
        rates = self._pricing.models_per_1m_tokens_usd.get(model_id)
        if rates is None:
            return 0.0
        in_cost = (input_tokens / 1_000_000.0) * float(rates.get("input", 0.0))
        out_cost = (output_tokens / 1_000_000.0) * float(rates.get("output", 0.0))
        return round(in_cost + out_cost, 8)

    def _check_budgets(
        self,
        *,
        tenant_id: str,
        task: str,
        additional_cost_usd: float,
        run_id: str | None,
        session_id: str | None,
    ) -> None:
        if not self._quota_enforced():
            return

        spec = self.llm_config.models.get(task)
        if (
            spec is not None
            and spec.budget_usd_per_unit is not None
            and additional_cost_usd > spec.budget_usd_per_unit
        ):
            raise QuotaExceededError(
                f"Task {task!r} call cost ${additional_cost_usd:.6f} exceeds budget_usd_per_unit=${spec.budget_usd_per_unit:.6f}.",
                code="ONECH_TASK_BUDGET_EXCEEDED",
                remediation="Reduce prompt/output tokens or adjust aiapps.llm.models.<task>.budget_usd_per_unit.",
                doc_path="docs/deployment-architecture.md",
            )

        budgets = self.llm_config.budgets
        if budgets is None:
            return

        tenant_records = [r for r in self._usage_records if r.tenant_id == tenant_id]

        if budgets.per_tenant_usd_month is not None:
            spent = sum(r.cost_usd for r in tenant_records)
            if spent + additional_cost_usd > budgets.per_tenant_usd_month or (
                additional_cost_usd == 0.0 and spent >= budgets.per_tenant_usd_month
            ):
                raise QuotaExceededError(
                    f"Tenant {tenant_id!r} spend ${spent + additional_cost_usd:.6f} exceeds per_tenant_usd_month=${budgets.per_tenant_usd_month:.6f}.",
                    code="ONECH_TENANT_QUOTA_EXCEEDED",
                    remediation="Increase tenant monthly budget or wait for the next billing cycle.",
                    doc_path="docs/deployment-architecture.md",
                )

        if run_id is not None and budgets.max_usd_per_run is not None:
            run_spent = sum(r.cost_usd for r in tenant_records if r.run_id == run_id)
            if run_spent + additional_cost_usd > budgets.max_usd_per_run or (
                additional_cost_usd == 0.0 and run_spent >= budgets.max_usd_per_run
            ):
                raise QuotaExceededError(
                    f"Run {run_id!r} spend ${run_spent + additional_cost_usd:.6f} exceeds max_usd_per_run=${budgets.max_usd_per_run:.6f}.",
                    code="ONECH_RUN_QUOTA_EXCEEDED",
                    remediation="Terminate the run or raise aiapps.llm.budgets.max_usd_per_run.",
                    doc_path="docs/deployment-architecture.md",
                )

        if session_id is not None and budgets.max_usd_per_session is not None:
            sess_spent = sum(r.cost_usd for r in tenant_records if r.session_id == session_id)
            if sess_spent + additional_cost_usd > budgets.max_usd_per_session or (
                additional_cost_usd == 0.0 and sess_spent >= budgets.max_usd_per_session
            ):
                raise QuotaExceededError(
                    f"Session {session_id!r} spend ${sess_spent + additional_cost_usd:.6f} exceeds max_usd_per_session=${budgets.max_usd_per_session:.6f}.",
                    code="ONECH_SESSION_QUOTA_EXCEEDED",
                    remediation="Start a new session or raise aiapps.llm.budgets.max_usd_per_session.",
                    doc_path="docs/deployment-architecture.md",
                )

    def converse(
        self,
        messages: str | Sequence[Mapping[str, Any]],
        *,
        tenant_id: str | None,
        task: str = "chat",
        model_id: str | None = None,
        system: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        guardrail: GuardrailRef | None = None,
        run_id: str | None = None,
        session_id: str | None = None,
        inference_config: Mapping[str, Any] | None = None,
    ) -> LlmResponse:
        """Invoke AWS Bedrock `Converse` with runtime residency, quota, Guardrail, and M5a log scrubbing."""
        tid = _validate_tenant_id(tenant_id)
        resolved_model = model_id if model_id is not None else self.model_for(task)

        # Mandatory runtime Bedrock-only + residency + sector + EOL validation
        validate_model_policy(
            task,
            resolved_model,
            region=self.region,
            data_residency=self.policy.data_residency,
            sector=self.policy.sector,
            geo_allowed=self.policy.geo_allowed,
            judge_models_allowed=self.policy.judge_models_allowed,
            models_signed_opt_in=self.policy.models_signed_opt_in,
            models_with_transfer_assessment=self.policy.models_with_transfer_assessment,
            snapshot=self._region_snapshot,
            today=self._today,
        )

        # Pre-flight quota check (rejects already-exhausted tenant/run/session before calling Bedrock)
        self._check_budgets(
            tenant_id=tid,
            task=task,
            additional_cost_usd=0.0,
            run_id=run_id,
            session_id=session_id,
        )

        normalized_messages = _normalize_messages(messages)
        trace_id = str(uuid.uuid4())

        # Log scrubbed prompt (M5a-PII-DET -> M6-LLM one-way dependency)
        scrubbed_prompt = scrub_text(_extract_prompt_preview(normalized_messages))
        logger.info(
            "bedrock.converse.request trace_id=%s tenant_id=%s task=%s model_id=%s prompt=%s",
            trace_id,
            tid,
            task,
            resolved_model,
            scrubbed_prompt,
        )

        request_kwargs: dict[str, Any] = {
            "modelId": resolved_model,
            "messages": normalized_messages,
        }
        if system is not None:
            request_kwargs["system"] = [{"text": system}]

        inf_cfg: dict[str, Any] = dict(inference_config) if inference_config is not None else {}
        if temperature is not None:
            inf_cfg["temperature"] = temperature
        if max_tokens is not None:
            inf_cfg["maxTokens"] = max_tokens
        if inf_cfg:
            request_kwargs["inferenceConfig"] = inf_cfg

        active_guardrail = guardrail if guardrail is not None else self.default_guardrail
        if active_guardrail is not None:
            request_kwargs["guardrailConfig"] = active_guardrail.to_bedrock_config()

        raw_response: dict[str, Any] = self.runtime_client.converse(**request_kwargs)

        text = _extract_response_text(raw_response)
        usage_raw = raw_response.get("usage", {})
        in_tokens = int(usage_raw.get("inputTokens", 0))
        out_tokens = int(usage_raw.get("outputTokens", 0))
        tot_tokens = int(usage_raw.get("totalTokens", in_tokens + out_tokens))
        token_usage = TokenUsage(
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            total_tokens=tot_tokens,
        )

        cost_usd = self._compute_cost_usd(resolved_model, in_tokens, out_tokens)
        guardrail_action = _extract_guardrail_action(raw_response)

        # Log scrubbed response text
        logger.info(
            "bedrock.converse.response trace_id=%s tenant_id=%s model_id=%s cost_usd=%.8f guardrail_action=%s response=%s",
            trace_id,
            tid,
            resolved_model,
            cost_usd,
            guardrail_action,
            scrub_text(text),
        )

        # Post-call quota enforcement & usage accounting
        record = UsageRecord(
            tenant_id=tid,
            task=task,
            model_id=resolved_model,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            cost_usd=cost_usd,
            trace_id=trace_id,
            run_id=run_id,
            session_id=session_id,
        )
        try:
            self._check_budgets(
                tenant_id=tid,
                task=task,
                additional_cost_usd=cost_usd,
                run_id=run_id,
                session_id=session_id,
            )
        finally:
            self._usage_records.append(record)

        return LlmResponse(
            text=text,
            usage=token_usage,
            cost_usd=cost_usd,
            model_id=resolved_model,
            guardrail_action=guardrail_action,
            trace_id=trace_id,
        )

    def extract[TModel: BaseModel](
        self,
        text: str,
        schema: type[TModel],
        *,
        tenant_id: str | None,
        task: str = "extract",
        model_id: str | None = None,
        instructions: str | None = None,
        guardrail: GuardrailRef | None = None,
        run_id: str | None = None,
        session_id: str | None = None,
    ) -> ExtractResult[TModel]:
        """Extract structured data conforming to Pydantic `schema` via Bedrock Converse."""
        schema_json = json.dumps(schema.model_json_schema(), sort_keys=True)
        system_prompt = (
            "Extract the requested fields as a single JSON object matching the JSON Schema. "
            "Return ONLY valid JSON with no extra commentary."
        )
        if instructions:
            system_prompt = f"{system_prompt}\n{instructions}"

        user_prompt = f"JSON Schema:\n{schema_json}\n\nDocument:\n{text}"
        response = self.converse(
            user_prompt,
            tenant_id=tenant_id,
            task=task,
            model_id=model_id,
            system=system_prompt,
            temperature=0.0,
            guardrail=guardrail,
            run_id=run_id,
            session_id=session_id,
        )

        cleaned = _strip_json_fences(response.text)
        try:
            parsed = schema.model_validate_json(cleaned)
        except ValidationError as exc:
            raise ExternalServiceError(
                f"Bedrock extraction output did not conform to schema {schema.__name__}: {exc}",
                code="ONECH_LLM_EXTRACTION_INVALID",
                remediation="Inspect the model response or refine the extraction prompt/schema.",
                doc_path="docs/spec.md",
            ) from exc

        return ExtractResult(data=parsed, response=response)

    def classify(
        self,
        text: str,
        labels: Sequence[str],
        *,
        tenant_id: str | None,
        task: str = "classify",
        model_id: str | None = None,
        instructions: str | None = None,
        guardrail: GuardrailRef | None = None,
        run_id: str | None = None,
        session_id: str | None = None,
    ) -> ClassifyResult:
        """Classify `text` into one of the allowed `labels` via Bedrock Converse."""
        if not labels:
            raise ConfigError(
                "classify() requires at least one candidate label.",
                code="ONECH_LLM_LABELS_EMPTY",
                remediation="Pass a non-empty sequence of target classification labels.",
            )
        label_list = [str(lbl) for lbl in labels]
        system_prompt = (
            f"Classify the input into exactly one of these labels: {json.dumps(label_list)}. "
            'Return JSON: {"label": "<label>", "confidence": 0.0}.'
        )
        if instructions:
            system_prompt = f"{system_prompt}\n{instructions}"

        response = self.converse(
            text,
            tenant_id=tenant_id,
            task=task,
            model_id=model_id,
            system=system_prompt,
            temperature=0.0,
            guardrail=guardrail,
            run_id=run_id,
            session_id=session_id,
        )

        cleaned = _strip_json_fences(response.text)
        confidence: float | None = None
        candidate_label: str = cleaned
        try:
            parsed_obj = _as_str_mapping(json.loads(cleaned))
            if parsed_obj is not None and "label" in parsed_obj:
                candidate_label = str(parsed_obj["label"]).strip()
                if parsed_obj.get("confidence") is not None:
                    confidence = float(parsed_obj["confidence"])
        except json.JSONDecodeError:
            candidate_label = cleaned.strip().strip('"').strip("'")

        lookup = {lbl.lower(): lbl for lbl in label_list}
        matched = lookup.get(candidate_label.lower())
        if matched is None:
            raise ExternalServiceError(
                f"Model returned label {candidate_label!r} not in allowed labels {label_list}.",
                code="ONECH_LLM_CLASSIFICATION_INVALID",
                valid_values=label_list,
                remediation="Refine the classification prompt or allowed label set.",
            )

        return ClassifyResult(label=matched, confidence=confidence, response=response)

    def get_prompt(self, key: str, version: str = "DRAFT") -> PromptTemplate:
        """Retrieve a versioned prompt from local registry or Bedrock Prompt Management."""
        if (key, version) in self._local_prompts:
            return self._local_prompts[(key, version)]

        raw: dict[str, Any] = self.agent_client.get_prompt(
            promptIdentifier=key,
            promptVersion=version,
        )
        variants = _as_any_list(raw.get("variants"))
        text = ""
        system: str | None = None
        model_id: str | None = None
        if variants:
            v0 = _as_str_mapping(variants[0])
            if v0 is not None:
                model_id = str(v0["modelId"]) if v0.get("modelId") is not None else None
                tcfg = _as_str_mapping(v0.get("templateConfiguration"))
                if tcfg is not None:
                    text_cfg = _as_str_mapping(tcfg.get("text"))
                    if text_cfg is not None and "text" in text_cfg:
                        text = str(text_cfg["text"])
                    chat_cfg = _as_str_mapping(tcfg.get("chat"))
                    if chat_cfg is not None:
                        sys_blocks = _as_any_list(chat_cfg.get("system"))
                        if sys_blocks:
                            sys0 = _as_str_mapping(sys_blocks[0])
                            if sys0 is not None:
                                system = str(sys0.get("text", ""))
                        msg_blocks = _as_any_list(chat_cfg.get("messages"))
                        if msg_blocks:
                            msg0 = _as_str_mapping(msg_blocks[0])
                            content = (
                                _as_any_list(msg0.get("content")) if msg0 is not None else None
                            )
                            if content:
                                c0 = _as_str_mapping(content[0])
                                if c0 is not None:
                                    text = str(c0.get("text", ""))

        return PromptTemplate(
            key=key,
            version=str(raw.get("version", version)),
            text=text,
            system=system,
            model_id=model_id,
            metadata={"arn": raw.get("arn"), "name": raw.get("name")},
        )

    def usage(self, tenant_id: str | None) -> TenantUsageSummary:
        """Return aggregated token usage and USD cost tagged with `tenant_id`."""
        tid = _validate_tenant_id(tenant_id)
        records = tuple(r for r in self._usage_records if r.tenant_id == tid)
        return TenantUsageSummary(
            tenant_id=tid,
            call_count=len(records),
            total_input_tokens=sum(r.input_tokens for r in records),
            total_output_tokens=sum(r.output_tokens for r in records),
            total_cost_usd=round(sum(r.cost_usd for r in records), 8),
            records=records,
        )


def converse(
    client: LlmClient,
    messages: str | Sequence[Mapping[str, Any]],
    *,
    tenant_id: str | None,
    task: str = "chat",
    model_id: str | None = None,
    system: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    guardrail: GuardrailRef | None = None,
    run_id: str | None = None,
    session_id: str | None = None,
) -> LlmResponse:
    """Functional wrapper around `LlmClient.converse`."""
    return client.converse(
        messages,
        tenant_id=tenant_id,
        task=task,
        model_id=model_id,
        system=system,
        temperature=temperature,
        max_tokens=max_tokens,
        guardrail=guardrail,
        run_id=run_id,
        session_id=session_id,
    )


def extract[TModel: BaseModel](
    client: LlmClient,
    text: str,
    schema: type[TModel],
    *,
    tenant_id: str | None,
    task: str = "extract",
    model_id: str | None = None,
    instructions: str | None = None,
    guardrail: GuardrailRef | None = None,
    run_id: str | None = None,
    session_id: str | None = None,
) -> ExtractResult[TModel]:
    """Functional wrapper around `LlmClient.extract`."""
    return client.extract(
        text,
        schema,
        tenant_id=tenant_id,
        task=task,
        model_id=model_id,
        instructions=instructions,
        guardrail=guardrail,
        run_id=run_id,
        session_id=session_id,
    )


def classify(
    client: LlmClient,
    text: str,
    labels: Sequence[str],
    *,
    tenant_id: str | None,
    task: str = "classify",
    model_id: str | None = None,
    instructions: str | None = None,
    guardrail: GuardrailRef | None = None,
    run_id: str | None = None,
    session_id: str | None = None,
) -> ClassifyResult:
    """Functional wrapper around `LlmClient.classify`."""
    return client.classify(
        text,
        labels,
        tenant_id=tenant_id,
        task=task,
        model_id=model_id,
        instructions=instructions,
        guardrail=guardrail,
        run_id=run_id,
        session_id=session_id,
    )


def model_for(client: LlmClient, task: str) -> str:
    """Functional wrapper around `LlmClient.model_for`."""
    return client.model_for(task)


def get_prompt(client: LlmClient, key: str, version: str = "DRAFT") -> PromptTemplate:
    """Functional wrapper around `LlmClient.get_prompt`."""
    return client.get_prompt(key, version)


def usage(client: LlmClient, tenant_id: str | None) -> TenantUsageSummary:
    """Functional wrapper around `LlmClient.usage`."""
    return client.usage(tenant_id)
