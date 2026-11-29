"""Unit tests for `onech.aiapps.pii.llm_recogniser` (`M5b-PII-LLM`) across 6 ASEAN languages."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from onech.aiapps.config.models import LlmConfig, LlmModelSpec, LlmQuota
from onech.aiapps.errors import ConfigError
from onech.aiapps.llm import LlmClient
from onech.aiapps.pii.llm_recogniser import (
    SUPPORTED_LANGUAGES,
    aredact_document,
    redact_document,
)


class FakeBedrockRuntime:
    """Recorded Bedrock Converse fixture capturing prompts without real AWS calls."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        assert self._responses, "No recorded Bedrock Converse response remaining"
        return self._responses.pop(0)


def _converse_json(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "output": {
            "message": {
                "role": "assistant",
                "content": [{"text": json.dumps(payload, ensure_ascii=False)}],
            }
        },
        "stopReason": "end_turn",
        "usage": {"inputTokens": 250, "outputTokens": 80, "totalTokens": 330},
    }


def _make_llm_client(responses: list[dict[str, Any]]) -> tuple[LlmClient, FakeBedrockRuntime]:
    runtime = FakeBedrockRuntime(responses)
    cfg = LlmConfig(
        inference="in_region",
        sensitive="in_region",
        models={"extract": LlmModelSpec(id="anthropic.claude-sonnet-5")},
        quota=LlmQuota(enforce="server", tag="tenant_id"),
    )
    client = LlmClient(llm_config=cfg, bedrock_runtime_client=runtime)
    return client, runtime


def test_deterministic_module_still_has_zero_llm_or_recogniser_imports() -> None:
    """Invariant: M5a-PII-DET (`deterministic.py`) MUST NOT import `llm_recogniser` or `onech.aiapps.llm`."""
    repo_root = Path(__file__).resolve().parents[2]
    target = repo_root / "packages/aiapps/src/onech/aiapps/pii/deterministic.py"
    tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))

    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module)

    forbidden_prefixes = (
        "onech.aiapps.llm",
        "onech.aiapps.pii.llm_recogniser",
        "llm_recogniser",
        "spacy",
        "presidio",
        "boto3",
    )
    for mod in imported:
        for prefix in forbidden_prefixes:
            assert mod != prefix and not mod.startswith(f"{prefix}."), (
                f"Forbidden import {mod!r} detected in deterministic.py"
            )


