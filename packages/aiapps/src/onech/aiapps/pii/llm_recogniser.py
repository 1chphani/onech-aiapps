"""Async/pipeline ASEAN PII recogniser combining `M5a-PII-DET` and Bedrock `M6-LLM` (`M5b-PII-LLM`).

Architectural invariant:
- Imports `onech.aiapps.pii.deterministic` (M5a) and `onech.aiapps.llm` (M6).
- `deterministic.py` MUST NEVER import this module or `onech.aiapps.llm` (no M5a <-> M6 cycle).
- Supports all 6 ASEAN languages (`en`, `th`, `vi`, `ms`, `id`, `tl`).
"""

from __future__ import annotations

import asyncio
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.errors import ConfigError
from onech.aiapps.llm.client import LlmClient
from onech.aiapps.pii.deterministic import detect_pii, scrub_text

__all__ = [
    "SUPPORTED_LANGUAGES",
    "DetectedPiiEntity",
    "RedactionResult",
    "aredact_document",
    "redact_document",
]

SUPPORTED_LANGUAGES: frozenset[str] = frozenset({"en", "th", "vi", "ms", "id", "tl"})

_LANGUAGE_HINTS: dict[str, str] = {
    "en": "English (names, residential addresses, phone numbers, email addresses, bank accounts)",
    "th": "Thai (Thai personal names, 13-digit Thai national IDs, Thai addresses, phone numbers)",
    "vi": "Vietnamese (Vietnamese full names, 12-digit CCCD/CMND IDs, addresses, phone numbers)",
    "ms": "Malay (Malay personal names including bin/binti, addresses, phone numbers, EPF/SOCSO)",
    "id": "Indonesian (Indonesian names, NPWP tax IDs, KK family card numbers, addresses, phone numbers)",
    "tl": "Tagalog/Filipino (Filipino personal names, SSS/GSIS/UMID numbers, addresses, phone numbers)",
}

_REDACTED_MARKER_RE = re.compile(r"^\[REDACTED:[A-Z0-9_]+\]$")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DetectedPiiEntity(_StrictModel):
    """Single detected PII entity span from either deterministic or LLM recognition."""

    kind: str = Field(min_length=1)
    value: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    source: Literal["deterministic", "llm"]
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class RedactionResult(_StrictModel):
    """Combined deterministic + Bedrock LLM redaction output for a document."""

    redacted_text: str
    entities: list[DetectedPiiEntity] = Field(default_factory=list[DetectedPiiEntity])
    deterministic_count: int = Field(ge=0)
    llm_count: int = Field(ge=0)
    language: str = Field(min_length=2)


class _LlmPiiSpan(_StrictModel):
    kind: str = Field(min_length=1)
    value: str = Field(min_length=1)
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)


class _LlmPiiExtraction(_StrictModel):
    entities: list[_LlmPiiSpan] = Field(default_factory=list[_LlmPiiSpan])


def _normalize_language(language: str) -> str:
    code = language.strip().lower().split("-")[0].split("_")[0]
    if code not in SUPPORTED_LANGUAGES:
        raise ConfigError(
            f"Unsupported PII redaction language {language!r}.",
            code="ONECH_PII_LANGUAGE_UNSUPPORTED",
            valid_values=sorted(SUPPORTED_LANGUAGES),
            remediation="Specify one of the 6 supported ASEAN languages: en, th, vi, ms, id, tl.",
            doc_path="docs/spec.md",
        )
    return code


