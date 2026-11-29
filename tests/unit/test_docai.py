"""Unit tests for `onech.aiapps.docai` (`M7-DOCAI`)."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

import pytest

from onech.aiapps.config.models import LlmConfig, LlmModelSpec, LlmQuota, Money
from onech.aiapps.docai import (
    ExtractedField,
    ExtractionResult,
    LineItem,
    ModelRef,
    ValidationRuleResult,
    consolidate_set,
    evaluate_route,
    extract_document,
    parse_csv_rows,
    preprocess_zip,
    select_ocr_engine,
    validate_line_item_totals,
)
from onech.aiapps.errors import ExitCode, PolicyViolationError
from onech.aiapps.llm import LlmClient


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize(
    ("language", "handwriting", "expected_engine"),
    [
        ("en", False, "textract"),
        ("en-SG", False, "textract"),
        ("en", True, "vision_llm"),
        ("th", False, "vision_llm"),
        ("th-TH", False, "vision_llm"),
        ("vi", False, "vision_llm"),
        ("ms", False, "vision_llm"),
        ("id", False, "vision_llm"),
        ("tl", False, "vision_llm"),
        ("tl", True, "vision_llm"),
    ],
)
def test_select_ocr_engine_six_languages_and_handwriting(
    language: str,
    handwriting: bool,
    expected_engine: str,
) -> None:
    assert select_ocr_engine(language, handwriting=handwriting) == expected_engine


def test_preprocess_zip_valid_bundle() -> None:
    payload = _make_zip(
        {
            "invoices/inv_01.pdf": b"%PDF-1.7 invoice 1",
            "invoices/inv_02.pdf": b"%PDF-1.7 invoice 2",
        }
    )
    files = preprocess_zip(payload)
    assert sorted(files.keys()) == ["invoices/inv_01.pdf", "invoices/inv_02.pdf"]
    assert files["invoices/inv_01.pdf"] == b"%PDF-1.7 invoice 1"


@pytest.mark.parametrize(
    "bad_path",
    [
        "../escape.pdf",
        "nested/../../etc/passwd",
        "/etc/shadow",
        "\\windows\\system32\\cmd.exe",
        "C:evil.pdf",
    ],
)
def test_preprocess_zip_rejects_zip_slip(bad_path: str) -> None:
    payload = _make_zip({bad_path: b"malicious"})
    with pytest.raises(PolicyViolationError) as exc_info:
        preprocess_zip(payload)
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert int(exc_info.value.exit_code) == 10
    assert exc_info.value.code == "ONECH_DOCAI_ZIP_SLIP"


def test_preprocess_zip_rejects_zip_bomb_total_bytes() -> None:
    # Highly compressible 100 KB payload against a 10 KB limit
    payload = _make_zip({"bomb.txt": b"A" * 100_000})
    with pytest.raises(PolicyViolationError) as exc_info:
        preprocess_zip(payload, max_files=10, max_total_bytes=10_000)
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert int(exc_info.value.exit_code) == 10
    assert exc_info.value.code == "ONECH_DOCAI_ZIP_BOMB"


def test_preprocess_zip_rejects_zip_bomb_file_count() -> None:
    payload = _make_zip({f"doc_{i}.txt": b"ok" for i in range(6)})
    with pytest.raises(PolicyViolationError) as exc_info:
        preprocess_zip(payload, max_files=5, max_total_bytes=100_000)
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert int(exc_info.value.exit_code) == 10
    assert exc_info.value.code == "ONECH_DOCAI_ZIP_BOMB"


def test_extraction_result_auto_vs_review_with_money_minor_units() -> None:
    items = [
        LineItem(
            description="Cloud Support", qty=4, unit_price=Money(minor=321_000, currency="SGD")
        )
    ]
    high_conf_fields = {
        "invoice_number": ExtractedField(
            value="INV-20931",
            confidence=0.99,
            page=1,
            bbox=[0.61, 0.08, 0.83, 0.11],
        ),
        "total": ExtractedField(
            value=Money(minor=1_284_000, currency="SGD"),
            confidence=0.96,
            page=2,
        ),
    }
    total_rule = validate_line_item_totals(high_conf_fields, items)
    assert total_rule.passed is True

    auto_res = extract_document(
        "Invoice INV-20931",
        document_id="doc_01",
        tenant_id="t_acme_sg",
        set_id="set_01",
        language="en",
        pages=[1, 2],
        fields=high_conf_fields,
        line_items=items,
        validations=[total_rule],
        field_threshold=0.9,
    )
    assert auto_res.engine == "textract"
    assert auto_res.route == "auto"

    # Low-confidence total triggers review even when validations pass
    low_conf_fields = {
        **high_conf_fields,
        "total": ExtractedField(
            value=Money(minor=1_284_000, currency="SGD"),
            confidence=0.87,
            page=2,
        ),
    }
    review_res = extract_document(
        "Invoice INV-20931",
        document_id="doc_02",
        tenant_id="t_acme_sg",
        set_id="set_01",
        language="th",
        pages=[1, 2],
        fields=low_conf_fields,
        line_items=items,
        validations=[total_rule],
        field_threshold=0.9,
    )
    assert review_res.engine == "vision_llm"
    assert review_res.route == "review"

    # Failed validation rule triggers review even when all fields are high confidence
    assert (
        evaluate_route(
            high_conf_fields,
            [ValidationRuleResult(rule="po_match", passed=False, detail="PO not found")],
            field_threshold=0.9,
        )
        == "review"
    )


def test_extract_document_with_mock_llm_client() -> None:
    class FakeRuntime:
        def converse(self, **kwargs: Any) -> dict[str, Any]:
            payload = {
                "type": "invoice",
                "type_confidence": 0.98,
                "fields": {
                    "invoice_number": {"value": "INV-TH-01", "confidence": 0.97, "page": 1},
                },
                "line_items": [
                    {
                        "description": "Consulting",
                        "qty": 2,
                        "unit_price": {"minor": 500_000, "currency": "IDR"},
                    }
                ],
            }
            return {
                "output": {
                    "message": {"role": "assistant", "content": [{"text": json.dumps(payload)}]}
                },
                "stopReason": "end_turn",
                "usage": {"inputTokens": 300, "outputTokens": 120, "totalTokens": 420},
            }

    cfg = LlmConfig(
        inference="in_region",
        sensitive="in_region",
        models={"extract": LlmModelSpec(id="anthropic.claude-sonnet-5")},
        quota=LlmQuota(enforce="server", tag="tenant_id"),
    )
    client = LlmClient(llm_config=cfg, bedrock_runtime_client=FakeRuntime())

    res = extract_document(
        "Faktur pajak INV-TH-01",
        document_id="doc_id_01",
        tenant_id="t_id_01",
        language="id",
        llm_client=client,
    )
    assert res.engine == "vision_llm"
    assert res.route == "auto"
    assert res.fields["invoice_number"].value == "INV-TH-01"
    assert res.line_items[0].unit_price == Money(minor=500_000, currency="IDR")
    assert res.line_items[0].unit_price.decimals == 0


def test_consolidate_set_merges_fields_and_blocks_cross_tenant() -> None:
    doc_a = ExtractionResult(
        document_id="doc_a",
        tenant_id="t_acme",
        set_id="set_100",
        type="invoice",
        type_confidence=0.99,
        engine="textract",
        pages=[1],
        fields={
            "po_number": ExtractedField(value="PO-88", confidence=0.92, page=1),
            "vendor": ExtractedField(value="Acme", confidence=0.95, page=1),
        },
        line_items=[
            LineItem(description="Item A", qty=1, unit_price=Money(minor=10_000, currency="SGD"))
        ],
        validation=[ValidationRuleResult(rule="po_present", passed=True)],
        route="auto",
        model=ModelRef(id="aws.textract", prompt="extract@1"),
    )
    doc_b = ExtractionResult(
        document_id="doc_b",
        tenant_id="t_acme",
        set_id="set_100",
        type="delivery_order",
        type_confidence=0.95,
        engine="vision_llm",
        pages=[1],
        fields={
            "po_number": ExtractedField(value="PO-88", confidence=0.99, page=1),
            "delivery_date": ExtractedField(value="2026-11-28", confidence=0.94, page=1),
        },
        line_items=[
            LineItem(description="Item B", qty=2, unit_price=Money(minor=5_000, currency="SGD"))
        ],
        validation=[ValidationRuleResult(rule="date_valid", passed=True)],
        route="auto",
        model=ModelRef(id="anthropic.claude-sonnet-5", prompt="extract@1"),
    )

    consolidated = consolidate_set([doc_a, doc_b])
    assert consolidated.set_id == "set_100"
    assert consolidated.document_ids == ["doc_a", "doc_b"]
    assert consolidated.engines == ["textract", "vision_llm"]
    assert consolidated.fields["po_number"].confidence == 0.99
    assert "delivery_date" in consolidated.fields
    assert len(consolidated.line_items) == 2
    assert consolidated.route == "auto"

    # Cross-tenant consolidation MUST fail with PolicyViolationError (exit 10)
    doc_other_tenant = doc_b.model_copy(update={"tenant_id": "t_other"})
    with pytest.raises(PolicyViolationError) as exc_info:
        consolidate_set([doc_a, doc_other_tenant])
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT


def test_parse_csv_rows() -> None:
    csv_text = " invoice_no , amount , currency \nINV-1, 120.50, SGD\n\nINV-2, 500000, IDR\n"
    rows = parse_csv_rows(csv_text)
    assert rows == [
        {"invoice_no": "INV-1", "amount": "120.50", "currency": "SGD"},
        {"invoice_no": "INV-2", "amount": "500000", "currency": "IDR"},
    ]
