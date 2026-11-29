"""Unit tests for `onech.aiapps.reconcile`."""

from __future__ import annotations

import pytest

from onech.aiapps.errors import ConfigError
from onech.aiapps.reconcile import MatchResult, Reconciler, ReconcileRecord


def test_reconciler_exact_match_within_numeric_tolerance() -> None:
    """Exact comparator matches case-insensitive strings and numbers within configured tolerance."""
    reconciler = Reconciler(numeric_tolerance=0.05)
    left = ReconcileRecord(
        source="erp",
        record_id="erp-1",
        fields={"invoice_number": "INV-1001", "vendor": "Acme Pte Ltd"},
        amount=1000.00,
        currency="sgd",
    )
    right = ReconcileRecord(
        source="bank",
        record_id="bank-1",
        fields={"invoice_number": "inv-1001", "vendor": "  ACME PTE LTD  "},
        amount=1000.04,
        currency="SGD",
    )

    result = reconciler.compare(left, right, key_fields=("invoice_number",))
    assert result.matched is True
    assert result.score == 1.0
    assert result.method == "exact"
    assert result.discrepancies == []


def test_reconciler_exact_mismatch_reports_discrepancies() -> None:
    """Exact comparator reports field discrepancies and numeric deltas when outside tolerance."""
    reconciler = Reconciler(numeric_tolerance=0.01)
    left = ReconcileRecord(
        source="erp",
        record_id="erp-2",
        fields={"invoice_number": "INV-2002"},
        amount=500.00,
        currency="SGD",
    )
    right = ReconcileRecord(
        source="bank",
        record_id="bank-2",
        fields={"invoice_number": "INV-2002"},
        amount=495.00,
        currency="SGD",
    )

    result = reconciler.compare(left, right, key_fields=("invoice_number",))
    assert result.matched is False
    assert result.method == "exact"
    assert len(result.discrepancies) == 1
    assert result.discrepancies[0]["field"] == "amount"
    assert result.discrepancies[0]["delta"] == 5.0


def test_reconciler_semantic_comparator_fallback() -> None:
    """Optional offline-mockable semantic comparator runs when exact match fails."""
    calls: list[tuple[str, str]] = []

    def _mock_bedrock_semantic(left: ReconcileRecord, right: ReconcileRecord) -> MatchResult:
        calls.append((left.record_id, right.record_id))
        if left.amount == right.amount:
            return MatchResult(matched=True, score=0.93, method="semantic", discrepancies=[])
        return MatchResult(matched=False, score=0.40, method="semantic", discrepancies=[])

    reconciler = Reconciler(
        numeric_tolerance=0.01,
        semantic_comparator=_mock_bedrock_semantic,
        semantic_threshold=0.85,
    )
    left = ReconcileRecord(
        source="erp",
        record_id="erp-3",
        fields={"invoice_number": "INV-3003", "vendor": "Acme Singapore Pte. Ltd."},
        amount=250.0,
        currency="SGD",
    )
    right = ReconcileRecord(
        source="statement",
        record_id="stmt-3",
        fields={"invoice_number": "INV-3003", "vendor": "ACME SG"},
        amount=250.0,
        currency="SGD",
    )

    result = reconciler.compare(left, right, key_fields=("invoice_number",))
    assert calls == [("erp-3", "stmt-3")]
    assert result.matched is True
    assert result.method == "semantic"
    assert result.score == 0.93


def test_consolidate_n_way_three_sources_deterministic() -> None:
    """consolidate_n_way deterministically produces matched_groups, unmatched_by_source, and discrepancies."""
    reconciler = Reconciler(numeric_tolerance=0.02)
    sources = {
        "po": [
            ReconcileRecord(
                source="po",
                record_id="po-1",
                fields={"ref": "REF-1"},
                amount=100.00,
                currency="SGD",
            ),
            ReconcileRecord(
                source="po",
                record_id="po-2",
                fields={"ref": "REF-2"},
                amount=200.00,
                currency="SGD",
            ),
            ReconcileRecord(
                source="po",
                record_id="po-only",
                fields={"ref": "REF-3"},
                amount=50.00,
                currency="SGD",
            ),
        ],
        "invoice": [
            ReconcileRecord(
                source="invoice",
                record_id="inv-1",
                fields={"ref": "REF-1"},
                amount=100.01,
                currency="SGD",
            ),
            ReconcileRecord(
                source="invoice",
                record_id="inv-2",
                fields={"ref": "REF-2"},
                amount=215.00,
                currency="SGD",
            ),
        ],
        "bank": [
            ReconcileRecord(
                source="bank",
                record_id="bnk-1",
                fields={"ref": "REF-1"},
                amount=100.00,
                currency="SGD",
            ),
            ReconcileRecord(
                source="bank",
                record_id="bnk-2",
                fields={"ref": "REF-2"},
                amount=200.00,
                currency="SGD",
            ),
            ReconcileRecord(
                source="bank",
                record_id="bnk-orphan",
                fields={"ref": "REF-99"},
                amount=999.00,
                currency="SGD",
            ),
        ],
    }

    report_a = reconciler.consolidate_n_way(sources, key_fields=("ref",))
    report_b = reconciler.consolidate_n_way(sources, key_fields=("ref",))
    assert report_a == report_b

    assert report_a["sources"] == ["bank", "invoice", "po"]
    assert report_a["summary"] == {
        "total_matched_groups": 1,
        "total_unmatched": 2,
        "total_discrepancies": 1,
    }
    assert report_a["matched_groups"][0]["key"] == {"ref": "ref-1"}
    assert report_a["matched_groups"][0]["method"] == "exact"
    assert len(report_a["discrepancies"]) == 1
    assert report_a["discrepancies"][0]["key"] == {"ref": "ref-2"}
    assert [r["record_id"] for r in report_a["unmatched_by_source"]["po"]] == ["po-only"]
    assert [r["record_id"] for r in report_a["unmatched_by_source"]["bank"]] == ["bnk-orphan"]
    assert report_a["unmatched_by_source"]["invoice"] == []


def test_consolidate_n_way_validation_errors() -> None:
    """consolidate_n_way rejects < 2 sources or empty key_fields."""
    reconciler = Reconciler()
    with pytest.raises(ConfigError):
        reconciler.consolidate_n_way({"only_one": []}, key_fields=("ref",))
    with pytest.raises(ConfigError):
        reconciler.consolidate_n_way({"a": [], "b": []}, key_fields=())
