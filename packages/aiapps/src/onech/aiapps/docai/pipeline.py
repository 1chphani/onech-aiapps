"""Document AI extraction, OCR routing, safe ZIP preprocessing, and set consolidation (`M7-DOCAI`)."""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.config.models import Money
from onech.aiapps.errors import ConfigError, ExitCode, PolicyViolationError
from onech.aiapps.llm.client import LlmClient

__all__ = [
    "TEXTRACT_LANGUAGES",
    "VISION_LLM_LANGUAGES",
    "ConsolidatedDocumentSet",
    "ExtractedField",
    "ExtractionResult",
    "LineItem",
    "ModelRef",
    "ValidationRuleResult",
    "consolidate_set",
    "evaluate_route",
    "extract_document",
    "parse_csv_rows",
    "preprocess_zip",
    "select_ocr_engine",
    "to_template_xlsx",
    "validate_line_item_totals",
]

# Per docs/verified-facts.md (AWS docs verified 22 Nov 2026):
# Textract has NO support for Thai, Vietnamese, Malay, Indonesian, or Tagalog,
# and handwriting is English-only -> route ASEAN languages & handwriting to vision_llm.
VISION_LLM_LANGUAGES: frozenset[str] = frozenset({"th", "vi", "ms", "id", "tl"})
TEXTRACT_LANGUAGES: frozenset[str] = frozenset({"en", "fr", "de", "it", "pt", "es"})

_ZIP_READ_CHUNK_BYTES = 65_536
_SYMLINK_MODE_MASK = 0o170000
_SYMLINK_MODE_VALUE = 0o120000


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExtractedField(_StrictModel):
    """Single extracted field with confidence score, page reference, and optional bounding box."""

    value: Any
    confidence: float = Field(ge=0.0, le=1.0)
    page: int = Field(ge=1)
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)


class LineItem(_StrictModel):
    """Structured line item using integer minor-unit `Money`."""

    description: str = Field(min_length=1)
    qty: int | float = Field(gt=0)
    unit_price: Money


class ValidationRuleResult(_StrictModel):
    """Outcome of a single deterministic or semantic extraction validation rule."""

    rule: str = Field(min_length=1)
    passed: bool
    detail: str | None = None


class ModelRef(_StrictModel):
    """Model and prompt version reference that produced an extraction."""

    id: str = Field(min_length=1)
    prompt: str = Field(min_length=1)


class ExtractionResult(_StrictModel):
    """Canonical `docai` contract (`docs/spec.md` §Stage 4) shared with `hitl` and ERP adapters."""

    document_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    set_id: str | None = None
    type: str = Field(min_length=1)
    type_confidence: float = Field(ge=0.0, le=1.0)
    engine: Literal["textract", "vision_llm"]
    pages: list[int] = Field(min_length=1)
    fields: dict[str, ExtractedField] = Field(default_factory=dict[str, ExtractedField])
    line_items: list[LineItem] = Field(default_factory=list[LineItem])
    validation: list[ValidationRuleResult] = Field(default_factory=list[ValidationRuleResult])
    route: Literal["auto", "review"]
    model: ModelRef


class ConsolidatedDocumentSet(_StrictModel):
    """Merged multi-document extraction set ready for downstream reconciliation or HITL review."""

    set_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    document_ids: list[str] = Field(min_length=1)
    engines: list[Literal["textract", "vision_llm"]] = Field(min_length=1)
    fields: dict[str, ExtractedField] = Field(default_factory=dict[str, ExtractedField])
    line_items: list[LineItem] = Field(default_factory=list[LineItem])
    validation: list[ValidationRuleResult] = Field(default_factory=list[ValidationRuleResult])
    route: Literal["auto", "review"]


class _LlmDocumentPayload(_StrictModel):
    type: str = Field(min_length=1)
    type_confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    fields: dict[str, ExtractedField] = Field(default_factory=dict[str, ExtractedField])
    line_items: list[LineItem] = Field(default_factory=list[LineItem])


def select_ocr_engine(
    language: str,
    *,
    handwriting: bool = False,
) -> Literal["textract", "vision_llm"]:
    """Route OCR engine per `docs/verified-facts.md`.

    - `th`, `vi`, `ms`, `id`, `tl` -> `"vision_llm"`
    - `handwriting=True` -> `"vision_llm"`
    - `en` (non-handwriting) and Textract-supported European languages -> `"textract"`
    """
    if handwriting:
        return "vision_llm"
    lang = language.strip().lower().split("-")[0].split("_")[0]
    if lang in VISION_LLM_LANGUAGES:
        return "vision_llm"
    if lang in TEXTRACT_LANGUAGES:
        return "textract"
    return "vision_llm"


