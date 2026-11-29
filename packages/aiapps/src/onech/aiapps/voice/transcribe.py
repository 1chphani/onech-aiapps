"""ASEAN multi-language voice transcription with PII redaction routing and WER metric (`M19-VOICE`)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.errors import ConfigError
from onech.aiapps.llm.client import LlmClient
from onech.aiapps.pii.deterministic import detect_pii, scrub_text
from onech.aiapps.pii.llm_recogniser import redact_document

__all__ = [
    "SUPPORTED_VOICE_LANGUAGES",
    "AudioTranscriber",
    "VoiceTranscriptResult",
    "transcribe",
    "word_error_rate",
]

SUPPORTED_VOICE_LANGUAGES: frozenset[str] = frozenset({"en", "tl", "th", "vi", "ms", "id"})


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class VoiceTranscriptResult(_StrictModel):
    """Redacted voice transcription result with explicit PII routing metadata."""

    audio_ref: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    language: str = Field(min_length=2)
    text: str
    pii_redaction_mode: Literal["native_transcribe", "deterministic", "deterministic_and_llm"]
    native_pii_redaction_enabled: bool
    redacted_entities_count: int = Field(ge=0)


@runtime_checkable
class AudioTranscriber(Protocol):
    """Protocol for Amazon Transcribe (or fake test double) audio transcription."""

    def transcribe(
        self,
        audio_ref: str,
        *,
        language: str,
        enable_native_pii_redaction: bool,
    ) -> str: ...


def _normalize_voice_language(language: str) -> str:
    code = language.strip().lower().split("-")[0].split("_")[0]
    if code not in SUPPORTED_VOICE_LANGUAGES:
        raise ConfigError(
            f"Unsupported voice transcription language {language!r}.",
            code="ONECH_VOICE_LANGUAGE_UNSUPPORTED",
            valid_values=sorted(SUPPORTED_VOICE_LANGUAGES),
            remediation="Specify one of the 6 supported ASEAN voice languages: en, tl, th, vi, ms, id.",
            doc_path="docs/spec.md",
        )
    return code


def transcribe(
    audio_ref: str,
    *,
    language: str,
    transcriber: AudioTranscriber | Callable[[str, str, bool], str],
    llm_client: LlmClient | None = None,
    tenant_id: str,
) -> VoiceTranscriptResult:
    """Transcribe audio and apply language-appropriate ASEAN PII redaction.

    - `en`: routes to native Amazon Transcribe PII redaction (`enable_native_pii_redaction=True`).
    - `tl`, `th`, `vi`, `ms`, `id`: disables native Transcribe PII redaction and routes through
      `onech.aiapps.pii.deterministic.scrub_text` (and `M5b-PII-LLM` `redact_document` when `llm_client` is provided).
    """
    ref = audio_ref.strip()
    tid = tenant_id.strip()
    if not ref or not tid:
        raise ConfigError(
            "transcribe() requires non-empty audio_ref and tenant_id.",
            code="ONECH_VOICE_ARGS_INVALID",
        )

    norm_lang = _normalize_voice_language(language)
    use_native = norm_lang == "en"

    if isinstance(transcriber, AudioTranscriber):
        raw_transcript = transcriber.transcribe(
            ref,
            language=norm_lang,
            enable_native_pii_redaction=use_native,
        )
    else:
        raw_transcript = transcriber(ref, norm_lang, use_native)

    if use_native:
        return VoiceTranscriptResult(
            audio_ref=ref,
            tenant_id=tid,
            language=norm_lang,
            text=raw_transcript,
            pii_redaction_mode="native_transcribe",
            native_pii_redaction_enabled=True,
            redacted_entities_count=0,
        )

    if llm_client is not None:
        redacted = redact_document(
            raw_transcript,
            language=norm_lang,
            llm_client=llm_client,
            tenant_id=tid,
        )
        return VoiceTranscriptResult(
            audio_ref=ref,
            tenant_id=tid,
            language=norm_lang,
            text=redacted.redacted_text,
            pii_redaction_mode="deterministic_and_llm",
            native_pii_redaction_enabled=False,
            redacted_entities_count=len(redacted.entities),
        )

    det_matches = detect_pii(raw_transcript)
    scrubbed = scrub_text(raw_transcript)
    return VoiceTranscriptResult(
        audio_ref=ref,
        tenant_id=tid,
        language=norm_lang,
        text=scrubbed,
        pii_redaction_mode="deterministic",
        native_pii_redaction_enabled=False,
        redacted_entities_count=len(det_matches),
    )


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Compute Word Error Rate (WER) via word-level Levenshtein distance."""
    ref_words = reference.strip().lower().split()
    hyp_words = hypothesis.strip().lower().split()

    if not ref_words:
        return 0.0 if not hyp_words else 1.0

    n_ref = len(ref_words)
    n_hyp = len(hyp_words)
    prev = list(range(n_hyp + 1))

    for i in range(1, n_ref + 1):
        curr = [i] + [0] * n_hyp
        ref_tok = ref_words[i - 1]
        for j in range(1, n_hyp + 1):
            cost = 0 if ref_tok == hyp_words[j - 1] else 1
            curr[j] = min(
                prev[j] + 1,  # deletion
                curr[j - 1] + 1,  # insertion
                prev[j - 1] + cost,  # substitution
            )
        prev = curr

    return prev[n_hyp] / n_ref
