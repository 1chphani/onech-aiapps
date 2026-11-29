"""Unit tests for `onech.aiapps.ontology` (`P3-ONTOLOGY`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from onech.aiapps.errors import ConfigError, ExitCode, OnechError, PolicyViolationError
from onech.aiapps.ontology import (
    OntologyDocument,
    OntologyMetric,
    OntologyStore,
    OntologyTerm,
)


def _sample_ontology_dict() -> dict[str, Any]:
    return {
        "version": "1.0",
        "namespace": "acme.finance",
        "terms": [
            {
                "canonical": "Gross Margin",
                "domain": "finance",
                "definition": "Revenue minus cost of goods sold divided by revenue.",
                "synonyms": ["GM", "Gross Profit Margin"],
                "entity": "invoice",
            },
            {
                "canonical": "Days Sales Outstanding",
                "domain": "finance",
                "definition": "Average days to collect receivables after a sale.",
                "synonyms": ["DSO"],
                "entity": "receivable",
            },
            {
                "canonical": "Purchase Order",
                "domain": "procurement",
                "definition": "Buyer-issued commercial authorization to purchase goods.",
                "synonyms": ["PO"],
                "entity": "purchase_order",
            },
        ],
        "metrics": [
            {
                "name": "monthly_revenue",
                "domain": "finance",
                "description": "Total invoiced revenue per tenant.",
                "sql": "SELECT SUM(amount) AS total FROM invoices WHERE tenant_id = :tenant_id",
                "unit": "USD",
            }
        ],
    }


def test_ontology_load_dict_yaml_json_and_deterministic_hash(tmp_path: Path) -> None:
    """Loading from dict, YAML, and JSON yields identical deterministic SHA-256 schema_hash."""
    raw = _sample_ontology_dict()
    yaml_path = tmp_path / "ontology.yaml"
    json_path = tmp_path / "ontology.json"
    yaml_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    json_path.write_text(json.dumps(raw), encoding="utf-8")

    store_dict = OntologyStore.load(raw)
    store_yaml = OntologyStore.load(yaml_path)
    store_json = OntologyStore.load(json_path)

    assert store_dict.schema_hash.startswith("sha256:")
    assert len(store_dict.schema_hash) == 7 + 64
    assert store_dict.schema_hash == store_yaml.schema_hash == store_json.schema_hash
    assert isinstance(store_dict.document, OntologyDocument)


def test_ontology_extra_forbid_rejects_unknown_fields() -> None:
    """Pydantic v2 extra='forbid' rejects unknown fields on OntologyDocument/Term/Metric."""
    raw = _sample_ontology_dict()
    raw["unexpected_key"] = "forbidden"
    with pytest.raises(ConfigError) as exc_info:
        OntologyStore.load(raw)
    assert exc_info.value.code == "ONECH_ONTOLOGY_INVALID"


def test_ontology_verify_drift_matches_and_rejects_mismatch() -> None:
    """verify_drift succeeds on exact hash and raises PolicyViolationError (exit 10) on drift."""
    store = OntologyStore.load(_sample_ontology_dict())
    expected = store.schema_hash
    assert store.verify_drift(expected) == expected
    assert store.verify_drift(expected.removeprefix("sha256:")) == expected

    with pytest.raises(PolicyViolationError) as exc_info:
        store.verify_drift("sha256:" + "0" * 64)
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_ONTOLOGY_DRIFT_DETECTED"


def test_ontology_resolve_term_canonical_and_synonyms() -> None:
    """resolve_term matches canonical names and synonyms case-insensitively."""
    store = OntologyStore.load(_sample_ontology_dict())

    by_canonical = store.resolve_term("gross margin")
    assert isinstance(by_canonical, OntologyTerm)
    assert by_canonical.canonical == "Gross Margin"

    by_synonym = store.resolve_term("  dso ")
    assert by_synonym is not None
    assert by_synonym.canonical == "Days Sales Outstanding"

    assert store.resolve_term("nonexistent") is None
    assert store.resolve_term("   ") is None


def test_ontology_metric_validates_readonly_tenant_sql() -> None:
    """metric() returns validated read-only SQL and rejects mutating or untenant-scoped SQL."""
    store = OntologyStore.load(_sample_ontology_dict())
    metric = store.metric("MONTHLY_REVENUE")
    assert isinstance(metric, OntologyMetric)
    assert ":tenant_id" in metric.sql

    with pytest.raises(OnechError) as not_found:
        store.metric("unknown_metric")
    assert not_found.value.exit_code == ExitCode.NOT_FOUND

    bad_mutation = _sample_ontology_dict()
    bad_mutation["metrics"][0]["sql"] = "DELETE FROM invoices WHERE tenant_id = :tenant_id"
    with pytest.raises(PolicyViolationError) as exc_mut:
        OntologyStore.load(bad_mutation)
    assert exc_mut.value.exit_code == ExitCode.POLICY_CONFLICT

    bad_no_tenant = _sample_ontology_dict()
    bad_no_tenant["metrics"][0]["sql"] = "SELECT SUM(amount) FROM invoices"
    with pytest.raises(PolicyViolationError) as exc_tenant:
        OntologyStore.load(bad_no_tenant)
    assert exc_tenant.value.exit_code == ExitCode.POLICY_CONFLICT


def test_ontology_kb_filter_enforces_tenant_id() -> None:
    """kb_filter always enforces non-empty tenant_id ACL filter and supports domain/entity."""
    store = OntologyStore.load(_sample_ontology_dict())

    assert store.kb_filter("tenant-a") == {"tenant_id": "tenant-a"}
    assert store.kb_filter("tenant-a", domain="finance", entity="invoice") == {
        "tenant_id": "tenant-a",
        "domain": "finance",
        "entity": "invoice",
    }

    for bad_tenant in ("", "   "):
        with pytest.raises(PolicyViolationError) as exc_info:
            store.kb_filter(bad_tenant)
        assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
        assert exc_info.value.code == "ONECH_ONTOLOGY_TENANT_REQUIRED"


def test_ontology_context_for_is_deterministic_and_respects_max_terms() -> None:
    """context_for returns sorted, deterministic prompt context and respects max_terms."""
    store = OntologyStore.load(_sample_ontology_dict())

    ctx_full = store.context_for("finance", max_terms=20)
    assert ctx_full["namespace"] == "acme.finance"
    assert ctx_full["schema_hash"] == store.schema_hash
    assert [t["canonical"] for t in ctx_full["terms"]] == [
        "Days Sales Outstanding",
        "Gross Margin",
    ]
    assert [m["name"] for m in ctx_full["metrics"]] == ["monthly_revenue"]
    assert ctx_full["truncated"] is False

    ctx_limited = store.context_for("finance", max_terms=1)
    assert len(ctx_limited["terms"]) == 1
    assert ctx_limited["terms"][0]["canonical"] == "Days Sales Outstanding"
    assert ctx_limited["truncated"] is True