def _validate_zip_member_path(raw_name: str) -> str:
    if not raw_name or "\x00" in raw_name:
        raise PolicyViolationError(
            f"ZIP archive contains an invalid member name: {raw_name!r}.",
            code="ONECH_DOCAI_ZIP_SLIP",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Provide a ZIP archive with safe relative paths only.",
            doc_path="docs/spec.md",
        )
    if raw_name.startswith(("/", "\\")):
        raise PolicyViolationError(
            f"ZIP archive member {raw_name!r} uses an absolute path (zip-slip rejected).",
            code="ONECH_DOCAI_ZIP_SLIP",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Repackage the ZIP archive using relative paths inside the archive root.",
            doc_path="docs/spec.md",
        )
    normalized = raw_name.replace("\\", "/")
    posix = PurePosixPath(normalized)
    if posix.is_absolute() or any(part == ".." for part in posix.parts):
        raise PolicyViolationError(
            f"ZIP archive member {raw_name!r} attempts path traversal (zip-slip rejected).",
            code="ONECH_DOCAI_ZIP_SLIP",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Remove '..' traversal segments from ZIP archive entries.",
            doc_path="docs/spec.md",
        )
    # Reject Windows drive-letter prefixes such as C:foo.pdf
    if len(posix.parts) > 0 and ":" in posix.parts[0]:
        raise PolicyViolationError(
            f"ZIP archive member {raw_name!r} contains a drive prefix (zip-slip rejected).",
            code="ONECH_DOCAI_ZIP_SLIP",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Repackage the ZIP archive using clean relative paths.",
            doc_path="docs/spec.md",
        )
    return posix.as_posix()


def preprocess_zip(
    zip_bytes: bytes,
    *,
    max_files: int = 100,
    max_total_bytes: int = 50_000_000,
) -> dict[str, bytes]:
    """Safely extract a ZIP bundle in memory, rejecting zip-slip and zip-bomb payloads."""
    if max_files < 1 or max_total_bytes < 1:
        raise ConfigError(
            "max_files and max_total_bytes must be positive integers.",
            code="ONECH_DOCAI_ZIP_LIMITS_INVALID",
        )

    try:
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise PolicyViolationError(
            f"Invalid or corrupted ZIP archive: {exc}",
            code="ONECH_DOCAI_ZIP_INVALID",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Upload a valid ZIP archive.",
            doc_path="docs/spec.md",
        ) from exc

    extracted: dict[str, bytes] = {}
    total_bytes = 0
    file_count = 0

    with archive as zf:
        for info in zf.infolist():
            clean_name = _validate_zip_member_path(info.filename)

            unix_mode = (info.external_attr >> 16) & _SYMLINK_MODE_MASK
            if unix_mode == _SYMLINK_MODE_VALUE:
                raise PolicyViolationError(
                    f"ZIP archive member {info.filename!r} is a symbolic link (rejected).",
                    code="ONECH_DOCAI_ZIP_SLIP",
                    exit_code=ExitCode.POLICY_CONFLICT,
                    remediation="Remove symbolic links from uploaded ZIP bundles.",
                    doc_path="docs/spec.md",
                )

            if info.is_dir():
                continue

            file_count += 1
            if file_count > max_files:
                raise PolicyViolationError(
                    f"ZIP archive exceeds max_files limit ({file_count} > {max_files}).",
                    code="ONECH_DOCAI_ZIP_BOMB",
                    exit_code=ExitCode.POLICY_CONFLICT,
                    remediation="Split the archive into smaller batches within max_files.",
                    doc_path="docs/spec.md",
                )

            if info.file_size < 0 or total_bytes + info.file_size > max_total_bytes:
                raise PolicyViolationError(
                    f"ZIP archive uncompressed size exceeds max_total_bytes ({max_total_bytes}).",
                    code="ONECH_DOCAI_ZIP_BOMB",
                    exit_code=ExitCode.POLICY_CONFLICT,
                    remediation="Reduce uncompressed archive size below max_total_bytes.",
                    doc_path="docs/spec.md",
                )

            buf = bytearray()
            with zf.open(info, "r") as member_fp:
                while True:
                    chunk = member_fp.read(_ZIP_READ_CHUNK_BYTES)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_total_bytes:
                        raise PolicyViolationError(
                            f"ZIP archive expanded size exceeded max_total_bytes ({max_total_bytes}).",
                            code="ONECH_DOCAI_ZIP_BOMB",
                            exit_code=ExitCode.POLICY_CONFLICT,
                            remediation="Reduce uncompressed archive size below max_total_bytes.",
                            doc_path="docs/spec.md",
                        )
                    buf.extend(chunk)

            extracted[clean_name] = bytes(buf)

    return extracted