def _sanitize_kind(kind: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", kind.strip().upper()).strip("_")
    return cleaned or "PII"


def _overlaps(start: int, end: int, occupied: list[tuple[int, int]]) -> bool:
    return any(start < occ_end and end > occ_start for occ_start, occ_end in occupied)


def redact_document(
    text: str,
    *,
    language: str,
    llm_client: LlmClient,
    tenant_id: str,
    task: str = "extract",
    model_id: str | None = None,
    min_confidence: float = 0.5,
) -> RedactionResult:
    """Redact ASEAN PII by running `M5a-PII-DET` first, then Bedrock `M6-LLM` entity extraction.

    Deterministic tokens (SG NRIC/FIN, MY MyKad, PH PhilSys, PH TIN, ID NIK) are redacted
    before the text is sent to Bedrock so structured national IDs are never exposed to the LLM.
    """
    norm_lang = _normalize_language(language)
    if not text:
        return RedactionResult(
            redacted_text="",
            entities=[],
            deterministic_count=0,
            llm_count=0,
            language=norm_lang,
        )

    # Stage 1: Deterministic ASEAN PII detection & scrubbing (M5a-PII-DET)
    det_matches = detect_pii(text)
    det_scrubbed = scrub_text(text)

    accepted_entities: list[DetectedPiiEntity] = []
    occupied_spans: list[tuple[int, int]] = []
    for match in det_matches:
        accepted_entities.append(
            DetectedPiiEntity(
                kind=match.kind,
                value=match.value,
                start=match.start,
                end=match.end,
                source="deterministic",
                confidence=1.0,
            )
        )
        occupied_spans.append((match.start, match.end))

    # Stage 2: Contextual ASEAN PII extraction via Bedrock M6-LLM
    lang_hint = _LANGUAGE_HINTS[norm_lang]
    instructions = (
        f"Identify all remaining personal identifiable information (PII) in this {lang_hint} text. "
        "Ignore any existing [REDACTED:...] placeholders. "
        "Return exact verbatim substrings as 'value', uppercase entity type as 'kind' "
        "(e.g. PERSON_NAME, ADDRESS, PHONE, EMAIL, NATIONAL_ID, TAX_ID), and 'confidence' in [0, 1]."
    )
    llm_extraction = llm_client.extract(
        det_scrubbed,
        _LlmPiiExtraction,
        tenant_id=tenant_id,
        task=task,
        model_id=model_id,
        instructions=instructions,
    )

    llm_entities: list[DetectedPiiEntity] = []
    sorted_spans = sorted(
        llm_extraction.data.entities,
        key=lambda span: len(span.value.strip()),
        reverse=True,
    )
    for span in sorted_spans:
        val = span.value.strip()
        if not val or span.confidence < min_confidence or _REDACTED_MARKER_RE.match(val):
            continue
        kind = _sanitize_kind(span.kind)
        for found in re.finditer(re.escape(val), text):
            start, end = found.start(), found.end()
            if _overlaps(start, end, occupied_spans):
                continue
            occupied_spans.append((start, end))
            llm_entities.append(
                DetectedPiiEntity(
                    kind=kind,
                    value=text[start:end],
                    start=start,
                    end=end,
                    source="llm",
                    confidence=span.confidence,
                )
            )

    all_entities = sorted(
        [*accepted_entities, *llm_entities],
        key=lambda e: (e.start, -(e.end - e.start), e.kind),
    )

    # Single-pass redaction over original text preserving exact non-overlapping spans
    parts: list[str] = []
    cursor = 0
    for entity in all_entities:
        if entity.start < cursor:
            continue
        parts.append(text[cursor : entity.start])
        parts.append(f"[REDACTED:{entity.kind}]")
        cursor = entity.end
    parts.append(text[cursor:])

    return RedactionResult(
        redacted_text="".join(parts),
        entities=all_entities,
        deterministic_count=len(accepted_entities),
        llm_count=len(llm_entities),
        language=norm_lang,
    )


async def aredact_document(
    text: str,
    *,
    language: str,
    llm_client: LlmClient,
    tenant_id: str,
    task: str = "extract",
    model_id: str | None = None,
    min_confidence: float = 0.5,
) -> RedactionResult:
    """Async wrapper around `redact_document` for async document/voice pipelines."""
    return await asyncio.to_thread(
        redact_document,
        text,
        language=language,
        llm_client=llm_client,
        tenant_id=tenant_id,
        task=task,
        model_id=model_id,
        min_confidence=min_confidence,
    )
