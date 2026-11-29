"""Unit tests for `onech.aiapps.feedback` (`M16-FEEDBACK`, `M17-DEVLOOP`), `onech.aiapps.data` (`M18-DATA` + Databricks Check 9), and `priors.yaml`."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import pytest
import yaml

from onech.aiapps.config.models import PolicyConfig
from onech.aiapps.data import DataPipeline, databricks_check9
from onech.aiapps.errors import ExitCode, PolicyViolationError
from onech.aiapps.feedback import FeedbackLoop


def test_feedback_record_kms_ttl_tiers_and_candidates_isolation() -> None:
    loop = FeedbackLoop()

    # Tier 1 signal (chat_user) — MUST NOT become a golden-set candidate
    e1 = loop.record(
        "tenant-sg-01",
        "trace-001",
        "thumbs",
        subject_id="subj-100",
        score=0.0,
        reason_code="wrong_answer",
        source="chat_user",
        payload_text="SENSITIVE_USER_PROMPT_SHOULD_NEVER_LEAK",
    )
    assert e1.tier == 1
    assert e1.kms_key_arn.startswith("arn:aws:kms:")
    assert e1.ttl_epoch_s > 0

    # Tier 2 label (hitl_reviewer) — eligible candidate
    e2 = loop.record(
        "tenant-sg-01",
        "trace-002",
        "field_correction",
        subject_id="subj-100",
        label="fail",
        reason_code="tax_mismatch",
        source="hitl_reviewer",
        payload_text="INVOICE_TEXT_SECRET_42",
    )
    assert e2.tier == 2

    # Tier 3 calibration (sme) — eligible candidate
    e3 = loop.record(
        "tenant-sg-01",
        "trace-003",
        "rubric",
        subject_id="subj-200",
        label="pass",
        source="sme",
    )
    assert e3.tier == 3

    # Other tenant — strictly isolated
    loop.record(
        "tenant-my-02",
        "trace-999",
        "field_correction",
        label="pass",
        source="erp_confirmed",
    )

    cands = loop.candidates("tenant-sg-01")
    assert [c.trace_id for c in cands] == ["trace-002", "trace-003"]
    assert all(c.tier in (2, 3) for c in cands)


def test_feedback_calibrate_computes_tpr_tnr_and_cohen_kappa() -> None:
    loop = FeedbackLoop()
    # 10 positives, 10 negatives, 1 false positive, 1 false negative -> TPR=0.9, TNR=0.9, kappa=0.8
    human = [True] * 10 + [False] * 10
    judge = [True] * 9 + [False] + [False] * 9 + [True]

    cal = loop.calibrate("tenant-sg-01", judge, human)
    assert cal.sample_size == 20
    assert cal.tpr == pytest.approx(0.9)
    assert cal.tnr == pytest.approx(0.9)
    assert cal.cohen_kappa == pytest.approx(0.8)
    assert cal.passed is True

    # Poor judge agreement fails calibration gate
    bad_cal = loop.calibrate("tenant-sg-01", [True] * 10 + [True] * 10, human)
    assert bad_cal.tnr == 0.0
    assert bad_cal.cohen_kappa == 0.0
    assert bad_cal.passed is False


def test_cadence_report_emits_zero_payloads_and_enforces_policy_residency() -> None:
    loop = FeedbackLoop()
    loop.record(
        "tenant-sg-01",
        "trace-alpha",
        "field_correction",
        subject_id="subj-secret-7",
        label="fail",
        source="hitl_reviewer",
        payload_text="RAW_CUSTOMER_PAYLOAD_NRIC_S1234567D",
    )
    loop.record(
        "tenant-sg-01",
        "trace-beta",
        "rubric",
        subject_id="subj-secret-8",
        label="pass",
        source="sme",
        payload_text="REDACTED_OR_RAW_TEXT_MUST_NOT_APPEAR",
    )

    policy = PolicyConfig(data_residency="region_only", sector="bfsi")
    report = loop.cadence_report(
        "tenant-sg-01",
        policy=policy,
        region="ap-southeast-1",
        candidate_models=[
            "anthropic.claude-sonnet-5",
            "global.anthropic.claude-sonnet-5",
            "apac.amazon.nova-pro-v1:0",
        ],
    )

    pr_json = report.to_pr_json()
    assert "RAW_CUSTOMER_PAYLOAD" not in pr_json
    assert "REDACTED_OR_RAW_TEXT" not in pr_json
    assert "subj-secret-7" not in pr_json
    assert report.trace_refs == ["trace-alpha", "trace-beta"]
    assert report.total_events == 2
    assert report.pass_count == 1
    assert report.fail_count == 1

    # Residency filter: only in-region Bedrock model passes under region_only
    assert report.approved_models == ["anthropic.claude-sonnet-5"]
    assert "global.anthropic.claude-sonnet-5" in report.rejected_models
    assert "apac.amazon.nova-pro-v1:0" in report.rejected_models


def test_data_pipeline_run_lineage_and_cross_store_delete_subject() -> None:
    loop = FeedbackLoop()
    pipeline = DataPipeline(feedback_loop=loop)

    run_res = pipeline.run(
        "tenant-id-01",
        "sap_invoices",
        "incremental",
        entity="Invoice",
        records=[
            {"subject_id": "subj-42", "note": "SG NRIC S1234567D invoice 1"},
            {"subject_id": "subj-42", "note": "SG NRIC S1234567D invoice 1"},  # duplicate
            {"subject_id": "subj-99", "note": "Clean invoice 2"},
        ],
    )
    assert run_res.rows_in == 3
    assert run_res.rows_landed == 2
    assert run_res.duplicates_skipped == 1
    assert run_res.pii_redacted == 1

    # Verify PII was scrubbed in landed record
    landed = pipeline.list_records("tenant-id-01", entity="Invoice")
    assert len(landed) == 2
    assert "S1234567D" not in landed[0].data["note"]
    assert "[REDACTED:SG_NRIC_FIN]" in landed[0].data["note"]

    # Verify lineage tracking
    lin = pipeline.lineage("tenant-id-01", "Invoice")
    assert len(lin) == 1
    assert lin[0].lineage_id == run_res.lineage_id
    assert lin[0].rows_landed == 2

    # Record linked feedback for subj-42 and subj-99
    loop.record("tenant-id-01", "trace-42", "thumbs", subject_id="subj-42")
    loop.record("tenant-id-01", "trace-99", "thumbs", subject_id="subj-99")

    # Erase subj-42 across BOTH landing records and feedback replay buffer
    erasure = pipeline.delete_subject("tenant-id-01", "subj-42")
    assert erasure.landing_records_deleted == 1
    assert erasure.feedback_records_deleted == 1
    assert erasure.total_deleted == 2

    remaining_landed = pipeline.list_records("tenant-id-01")
    assert [r.subject_id for r in remaining_landed] == ["subj-99"]
    remaining_fb = loop.list_entries("tenant-id-01")
    assert [e.subject_id for e in remaining_fb] == ["subj-99"]


class _FakeDatabricksConnector:
    def __init__(self, *, presigned_s3: bool = False) -> None:
        self.calls: list[tuple[str, str]] = []
        self.presigned_s3 = presigned_s3

    def read_one_row(
        self,
        table: str,
        *,
        transport: Literal["delta_sharing", "databricks_sql_privatelink"],
    ) -> Mapping[str, Any] | None:
        self.calls.append((table, transport))
        if self.presigned_s3:
            return {"table_name": table, "presigned_s3_url": "https://s3.amazonaws.com/public-tmp"}
        return {"table_name": table, "transport": transport}


def test_databricks_check9_standard_and_strict_privatelink_fallback() -> None:
    conn_std = _FakeDatabricksConnector()
    res_std = databricks_check9(conn_std, profile="standard", delta_sharing_ok=True)
    assert res_std.passed is True
    assert res_std.transport == "delta_sharing"
    assert res_std.fallback_used is False

    # Strict profile with delta_sharing_ok=False defaults to databricks-sql-connector over PrivateLink
    conn_strict = _FakeDatabricksConnector()
    res_strict = databricks_check9(conn_strict, profile="strict", delta_sharing_ok=False)
    assert res_strict.passed is True
    assert res_strict.transport == "databricks_sql_privatelink"
    assert res_strict.privatelink_enforced is True
    assert res_strict.fallback_used is True
    assert conn_strict.calls == [("system.information_schema.tables", "databricks_sql_privatelink")]

    # hardened=True also defaults to PrivateLink fallback
    conn_hardened = _FakeDatabricksConnector()
    res_hardened = databricks_check9(
        conn_hardened, profile="standard", hardened=True, delta_sharing_ok=False
    )
    assert res_hardened.transport == "databricks_sql_privatelink"
    assert res_hardened.fallback_used is True

    # Public pre-signed S3 URL fallback is always refused
    conn_s3 = _FakeDatabricksConnector(presigned_s3=True)
    with pytest.raises(PolicyViolationError) as exc_info:
        databricks_check9(conn_s3, profile="strict", delta_sharing_ok=False)
    assert exc_info.value.code == "ONECH_DATABRICKS_PRESIGNED_S3_FORBIDDEN"
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT


def test_priors_yaml_contains_verified_ap_southeast_1_bedrock_models() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    priors_path = repo_root / "priors.yaml"
    assert priors_path.is_file()

    loaded = yaml.safe_load(priors_path.read_text(encoding="utf-8"))
    assert loaded["region"] == "ap-southeast-1"
    models = set(loaded["models"].keys())
    expected = {
        "anthropic.claude-sonnet-5",
        "apac.amazon.nova-pro-v1:0",
        "apac.amazon.nova-lite-v1:0",
        "cohere.embed-multilingual-v3",
    }
    assert expected.issubset(models)
    assert all(m["provider"] == "bedrock" for m in loaded["models"].values())
    assert len(loaded["pareto_priors"]) >= 4