def evaluate_route(
    fields: Mapping[str, ExtractedField],
    validations: Sequence[ValidationRuleResult],
    *,
    field_threshold: float = 0.9,
) -> Literal["auto", "review"]:
    """Return `'auto'` iff every field meets `field_threshold` and every validation passed."""
    all_fields_ok = all(field.confidence >= field_threshold for field in fields.values())
    all_validations_ok = all(rule.passed for rule in validations)
    return "auto" if (all_fields_ok and all_validations_ok) else "review"


def validate_line_item_totals(
    fields: Mapping[str, ExtractedField],
    line_items: Sequence[LineItem],
    *,
    total_field: str = "total",
) -> ValidationRuleResult:
    """Verify that `fields[total_field]` (`Money`) equals the sum of `line_items` in minor units."""
    if total_field not in fields or not isinstance(fields[total_field].value, Money):
        return ValidationRuleResult(
            rule="total_equals_sum_of_lines",
            passed=False,
            detail=f"Missing Money field {total_field!r}.",
        )
    expected_total: Money = fields[total_field].value
    currencies = {item.unit_price.currency for item in line_items}
    if currencies and currencies != {expected_total.currency}:
        return ValidationRuleResult(
            rule="total_equals_sum_of_lines",
            passed=False,
            detail=f"Currency mismatch between total ({expected_total.currency}) and line items ({sorted(currencies)}).",
        )
    computed_minor = sum(round(item.qty * item.unit_price.minor) for item in line_items)
    passed = computed_minor == expected_total.minor
    detail = (
        None
        if passed
        else f"Expected {expected_total.minor} {expected_total.currency}, got {computed_minor}."
    )
    return ValidationRuleResult(rule="total_equals_sum_of_lines", passed=passed, detail=detail)


def extract_document(
    text: str,
    *,
    document_id: str,
    tenant_id: str,
    doc_type: str = "invoice",
    language: str = "en",
    handwriting: bool = False,
    set_id: str | None = None,
    pages: Sequence[int] = (1,),
    llm_client: LlmClient | None = None,
    prompt_ref: str = "extract-document@1",
    field_threshold: float = 0.9,
    validations: Sequence[ValidationRuleResult] = (),
    fields: Mapping[str, ExtractedField] | None = None,
    line_items: Sequence[LineItem] = (),
    type_confidence: float = 1.0,
    model_id: str | None = None,
) -> ExtractionResult:
    """Run document extraction and confidence-gated routing (`auto` vs `review`)."""
    engine = select_ocr_engine(language, handwriting=handwriting)

    resolved_type = doc_type
    resolved_type_conf = type_confidence
    resolved_fields: dict[str, ExtractedField]
    resolved_items: list[LineItem]
    resolved_model_id: str

    if llm_client is not None and fields is None:
        llm_res = llm_client.extract(
            text,
            _LlmDocumentPayload,
            tenant_id=tenant_id,
            task="extract",
            model_id=model_id,
            instructions=(
                f"Extract document type, fields (with confidence and page), and line_items "
                f"from this {language} document using minor-unit integer Money values."
            ),
        )
        payload = llm_res.data
        resolved_type = payload.type
        resolved_type_conf = payload.type_confidence
        resolved_fields = dict(payload.fields)
        resolved_items = list(payload.line_items)
        resolved_model_id = llm_res.response.model_id
    else:
        resolved_fields = dict(fields) if fields is not None else {}
        resolved_items = list(line_items)
        resolved_model_id = model_id or (
            "aws.textract" if engine == "textract" else "anthropic.claude-sonnet-5"
        )

    resolved_validations = list(validations)
    route = evaluate_route(
        resolved_fields,
        resolved_validations,
        field_threshold=field_threshold,
    )

    return ExtractionResult(
        document_id=document_id,
        tenant_id=tenant_id,
        set_id=set_id,
        type=resolved_type,
        type_confidence=resolved_type_conf,
        engine=engine,
        pages=list(pages),
        fields=resolved_fields,
        line_items=resolved_items,
        validation=resolved_validations,
        route=route,
        model=ModelRef(id=resolved_model_id, prompt=prompt_ref),
    )


