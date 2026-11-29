"""Unit tests for `onech.aiapps.llm` (`M6-LLM`) with recorded Bedrock Converse fixtures."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import pytest
from pydantic import BaseModel

from onech.aiapps.config.models import LlmBudgets, LlmConfig, LlmModelSpec, LlmQuota, PolicyConfig
from onech.aiapps.config.region import ModelEntry, RegionSnapshot
from onech.aiapps.errors import (
    AuthError,
    ConfigError,
    PolicyViolationError,
    QuotaExceededError,
    ResidencyError,
)
from onech.aiapps.llm import (
    GuardrailRef,
    LlmClient,
    PromptTemplate,
    classify,
    converse,
    extract,
    get_prompt,
    model_for,
    usage,
)


class FakeBedrockRuntime:
    """Recorded Bedrock Converse fixture client capturing requests without AWS calls."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if not self._responses:
            raise AssertionError("No recorded Bedrock Converse response left")
        return self._responses.pop(0)


class FakeBedrockAgent:
    """Recorded Bedrock Prompt Management fixture client."""

    def __init__(self, response: dict[str, Any]) -> None:
        self._response = response
        self.calls: list[dict[str, Any]] = []

    def get_prompt(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return self._response


def _make_converse_fixture(
    text: str,
    *,
    input_tokens: int = 1000,
    output_tokens: int = 500,
    stop_reason: str = "end_turn",
    guardrail_action: str | None = None,
) -> dict[str, Any]:
    resp: dict[str, Any] = {
        "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
        "stopReason": stop_reason,
        "usage": {
            "inputTokens": input_tokens,
            "outputTokens": output_tokens,
            "totalTokens": input_tokens + output_tokens,
        },
    }
    if guardrail_action is not None:
        resp["trace"] = {"guardrail": {"action": guardrail_action}}
    return resp


def _default_llm_config(
    *,
    budgets: LlmBudgets | None = None,
    chat_budget_per_unit: float | None = None,
) -> LlmConfig:
    return LlmConfig(
        inference="in_region",
        sensitive="in_region",
        models={
            "chat": LlmModelSpec(
                id="anthropic.claude-sonnet-5",
                budget_usd_per_unit=chat_budget_per_unit,
            ),
            "extract": LlmModelSpec(id="anthropic.claude-sonnet-5"),
            "classify": LlmModelSpec(id="anthropic.claude-sonnet-5"),
        },
        budgets=budgets,
        quota=LlmQuota(enforce="server", tag="tenant_id"),
    )


def test_converse_extract_classify_and_usage() -> None:
    class Invoice(BaseModel):
        vendor: str
        total_sgd: float

    runtime = FakeBedrockRuntime(
        [
            _make_converse_fixture("Hello from Bedrock!", input_tokens=2000, output_tokens=1000),
            _make_converse_fixture(
                '```json\n{"vendor": "Acme Pte Ltd", "total_sgd": 128.50}\n```',
                input_tokens=1000,
                output_tokens=200,
            ),
            _make_converse_fixture(
                '{"label": "invoice", "confidence": 0.97}',
                input_tokens=500,
                output_tokens=50,
            ),
        ]
    )
    client = LlmClient(_default_llm_config(), bedrock_runtime_client=runtime)

    assert model_for(client, "chat") == "anthropic.claude-sonnet-5"
    with pytest.raises(ConfigError):
        model_for(client, "nonexistent_task")

    r1 = converse(client, "Hi there", tenant_id="tenant-a", task="chat")
    assert r1.text == "Hello from Bedrock!"
    assert r1.model_id == "anthropic.claude-sonnet-5"
    assert r1.usage.input_tokens == 2000
    assert r1.usage.output_tokens == 1000
    assert r1.usage.total_tokens == 3000
    # 2000/1M * 3.0 + 1000/1M * 15.0 = 0.006 + 0.015 = 0.021
    assert r1.cost_usd == pytest.approx(0.021)
    assert r1.trace_id

    ext = extract(client, "Invoice from Acme Pte Ltd for SGD 128.50", Invoice, tenant_id="tenant-a")
    assert ext.data == Invoice(vendor="Acme Pte Ltd", total_sgd=128.5)
    assert ext.response.model_id == "anthropic.claude-sonnet-5"

    cls_res = classify(
        client,
        "Tax Invoice #991",
        ["invoice", "receipt", "contract"],
        tenant_id="tenant-a",
    )
    assert cls_res.label == "invoice"
    assert cls_res.confidence == pytest.approx(0.97)

    summary = usage(client, "tenant-a")
    assert summary.call_count == 3
    assert summary.total_input_tokens == 3500
    assert summary.total_output_tokens == 1250
    assert summary.total_cost_usd > 0.0

    # Different tenant starts at zero
    assert usage(client, "tenant-b").call_count == 0


def test_runtime_residency_and_model_policy_enforcement() -> None:
    runtime = FakeBedrockRuntime([_make_converse_fixture("should-not-run")])
    client = LlmClient(
        _default_llm_config(),
        policy=PolicyConfig(data_residency="region_only", sector="bfsi"),
        bedrock_runtime_client=runtime,
    )

    # Rejects global.* under region_only
    with pytest.raises(ResidencyError) as exc_global:
        client.converse("hi", tenant_id="t1", model_id="global.anthropic.claude-sonnet-5")
    assert exc_global.value.code == "ONECH_GLOBAL_INFERENCE_FORBIDDEN"

    # Rejects unapproved apac.* under region_only
    with pytest.raises(ResidencyError) as exc_apac:
        client.converse("hi", tenant_id="t1", model_id="apac.amazon.nova-pro-v1:0")
    assert exc_apac.value.code == "ONECH_GEO_INFERENCE_FORBIDDEN"

    # Rejects non-Bedrock models
    with pytest.raises(ResidencyError) as exc_non_bedrock:
        client.converse("hi", tenant_id="t1", model_id="openai/gpt-4o")
    assert exc_non_bedrock.value.code == "ONECH_BEDROCK_ONLY_VIOLATION"

    # Rejects CN models in BFSI sector
    with pytest.raises(ResidencyError) as exc_cn:
        client.converse("hi", tenant_id="t1", model_id="moonshotai.kimi-k2.5")
    assert exc_cn.value.code == "ONECH_CN_MODEL_FORBIDDEN_SECTOR"

    # Rejects blank tenant_id with 403
    with pytest.raises(AuthError) as exc_tenant:
        client.converse("hi", tenant_id="")
    assert exc_tenant.value.http_status == 403

    # Verify Bedrock was NEVER invoked for any rejected call
    assert runtime.calls == []


def test_eol_model_rejected_at_runtime() -> None:
    eol_snapshot = RegionSnapshot(
        region="ap-southeast-1",
        verified_at="2026-11-29",
        services=frozenset({"bedrock"}),
        models={
            "anthropic.claude-sonnet-5": ModelEntry(
                model_id="anthropic.claude-sonnet-5",
                provider="bedrock",
                route="in_region",
                origin="us",
                opt_in_required=False,
                eol_date=date(2026, 12, 15),  # 16 days away <= 60d window
            )
        },
        guardrails={},
    )
    runtime = FakeBedrockRuntime([_make_converse_fixture("unused")])
    client = LlmClient(
        _default_llm_config(),
        bedrock_runtime_client=runtime,
        region_snapshot=eol_snapshot,
        today=date(2026, 11, 29),
    )
    with pytest.raises(PolicyViolationError) as exc_eol:
        client.converse("hi", tenant_id="t1")
    assert exc_eol.value.code == "ONECH_MODEL_EOL"
    assert runtime.calls == []


def test_quota_enforcement_per_tenant_run_and_task() -> None:
    # 1. Per-tenant monthly budget exceeded (cost = 0.021 > 0.01)
    runtime1 = FakeBedrockRuntime(
        [_make_converse_fixture("ok", input_tokens=2000, output_tokens=1000)]
    )
    client1 = LlmClient(
        _default_llm_config(budgets=LlmBudgets(per_tenant_usd_month=0.01)),
        bedrock_runtime_client=runtime1,
    )
    with pytest.raises(QuotaExceededError) as exc_tenant:
        client1.converse("expensive prompt", tenant_id="tenant-q")
    assert exc_tenant.value.http_status == 429
    assert len(runtime1.calls) == 1
    # Subsequent call must be blocked pre-flight without invoking Bedrock again
    with pytest.raises(QuotaExceededError):
        client1.converse("should be blocked pre-flight", tenant_id="tenant-q")
    assert len(runtime1.calls) == 1

    # 2. Per-run budget exceeded on second call in same run
    runtime2 = FakeBedrockRuntime(
        [
            _make_converse_fixture("first", input_tokens=1000, output_tokens=500),  # 0.0105
            _make_converse_fixture(
                "second", input_tokens=1000, output_tokens=500
            ),  # +0.0105 > 0.015
        ]
    )
    client2 = LlmClient(
        _default_llm_config(budgets=LlmBudgets(max_usd_per_run=0.015)),
        bedrock_runtime_client=runtime2,
    )
    client2.converse("step 1", tenant_id="tenant-q", run_id="run-1")
    with pytest.raises(QuotaExceededError) as exc_run:
        client2.converse("step 2", tenant_id="tenant-q", run_id="run-1")
    assert exc_run.value.http_status == 429

    # 3. Per-task unit budget exceeded
    runtime3 = FakeBedrockRuntime(
        [_make_converse_fixture("big", input_tokens=2000, output_tokens=1000)]
    )
    client3 = LlmClient(
        _default_llm_config(chat_budget_per_unit=0.005),
        bedrock_runtime_client=runtime3,
    )
    with pytest.raises(QuotaExceededError) as exc_task:
        client3.converse("hi", tenant_id="tenant-q", task="chat")
    assert exc_task.value.http_status == 429


def test_guardrails_passthrough_and_intervention() -> None:
    runtime = FakeBedrockRuntime(
        [
            _make_converse_fixture(
                "Sorry, I cannot assist with that request.",
                stop_reason="guardrail_intervened",
                guardrail_action="GUARDRAIL_INTERVENED",
            )
        ]
    )
    gr = GuardrailRef(guardrail_identifier="gr-abc123", guardrail_version="1")
    client = LlmClient(_default_llm_config(), guardrail=gr, bedrock_runtime_client=runtime)

    resp = client.converse("blocked content", tenant_id="t1")
    assert resp.guardrail_action == "GUARDRAIL_INTERVENED"
    assert runtime.calls[0]["guardrailConfig"] == {
        "guardrailIdentifier": "gr-abc123",
        "guardrailVersion": "1",
        "trace": "enabled",
    }


def test_m5a_pii_log_scrubbing(caplog: pytest.LogCaptureFixture) -> None:
    runtime = FakeBedrockRuntime(
        [_make_converse_fixture("Confirmed MY MyKad 900512-14-5678 and ID NIK 3273015508920002.")]
    )
    client = LlmClient(_default_llm_config(), bedrock_runtime_client=runtime)

    with caplog.at_level(logging.INFO, logger="onech.aiapps.llm"):
        client.converse("Verify SG NRIC S1234567D for customer.", tenant_id="t1")

    full_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "S1234567D" not in full_logs
    assert "900512-14-5678" not in full_logs
    assert "3273015508920002" not in full_logs
    assert "[REDACTED:SG_NRIC_FIN]" in full_logs
    assert "[REDACTED:MY_MYKAD]" in full_logs
    assert "[REDACTED:ID_NIK]" in full_logs


def test_get_prompt_from_bedrock_and_local_registry() -> None:
    agent_client = FakeBedrockAgent(
        {
            "arn": "arn:aws:bedrock:ap-southeast-1:123456789012:prompt/PROMPT123",
            "name": "invoice-extract",
            "version": "2",
            "variants": [
                {
                    "modelId": "anthropic.claude-sonnet-5",
                    "templateConfiguration": {
                        "text": {"text": "Extract invoice fields from {{doc}}."}
                    },
                }
            ],
        }
    )
    local = {
        ("local-key", "1"): PromptTemplate(
            key="local-key",
            version="1",
            text="Local prompt body",
        )
    }
    client = LlmClient(
        _default_llm_config(),
        bedrock_agent_client=agent_client,
        local_prompts=local,
    )

    p_remote = get_prompt(client, "PROMPT123", "2")
    assert p_remote.text == "Extract invoice fields from {{doc}}."
    assert p_remote.model_id == "anthropic.claude-sonnet-5"
    assert agent_client.calls == [{"promptIdentifier": "PROMPT123", "promptVersion": "2"}]

    p_local = get_prompt(client, "local-key", "1")
    assert p_local.text == "Local prompt body"
