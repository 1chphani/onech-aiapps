"""Unit tests for `onech.aiapps.hitl` (`M9-HITL`): field diffs, SoD, quorum, and tenant isolation."""

from __future__ import annotations

import pytest

from onech.aiapps.errors import AuthError, ExitCode, OnechError, PolicyViolationError
from onech.aiapps.hitl import (
    FieldDiff,
    InMemoryHitlStore,
    create_review,
    get_review,
    submit_review,
)


def test_hitl_field_diff_audit_and_single_quorum_approval() -> None:
    store = InMemoryHitlStore()
    task = create_review(
        tenant_id="t_acme_sg",
        document_id="doc_inv_001",
        proposer_id="agent_extract",
        fields={"invoice_number": "INV-100", "total_minor": 10000, "currency": "SGD"},
        quorum=1,
        task_token="tok_sfn_001",
        store=store,
    )
    assert task.status == "pending"

    updated = submit_review(
        tenant_id="t_acme_sg",
        review_id=task.review_id,
        reviewer_id="user_alice",
        decision="edit",
        edits={
            "total_minor": 12500,
            "invoice_number": "INV-100-REV",
            "currency": "SGD",  # unchanged -> should not appear in diffs
        },
        comment="Corrected OCR total and suffix",
        store=store,
    )

    assert updated.status == "approved"
    assert updated.approvers == ("user_alice",)
    assert updated.fields["total_minor"] == 12500
    assert updated.fields["invoice_number"] == "INV-100-REV"
    assert len(updated.decisions) == 1
    assert updated.decisions[0].diffs == (
        FieldDiff(field="invoice_number", before="INV-100", after="INV-100-REV"),
        FieldDiff(field="total_minor", before=10000, after=12500),
    )


def test_hitl_self_approval_blocked_with_exit_10_and_403() -> None:
    store = InMemoryHitlStore()
    task = create_review(
        tenant_id="t_acme_sg",
        document_id="doc_inv_002",
        proposer_id="user_proposer",
        fields={"total_minor": 50000},
        store=store,
    )

    for forbidden_decision in ("approve", "edit"):
        with pytest.raises(PolicyViolationError) as exc_info:
            submit_review(
                tenant_id="t_acme_sg",
                review_id=task.review_id,
                reviewer_id="user_proposer",
                decision=forbidden_decision,
                edits={"total_minor": 50001} if forbidden_decision == "edit" else None,
                store=store,
            )
        err = exc_info.value
        assert err.code == "ONECH_HITL_SELF_APPROVAL_FORBIDDEN"
        assert int(err.exit_code) == 10
        assert err.exit_code == ExitCode.POLICY_CONFLICT
        assert err.http_status == 403


def test_hitl_quorum_two_requires_two_distinct_reviewers() -> None:
    store = InMemoryHitlStore()
    task = create_review(
        tenant_id="t_acme_sg",
        document_id="doc_high_value",
        proposer_id="user_submitter",
        fields={"total_minor": 5_000_000},
        quorum=2,
        store=store,
    )

    after_first = submit_review(
        tenant_id="t_acme_sg",
        review_id=task.review_id,
        reviewer_id="reviewer_1",
        decision="approve",
        store=store,
    )
    assert after_first.status == "pending"
    assert after_first.approvers == ("reviewer_1",)

    # Duplicate approval by the same reviewer must be rejected
    with pytest.raises(PolicyViolationError) as dup_exc:
        submit_review(
            tenant_id="t_acme_sg",
            review_id=task.review_id,
            reviewer_id="reviewer_1",
            decision="approve",
            store=store,
        )
    assert dup_exc.value.code == "ONECH_HITL_DUPLICATE_APPROVER"

    after_second = submit_review(
        tenant_id="t_acme_sg",
        review_id=task.review_id,
        reviewer_id="reviewer_2",
        decision="approve",
        store=store,
    )
    assert after_second.status == "approved"
    assert after_second.approvers == ("reviewer_1", "reviewer_2")
    assert len(after_second.decisions) == 2


def test_hitl_cross_tenant_get_review_blocked() -> None:
    store = InMemoryHitlStore()
    task = create_review(
        tenant_id="t_tenant_a",
        document_id="doc_secret",
        proposer_id="proposer_a",
        fields={"amount": 100},
        store=store,
    )

    assert get_review("t_tenant_a", task.review_id, store=store).review_id == task.review_id

    with pytest.raises(OnechError) as exc_info:
        get_review("t_tenant_b", task.review_id, store=store)
    assert exc_info.value.exit_code == ExitCode.NOT_FOUND
    assert exc_info.value.http_status == 404

    with pytest.raises(AuthError) as blank_exc:
        get_review("   ", task.review_id, store=store)
    assert blank_exc.value.http_status == 403


def test_hitl_reject_finalizes_task() -> None:
    store = InMemoryHitlStore()
    task = create_review(
        tenant_id="t_acme_sg",
        document_id="doc_bad",
        proposer_id="proposer_1",
        fields={"amount": 999},
        store=store,
    )
    rejected = submit_review(
        tenant_id="t_acme_sg",
        review_id=task.review_id,
        reviewer_id="reviewer_1",
        decision="reject",
        comment="Duplicate invoice",
        store=store,
    )
    assert rejected.status == "rejected"
    assert rejected.approvers == ()

    with pytest.raises(PolicyViolationError) as exc_info:
        submit_review(
            tenant_id="t_acme_sg",
            review_id=task.review_id,
            reviewer_id="reviewer_2",
            decision="approve",
            store=store,
        )
    assert exc_info.value.code == "ONECH_HITL_ALREADY_FINALIZED"
