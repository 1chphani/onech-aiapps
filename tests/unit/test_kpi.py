"""Unit tests for `onech.aiapps.kpi` (`M12-KPI`)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import pytest

from onech.aiapps.errors import ExitCode, OnechError, PolicyViolationError
from onech.aiapps.kpi import (
    KpiRegistry,
    emf_metric,
    emf_metric_json,
    validate_readonly_tenant_sql,
)


def test_register_accepts_select_and_with_cte_with_tenant_binding() -> None:
    registry = KpiRegistry()
    defn1 = registry.register(
        "docs_processed",
        "SELECT COUNT(*) AS value FROM doc_runs WHERE tenant_id = :tenant_id",
        unit="Count",
    )
    defn2 = registry.register(
        "avg_latency_ms",
        """
        WITH scoped AS (
            SELECT latency_ms FROM llm_calls WHERE tenant_id = :tenant_id
        )
        SELECT AVG(latency_ms) AS value FROM scoped;
        """,
        unit="Milliseconds",
    )

    assert defn1.name == "docs_processed"
    assert defn2.unit == "Milliseconds"
    assert [m.name for m in registry.list_metrics()] == ["avg_latency_ms", "docs_processed"]


@pytest.mark.parametrize(
    ("bad_sql", "expected_code"),
    [
        ("DELETE FROM doc_runs WHERE tenant_id = :tenant_id", "ONECH_KPI_SQL_NOT_READONLY"),
        (
            "UPDATE doc_runs SET status = 'ok' WHERE tenant_id = :tenant_id",
            "ONECH_KPI_SQL_NOT_READONLY",
        ),
        (
            "WITH x AS (DELETE FROM doc_runs WHERE tenant_id = :tenant_id RETURNING 1) SELECT * FROM x",
            "ONECH_KPI_SQL_MUTATION_FORBIDDEN",
        ),
        (
            "SELECT COUNT(*) FROM doc_runs WHERE tenant_id = :tenant_id; DROP TABLE doc_runs",
            "ONECH_KPI_SQL_MULTI_STATEMENT",
        ),
        (
            "SELECT COUNT(*) FROM doc_runs",
            "ONECH_KPI_SQL_MISSING_TENANT_BIND",
        ),
        ("", "ONECH_KPI_SQL_EMPTY"),
    ],
)
def test_register_rejects_unsafe_or_unscoped_sql(bad_sql: str, expected_code: str) -> None:
    registry = KpiRegistry()
    with pytest.raises(PolicyViolationError) as exc_info:
        registry.register("unsafe_metric", bad_sql)
    assert exc_info.value.code == expected_code
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT


def test_query_enforces_tenant_id_binding_and_extracts_scalar() -> None:
    registry = KpiRegistry()
    registry.register(
        "invoice_total",
        "SELECT SUM(amount) AS value FROM invoices WHERE tenant_id = :tenant_id AND currency = :currency",
        unit="Count",
    )

    seen_calls: list[tuple[str, dict[str, Any]]] = []

    def fake_executor(sql: str, params: Mapping[str, Any]) -> list[dict[str, Any]]:
        seen_calls.append((sql, dict(params)))
        return [{"value": 42.5}]

    # Even if caller passes a different tenant_id in extra params, explicit tenant_id wins.
    result = registry.query(
        "invoice_total",
        "tenant-sg-01",
        fake_executor,
        params={"currency": "SGD", "tenant_id": "spoofed-tenant"},
    )

    assert result.tenant_id == "tenant-sg-01"
    assert result.value == 42.5
    assert result.rows == [{"value": 42.5}]
    assert len(seen_calls) == 1
    assert seen_calls[0][1]["tenant_id"] == "tenant-sg-01"
    assert seen_calls[0][1]["currency"] == "SGD"


def test_query_rejects_empty_tenant_and_unknown_metric() -> None:
    registry = KpiRegistry()
    registry.register("m1", "SELECT 1 AS value FROM t WHERE tenant_id = :tenant_id")

    with pytest.raises(PolicyViolationError) as exc_info:
        registry.query("m1", "   ", lambda _sql, _p: [{"value": 1}])
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT

    with pytest.raises(OnechError) as missing_exc:
        registry.query("does_not_exist", "tenant-1", lambda _sql, _p: [])
    assert missing_exc.value.exit_code == ExitCode.NOT_FOUND


def test_validate_readonly_sql_allows_keywords_inside_string_literals() -> None:
    sql = "SELECT COUNT(*) AS value FROM events WHERE action = 'DELETE' AND tenant_id = :tenant_id"
    assert validate_readonly_tenant_sql(sql) == sql


def test_emf_metric_emits_valid_cloudwatch_emf_json() -> None:
    payload = emf_metric(
        "Onech/AiApps",
        "DocsProcessed",
        17,
        "tenant-my-02",
        unit="Count",
        dimensions={"Recipe": "doc-ai-erp"},
        timestamp_ms=1764400000000,
    )

    assert payload["TenantId"] == "tenant-my-02"
    assert payload["Recipe"] == "doc-ai-erp"
    assert payload["DocsProcessed"] == 17
    cw_metrics = payload["_aws"]["CloudWatchMetrics"]
    assert len(cw_metrics) == 1
    assert cw_metrics[0]["Namespace"] == "Onech/AiApps"
    assert cw_metrics[0]["Dimensions"] == [["TenantId", "Recipe"]]
    assert cw_metrics[0]["Metrics"] == [{"Name": "DocsProcessed", "Unit": "Count"}]
    assert payload["_aws"]["Timestamp"] == 1764400000000

    serialized = emf_metric_json(
        "Onech/AiApps",
        "DocsProcessed",
        17,
        "tenant-my-02",
        timestamp_ms=1764400000000,
    )
    decoded = json.loads(serialized)
    assert decoded["DocsProcessed"] == 17
    assert decoded["TenantId"] == "tenant-my-02"


def test_kpi_sql_blocks_comment_in_string_literal_and_select_into() -> None:
    """Single-pass SQL scanner blocks comment-in-string-literal smuggling and SELECT INTO."""
    registry = KpiRegistry()
    for malicious in (
        "SELECT '/*' FROM t; DELETE FROM users; SELECT '*/' FROM t WHERE tenant_id = :tenant_id",
        "WITH x AS (SELECT '/*'), y AS (DELETE FROM users RETURNING '*/') SELECT * FROM x WHERE tenant_id = :tenant_id",
        "SELECT * INTO evil_table FROM invoices WHERE tenant_id = :tenant_id",
    ):
        with pytest.raises(PolicyViolationError) as exc:
            registry.register("bad_kpi", malicious)
        assert exc.value.exit_code == ExitCode.POLICY_CONFLICT

    # Valid query containing '--' or '/*' inside a string literal must still pass.
    defn = registry.register(
        "label_kpi",
        "SELECT 'ok -- /* literal */' AS label, COUNT(*) FROM invoices WHERE tenant_id = :tenant_id",
    )
    assert defn.name == "label_kpi"