def consolidate_set(
    results: Sequence[ExtractionResult],
    *,
    field_threshold: float = 0.9,
) -> ConsolidatedDocumentSet:
    """Merge multiple `ExtractionResult` items belonging to the same tenant into a document set."""
    if not results:
        raise ConfigError(
            "consolidate_set() requires at least one ExtractionResult.",
            code="ONECH_DOCAI_EMPTY_SET",
            remediation="Pass a non-empty sequence of ExtractionResult objects.",
        )

    tenant_ids = {r.tenant_id for r in results}
    if len(tenant_ids) != 1:
        raise PolicyViolationError(
            f"Cannot consolidate documents across multiple tenants: {sorted(tenant_ids)}.",
            code="ONECH_DOCAI_TENANT_MISMATCH",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Group ExtractionResult records strictly by tenant_id before consolidation.",
            doc_path="decisions/0001-pooled-control-plane-default.md",
        )

    tenant_id = results[0].tenant_id
    set_id = next((r.set_id for r in results if r.set_id), f"set_{results[0].document_id}")

    merged_fields: dict[str, ExtractedField] = {}
    merged_items: list[LineItem] = []
    merged_validations: list[ValidationRuleResult] = []
    document_ids: list[str] = []
    engines: list[Literal["textract", "vision_llm"]] = []

    for res in results:
        document_ids.append(res.document_id)
        if res.engine not in engines:
            engines.append(res.engine)
        for key, field_val in res.fields.items():
            existing = merged_fields.get(key)
            if existing is None or field_val.confidence > existing.confidence:
                merged_fields[key] = field_val
        merged_items.extend(res.line_items)
        merged_validations.extend(res.validation)

    computed_route = evaluate_route(
        merged_fields,
        merged_validations,
        field_threshold=field_threshold,
    )
    if any(r.route == "review" for r in results):
        computed_route = "review"

    return ConsolidatedDocumentSet(
        set_id=set_id,
        tenant_id=tenant_id,
        document_ids=document_ids,
        engines=engines,
        fields=merged_fields,
        line_items=merged_items,
        validation=merged_validations,
        route=computed_route,
    )


def parse_csv_rows(csv_text: str) -> list[dict[str, str]]:
    """Parse CSV text into a list of stripped header -> value dictionaries."""
    if not csv_text.strip():
        return []
    reader = csv.DictReader(io.StringIO(csv_text))
    rows: list[dict[str, str]] = []
    for raw_row in reader:
        cleaned: dict[str, str] = {}
        for k, v in raw_row.items():
            if k is None:
                continue
            cleaned[k.strip()] = (v or "").strip()
        if any(cleaned.values()):
            rows.append(cleaned)
    return rows


def to_template_xlsx(
    results: Sequence[ExtractionResult],
    output_path: Path | str,
    *,
    sheet_name: str = "Extractions",
) -> Path:
    """Export `ExtractionResult` rows to an `.xlsx` workbook via lazy `openpyxl` import.

    Keeps `[excel]` strictly optional so core Lambda runtime stays thin.
    """
    try:
        import openpyxl  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ConfigError(
            "openpyxl is required for Excel export but is not installed.",
            code="ONECH_EXCEL_EXTRA_MISSING",
            remediation="Install the optional extra: uv add 'onech-aiapps[excel]'.",
            doc_path="docs/spec.md",
        ) from exc

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    field_names = sorted({name for res in results for name in res.fields})
    headers = ["document_id", "tenant_id", "set_id", "type", "engine", "route", *field_names]

    openpyxl_any: Any = openpyxl
    wb = openpyxl_any.Workbook()
    ws = wb.active
    ws.title = sheet_name
    ws.append(headers)

    for res in results:
        row: list[Any] = [
            res.document_id,
            res.tenant_id,
            res.set_id or "",
            res.type,
            res.engine,
            res.route,
        ]
        for fname in field_names:
            f = res.fields.get(fname)
            if f is None:
                row.append("")
            elif isinstance(f.value, Money):
                row.append(f"{f.value.to_major()} {f.value.currency}")
            else:
                row.append(f.value)
        ws.append(row)

    wb.save(str(target))
    return target