@pytest.mark.parametrize(
    ("language", "text", "llm_entities", "expected_det_count", "expected_llm_count", "must_redact"),
    [
        (
            "en",
            "Customer Tan Wei Ming (NRIC S1234567D) lives at 10 Marina Blvd, Singapore.",
            [
                {"kind": "PERSON_NAME", "value": "Tan Wei Ming", "confidence": 0.98},
                {"kind": "ADDRESS", "value": "10 Marina Blvd, Singapore", "confidence": 0.95},
            ],
            1,
            2,
            ["S1234567D", "Tan Wei Ming", "10 Marina Blvd, Singapore"],
        ),
        (
            "th",
            "ผู้สมัคร สมชาย ใจดี เลขบัตร 1-1007-01234-56-7 ที่อยู่ 99 ถนนสุขุมวิท กรุงเทพฯ",
            [
                {"kind": "PERSON_NAME", "value": "สมชาย ใจดี", "confidence": 0.96},
                {"kind": "TH_NATIONAL_ID", "value": "1-1007-01234-56-7", "confidence": 0.99},
                {"kind": "ADDRESS", "value": "99 ถนนสุขุมวิท กรุงเทพฯ", "confidence": 0.91},
            ],
            0,
            3,
            ["สมชาย ใจดี", "1-1007-01234-56-7", "99 ถนนสุขุมวิท กรุงเทพฯ"],
        ),
        (
            "vi",
            "Khách hàng Nguyễn Văn An, CCCD 079092001234, địa chỉ 12 Lê Lợi, Quận 1.",
            [
                {"kind": "PERSON_NAME", "value": "Nguyễn Văn An", "confidence": 0.97},
                {"kind": "VN_CCCD", "value": "079092001234", "confidence": 0.95},
                {"kind": "ADDRESS", "value": "12 Lê Lợi, Quận 1", "confidence": 0.92},
            ],
            0,
            3,
            ["Nguyễn Văn An", "079092001234", "12 Lê Lợi, Quận 1"],
        ),
        (
            "ms",
            "Pemohon Ahmad bin Ismail, MyKad 900512-14-5678, alamat No 5 Jalan Ampang.",
            [
                {"kind": "PERSON_NAME", "value": "Ahmad bin Ismail", "confidence": 0.97},
                {"kind": "ADDRESS", "value": "No 5 Jalan Ampang", "confidence": 0.93},
            ],
            1,
            2,
            ["900512-14-5678", "Ahmad bin Ismail", "No 5 Jalan Ampang"],
        ),
        (
            "id",
            "Nasabah Budi Santoso, NIK 3174051508920001, alamat Jl Sudirman No 8 Jakarta.",
            [
                {"kind": "PERSON_NAME", "value": "Budi Santoso", "confidence": 0.96},
                {"kind": "ADDRESS", "value": "Jl Sudirman No 8 Jakarta", "confidence": 0.90},
            ],
            1,
            2,
            ["3174051508920001", "Budi Santoso", "Jl Sudirman No 8 Jakarta"],
        ),
        (
            "tl",
            "Kliyente Juan Dela Cruz, PhilSys 1234-5678-9012-3456, TIN 123-456-789, nakatira sa Makati.",
            [
                {"kind": "PERSON_NAME", "value": "Juan Dela Cruz", "confidence": 0.98},
                {"kind": "ADDRESS", "value": "Makati", "confidence": 0.88},
            ],
            2,
            2,
            ["1234-5678-9012-3456", "123-456-789", "Juan Dela Cruz", "Makati"],
        ),
    ],
)
def test_redact_document_six_asean_languages(
    language: str,
    text: str,
    llm_entities: list[dict[str, Any]],
    expected_det_count: int,
    expected_llm_count: int,
    must_redact: list[str],
) -> None:
    assert language in SUPPORTED_LANGUAGES
    client, runtime = _make_llm_client([_converse_json({"entities": llm_entities})])

    result = redact_document(
        text,
        language=language,
        llm_client=client,
        tenant_id="t_asean_test",
    )

    assert result.language == language
    assert result.deterministic_count == expected_det_count
    assert result.llm_count == expected_llm_count
    assert len(result.entities) == expected_det_count + expected_llm_count

    for secret_value in must_redact:
        assert secret_value not in result.redacted_text

    # Verify deterministic PII was already scrubbed before hitting Bedrock
    assert len(runtime.calls) == 1
    sent_prompt = runtime.calls[0]["messages"][0]["content"][0]["text"]
    if expected_det_count > 0:
        assert "[REDACTED:" in sent_prompt


def test_redact_document_locale_normalization_and_empty_text() -> None:
    client, runtime = _make_llm_client([])
    res = redact_document("", language="th-TH", llm_client=client, tenant_id="t_acme")
    assert res.redacted_text == ""
    assert res.language == "th"
    assert res.deterministic_count == 0
    assert res.llm_count == 0
    assert runtime.calls == []


def test_redact_document_rejects_unsupported_language() -> None:
    client, _ = _make_llm_client([])
    with pytest.raises(ConfigError) as exc_info:
        redact_document("hello", language="de", llm_client=client, tenant_id="t_acme")
    assert exc_info.value.code == "ONECH_PII_LANGUAGE_UNSUPPORTED"


def test_aredact_document_async_wrapper() -> None:
    import asyncio

    client, _ = _make_llm_client(
        [
            _converse_json(
                {"entities": [{"kind": "PERSON_NAME", "value": "Siti Aminah", "confidence": 0.95}]}
            )
        ]
    )
    res = asyncio.run(
        aredact_document(
            "Pemohon Siti Aminah, MyKad 900512-14-5678.",
            language="ms",
            llm_client=client,
            tenant_id="t_my",
        )
    )
    assert res.deterministic_count == 1
    assert res.llm_count == 1
    assert "900512-14-5678" not in res.redacted_text
    assert "Siti Aminah" not in res.redacted_text
