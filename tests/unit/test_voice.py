"""Unit tests for `onech.aiapps.voice` (`M19-VOICE`)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from onech.aiapps.errors import ConfigError
from onech.aiapps.voice import SUPPORTED_VOICE_LANGUAGES, transcribe, word_error_rate


class _FakeTranscriber:
    def __init__(self, transcript: str) -> None:
        self.transcript = transcript
        self.calls: list[tuple[str, str, bool]] = []

    def transcribe(
        self,
        audio_ref: str,
        *,
        language: str,
        enable_native_pii_redaction: bool,
    ) -> str:
        self.calls.append((audio_ref, language, enable_native_pii_redaction))
        return self.transcript


class _FakeLlmClient:
    def extract(
        self,
        text: str,
        schema: type[Any],
        *,
        tenant_id: str,
        task: str = "extract",
        model_id: str | None = None,
        instructions: str | None = None,
    ) -> Any:
        _ = (text, tenant_id, task, model_id, instructions)
        data = schema.model_validate(
            {
                "entities": [
                    {"kind": "PERSON_NAME", "value": "Juan Dela Cruz", "confidence": 0.96},
                ]
            }
        )
        return SimpleNamespace(data=data)


def test_transcribe_english_routes_to_native_pii_redaction() -> None:
    transcriber = _FakeTranscriber("Customer [NAME] called regarding invoice 104.")
    result = transcribe(
        "s3://bucket/call-en-01.wav",
        language="en-SG",
        transcriber=transcriber,
        tenant_id="tenant-sg-01",
    )

    assert result.language == "en"
    assert result.pii_redaction_mode == "native_transcribe"
    assert result.native_pii_redaction_enabled is True
    assert transcriber.calls == [("s3://bucket/call-en-01.wav", "en", True)]


@pytest.mark.parametrize("lang", ["tl", "th", "vi", "ms", "id"])
def test_transcribe_asean_languages_route_to_deterministic_scrubber(lang: str) -> None:
    transcriber = _FakeTranscriber("ID pelanggan 3171010101900001 dan NRIC S1234567D.")
    result = transcribe(
        f"s3://bucket/call-{lang}.wav",
        language=lang,
        transcriber=transcriber,
        tenant_id="tenant-asean-01",
    )

    assert result.language == lang
    assert result.pii_redaction_mode == "deterministic"
    assert result.native_pii_redaction_enabled is False
    assert result.redacted_entities_count == 2
    assert "3171010101900001" not in result.text
    assert "S1234567D" not in result.text
    assert "[REDACTED:ID_NIK]" in result.text
    assert "[REDACTED:SG_NRIC_FIN]" in result.text
    assert transcriber.calls == [(f"s3://bucket/call-{lang}.wav", lang, False)]


def test_transcribe_asean_language_with_optional_llm_client_uses_m5b() -> None:
    transcriber = _FakeTranscriber("Ako si Juan Dela Cruz, TIN 123-456-789-000.")
    fake_llm: Any = _FakeLlmClient()
    result = transcribe(
        "s3://bucket/call-tl-02.wav",
        language="tl",
        transcriber=transcriber,
        llm_client=fake_llm,
        tenant_id="tenant-ph-01",
    )

    assert result.language == "tl"
    assert result.pii_redaction_mode == "deterministic_and_llm"
    assert result.native_pii_redaction_enabled is False
    assert "Juan Dela Cruz" not in result.text
    assert "123-456-789-000" not in result.text
    assert "[REDACTED:PERSON_NAME]" in result.text
    assert "[REDACTED:PH_TIN]" in result.text
    assert result.redacted_entities_count == 2


def test_transcribe_rejects_unsupported_language() -> None:
    expected_langs = frozenset({"en", "tl", "th", "vi", "ms", "id"})
    assert expected_langs == SUPPORTED_VOICE_LANGUAGES
    transcriber = _FakeTranscriber("bonjour")
    with pytest.raises(ConfigError) as exc_info:
        transcribe(
            "s3://bucket/call-fr.wav",
            language="fr",
            transcriber=transcriber,
            tenant_id="tenant-01",
        )
    assert exc_info.value.code == "ONECH_VOICE_LANGUAGE_UNSUPPORTED"


def test_word_error_rate_calculation() -> None:
    assert word_error_rate("hello world", "hello world") == 0.0
    assert word_error_rate("Hello World", "hello world") == 0.0
    assert word_error_rate("the cat sat on the mat", "the dog sat on mat") == pytest.approx(2 / 6)
    assert word_error_rate("", "") == 0.0
    assert word_error_rate("", "extra") == 1.0
