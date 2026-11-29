"""Unit tests for `onech.aiapps.runtime_config` (`M13-RUNTIME-CFG`)."""

from __future__ import annotations

import pytest

from onech.aiapps.errors import ExitCode, PolicyViolationError
from onech.aiapps.evals.runner import GoldenCase, run_eval
from onech.aiapps.runtime_config import RuntimeConfigStore


def _make_cases(count: int = 30) -> list[GoldenCase]:
    return [
        GoldenCase(
            case_id=f"case-{i:02d}",
            language="en",
            input_text=f"Invoice {i}",
            expected=f"INV-{i}",
        )
        for i in range(count)
    ]


def test_draft_test_publish_lifecycle_and_audit_log() -> None:
    store = RuntimeConfigStore()
    draft = store.create_draft(
        "tenant-sg-01",
        {"threshold": 0.92, "model_id": "anthropic.claude-sonnet-5"},
        actor="alice@example.com",
    )
    assert draft.version == 1
    assert draft.status == "draft"
    assert store.active_config("tenant-sg-01") is None

    cases = _make_cases(35)
    tested, report = store.test_draft(
        "tenant-sg-01",
        draft.version,
        actor="alice@example.com",
        cases=cases,
        evaluator=lambda c: c.expected,
        pass_rate_gate=0.85,
    )
    assert report.passed is True
    assert tested.status == "tested"
    assert tested.eval_hash == report.content_hash

    published = store.publish_draft(
        "tenant-sg-01",
        draft.version,
        actor="bob@example.com",
    )
    assert published.status == "published"
    assert published.published_by == "bob@example.com"
    assert published.eval_hash == report.content_hash

    active = store.active_config("tenant-sg-01")
    assert active is not None
    assert active.version == 1
    assert active.config["threshold"] == 0.92

    audit = store.audit_log("tenant-sg-01")
    assert len(audit) == 3
    assert [e.action for e in audit] == ["create_draft", "test_draft", "publish_draft"]
    assert audit[2].actor == "bob@example.com"
    assert audit[2].version == 1
    assert audit[2].eval_hash == report.content_hash


def test_publish_untested_draft_raises_policy_violation_exit_10() -> None:
    store = RuntimeConfigStore()
    draft = store.create_draft("tenant-sg-01", {"threshold": 0.8}, actor="alice@example.com")

    with pytest.raises(PolicyViolationError) as exc_info:
        store.publish_draft("tenant-sg-01", draft.version, actor="bob@example.com")
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert int(exc_info.value.exit_code) == 10
    assert exc_info.value.code == "ONECH_RUNTIME_CFG_UNTESTED"


def test_publish_failed_eval_draft_raises_policy_violation_exit_10() -> None:
    store = RuntimeConfigStore()
    draft = store.create_draft("tenant-sg-01", {"threshold": 0.5}, actor="alice@example.com")
    cases = _make_cases(10)

    tested, report = store.test_draft(
        "tenant-sg-01",
        draft.version,
        actor="alice@example.com",
        cases=cases,
        evaluator=lambda _c: "WRONG",
        pass_rate_gate=0.9,
    )
    assert report.passed is False
    assert tested.status == "draft"
    assert tested.eval_passed is False

    with pytest.raises(PolicyViolationError) as exc_info:
        store.publish_draft("tenant-sg-01", draft.version, actor="bob@example.com")
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert int(exc_info.value.exit_code) == 10
    assert exc_info.value.code == "ONECH_RUNTIME_CFG_EVAL_FAILED"


def test_superseding_previous_published_version_with_supplied_eval_report() -> None:
    store = RuntimeConfigStore()
    cases = _make_cases(35)
    passing_report = run_eval(cases, lambda c: c.expected, pass_rate_gate=0.85)
    assert passing_report.passed is True

    v1 = store.create_draft("tenant-id-01", {"max_hops": 5}, actor="alice")
    store.test_draft("tenant-id-01", v1.version, actor="alice", eval_report=passing_report)
    store.publish_draft("tenant-id-01", v1.version, actor="bob")

    v2 = store.create_draft("tenant-id-01", {"max_hops": 8}, actor="alice")
    store.test_draft("tenant-id-01", v2.version, actor="alice", eval_report=passing_report)
    store.publish_draft("tenant-id-01", v2.version, actor="bob", eval_report=passing_report)

    assert store.get_version("tenant-id-01", 1).status == "superseded"
    active = store.active_config("tenant-id-01")
    assert active is not None
    assert active.version == 2
    assert active.config["max_hops"] == 8


def test_publish_rejects_untested_draft_even_with_eval_report() -> None:
    """publish_draft must reject untested drafts even when a passing EvalReport is supplied."""
    store = RuntimeConfigStore()
    cases = _make_cases(35)
    passing_report = run_eval(cases, lambda c: c.expected, pass_rate_gate=0.85)
    assert passing_report.passed is True

    draft = store.create_draft("tenant-bypass", {"max_hops": 4}, actor="alice")
    with pytest.raises(PolicyViolationError) as exc_info:
        store.publish_draft("tenant-bypass", draft.version, actor="bob", eval_report=passing_report)
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_RUNTIME_CFG_UNTESTED"
    assert store.active_config("tenant-bypass") is None
