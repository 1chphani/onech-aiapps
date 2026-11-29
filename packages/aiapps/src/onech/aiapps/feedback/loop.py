"""Human feedback replay buffer, judge calibration, and residency-filtered evals cadence (`M16-FEEDBACK`, `M17-DEVLOOP`)."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.config.models import PolicyConfig
from onech.aiapps.config.region import RegionSnapshot, validate_model_policy
from onech.aiapps.errors import ConfigError, OnechError, PolicyViolationError, ResidencyError

__all__ = [
    "DEFAULT_REPLAY_KMS_KEY_ARN",
    "DEFAULT_REPLAY_TTL_DAYS",
    "VALID_SIGNALS",
    "VALID_SOURCES",
    "CadenceReport",
    "CalibrationReport",
    "CandidateRecord",
    "FeedbackLoop",
    "ReplayBufferEntry",
    "cadence_report",
    "calibrate",
    "candidates",
    "delete_subject",
    "record",
]

DEFAULT_REPLAY_KMS_KEY_ARN = "arn:aws:kms:ap-southeast-1:000000000000:alias/onech-feedback-replay"
DEFAULT_REPLAY_TTL_DAYS = 30

VALID_SIGNALS: frozenset[str] = frozenset(
    {
        "thumbs",
        "field_correction",
        "escalation",
        "regenerate",
        "copy",
        "abandon",
        "edit",
        "rubric",
    }
)
VALID_SOURCES: frozenset[str] = frozenset(
    {
        "chat_user",
        "hitl_reviewer",
        "handoff",
        "sme",
        "implicit",
        "llm_judge",
        "erp_confirmed",
    }
)
_NEGATIVE_SIGNALS: frozenset[str] = frozenset({"escalation", "regenerate", "abandon"})


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReplayBufferEntry(_StrictModel):
    """KMS-tagged, TTL-bounded feedback replay buffer entry (never emitted directly to Git PRs)."""

    event_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    subject_id: str | None = None
    signal: str = Field(min_length=1)
    source: str = Field(min_length=1)
    tier: Literal[1, 2, 3]
    label: Literal["pass", "fail"] | None = None
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    reason_code: str | None = None
    payload_text: str | None = None
    model_id: str | None = None
    kms_key_arn: str = Field(min_length=1)
    ttl_epoch_s: int = Field(ge=1)
    created_at: str = Field(min_length=1)


class CandidateRecord(_StrictModel):
    """Golden-set candidate derived strictly from Tier 2 / Tier 3 adjudicated feedback."""

    trace_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    tier: Literal[2, 3]
    source: str = Field(min_length=1)
    signal: str = Field(min_length=1)
    label: Literal["pass", "fail"] | None = None
    reason_code: str | None = None


class CalibrationReport(_StrictModel):
    """Judge-to-human agreement metrics (`TPR >= 0.85`, `TNR >= 0.85`, `Cohen's kappa >= 0.6`)."""

    tenant_id: str = Field(min_length=1)
    sample_size: int = Field(ge=1)
    tp: int = Field(ge=0)
    tn: int = Field(ge=0)
    fp: int = Field(ge=0)
    fn: int = Field(ge=0)
    agreement: float = Field(ge=0.0, le=1.0)
    tpr: float = Field(ge=0.0, le=1.0)
    tnr: float = Field(ge=0.0, le=1.0)
    cohen_kappa: float = Field(ge=-1.0, le=1.0)
    passed: bool


class CadenceReport(_StrictModel):
    """Compliance-safe Git PR cadence report containing ONLY aggregate metrics and `trace_id` refs.

    NEVER includes raw or redacted production payloads or `subject_id` values.
    """

    schema_version: str = "onech.evals-cadence/1"
    tenant_id: str = Field(min_length=1)
    region: str = Field(min_length=1)
    data_residency: str = Field(min_length=1)
    total_events: int = Field(ge=0)
    tier_counts: dict[str, int] = Field(default_factory=dict)
    signal_counts: dict[str, int] = Field(default_factory=dict)
    pass_count: int = Field(ge=0)
    fail_count: int = Field(ge=0)
    negative_rate: float = Field(ge=0.0, le=1.0)
    trace_refs: list[str] = Field(default_factory=list[str])
    approved_models: list[str] = Field(default_factory=list[str])
    rejected_models: dict[str, str] = Field(default_factory=dict)
    generated_at: str = Field(min_length=1)

    def to_pr_json(self) -> str:
        """Serialize to canonical Git PR JSON containing zero production payloads."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, indent=2) + "\n"


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _derive_tier(source: str, signal: str) -> Literal[1, 2, 3]:
    if source == "sme" or signal == "rubric":
        return 3
    if source in {"hitl_reviewer", "erp_confirmed"}:
        return 2
    return 1


def _to_binary(value: bool | int | float, threshold: float) -> bool:
    if isinstance(value, bool):
        return value
    return float(value) >= threshold


class FeedbackLoop:
    """Tenant-isolated KMS/TTL replay buffer, calibration calculator, and `evals.cadence` reporter."""

    def __init__(
        self,
        *,
        kms_key_arn: str = DEFAULT_REPLAY_KMS_KEY_ARN,
        default_ttl_days: int = DEFAULT_REPLAY_TTL_DAYS,
    ) -> None:
        if not kms_key_arn.startswith("arn:aws:kms:"):
            raise ConfigError(
                f"Invalid KMS key ARN {kms_key_arn!r} for feedback replay buffer.",
                code="ONECH_FEEDBACK_KMS_INVALID",
                remediation="Provide a valid `arn:aws:kms:...` key or alias ARN.",
            )
        if default_ttl_days < 1:
            raise ConfigError(
                "default_ttl_days must be >= 1.",
                code="ONECH_FEEDBACK_TTL_INVALID",
            )
        self._kms_key_arn = kms_key_arn
        self._default_ttl_days = default_ttl_days
        self._buffer: list[ReplayBufferEntry] = []

    def record(
        self,
        tenant_id: str,
        trace_id: str,
        signal: str,
        *,
        subject_id: str | None = None,
        label: Literal["pass", "fail"] | None = None,
        score: float | None = None,
        reason_code: str | None = None,
        source: str = "chat_user",
        payload_text: str | None = None,
        model_id: str | None = None,
        kms_key_arn: str | None = None,
        ttl_days: int | None = None,
        now_epoch_s: int | None = None,
    ) -> ReplayBufferEntry:
        """Record a feedback event into the KMS/TTL-tagged replay buffer."""
        tid = tenant_id.strip()
        trid = trace_id.strip()
        if not tid or not trid:
            raise ConfigError(
                "Feedback record requires non-empty tenant_id and trace_id.",
                code="ONECH_FEEDBACK_IDS_REQUIRED",
            )
        if signal not in VALID_SIGNALS:
            raise ConfigError(
                f"Unsupported feedback signal {signal!r}.",
                code="ONECH_FEEDBACK_SIGNAL_INVALID",
                valid_values=sorted(VALID_SIGNALS),
                remediation="Use a canonical feedback signal from docs/spec.md.",
            )
        if source not in VALID_SOURCES:
            raise ConfigError(
                f"Unsupported feedback source {source!r}.",
                code="ONECH_FEEDBACK_SOURCE_INVALID",
                valid_values=sorted(VALID_SOURCES),
                remediation="Use a canonical feedback source from docs/spec.md.",
            )

        effective_kms = kms_key_arn or self._kms_key_arn
        if not effective_kms.startswith("arn:aws:kms:"):
            raise ConfigError(
                f"Invalid KMS key ARN {effective_kms!r}.",
                code="ONECH_FEEDBACK_KMS_INVALID",
            )
        effective_ttl_days = ttl_days if ttl_days is not None else self._default_ttl_days
        if effective_ttl_days < 1:
            raise ConfigError("ttl_days must be >= 1.", code="ONECH_FEEDBACK_TTL_INVALID")

        now_s = now_epoch_s if now_epoch_s is not None else int(time.time())
        tier = _derive_tier(source, signal)
        entry = ReplayBufferEntry(
            event_id=f"fb-{uuid4().hex[:12]}",
            tenant_id=tid,
            trace_id=trid,
            subject_id=subject_id.strip()
            if subject_id is not None and subject_id.strip()
            else None,
            signal=signal,
            source=source,
            tier=tier,
            label=label,
            score=score,
            reason_code=reason_code,
            payload_text=payload_text,
            model_id=model_id,
            kms_key_arn=effective_kms,
            ttl_epoch_s=now_s + effective_ttl_days * 86400,
            created_at=_utc_now_iso(),
        )
        self._buffer.append(entry)
        return entry

    def _active_entries(
        self, tenant_id: str, *, now_epoch_s: int | None = None
    ) -> list[ReplayBufferEntry]:
        tid = tenant_id.strip()
        if not tid:
            raise ConfigError("tenant_id must not be empty.", code="ONECH_FEEDBACK_TENANT_REQUIRED")
        now_s = now_epoch_s if now_epoch_s is not None else int(time.time())
        return [e for e in self._buffer if e.tenant_id == tid and e.ttl_epoch_s > now_s]

    def candidates(
        self,
        tenant_id: str,
        *,
        now_epoch_s: int | None = None,
    ) -> list[CandidateRecord]:
        """Return golden-set candidates for `tenant_id` (strictly Tier 2 and Tier 3 only)."""
        results: list[CandidateRecord] = []
        for entry in self._active_entries(tenant_id, now_epoch_s=now_epoch_s):
            if entry.tier in (2, 3):
                results.append(
                    CandidateRecord(
                        trace_id=entry.trace_id,
                        tenant_id=entry.tenant_id,
                        tier=entry.tier,
                        source=entry.source,
                        signal=entry.signal,
                        label=entry.label,
                        reason_code=entry.reason_code,
                    )
                )
        return results

    def calibrate(
        self,
        tenant_id: str,
        judge_scores: Sequence[bool | int | float],
        human_scores: Sequence[bool | int | float],
        *,
        threshold: float = 0.5,
    ) -> CalibrationReport:
        """Compute TPR, TNR, agreement, and Cohen's kappa between judge and human scores."""
        tid = tenant_id.strip()
        if not tid:
            raise ConfigError("tenant_id must not be empty.", code="ONECH_FEEDBACK_TENANT_REQUIRED")
        if len(judge_scores) == 0 or len(judge_scores) != len(human_scores):
            raise ConfigError(
                "judge_scores and human_scores must be non-empty sequences of equal length.",
                code="ONECH_FEEDBACK_CALIBRATION_INPUT_INVALID",
            )

        tp = tn = fp = fn = 0
        for j_raw, h_raw in zip(judge_scores, human_scores, strict=True):
            j_pos = _to_binary(j_raw, threshold)
            h_pos = _to_binary(h_raw, threshold)
            if j_pos and h_pos:
                tp += 1
            elif not j_pos and not h_pos:
                tn += 1
            elif j_pos and not h_pos:
                fp += 1
            else:
                fn += 1

        n = len(judge_scores)
        agreement = (tp + tn) / n
        tpr = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        tnr = tn / (tn + fp) if (tn + fp) > 0 else 0.0

        p_e = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / (n * n)
        if abs(1.0 - p_e) < 1e-12:
            kappa = 1.0 if abs(agreement - 1.0) < 1e-12 else 0.0
        else:
            kappa = max(-1.0, min(1.0, (agreement - p_e) / (1.0 - p_e)))

        passed = tpr >= 0.85 and tnr >= 0.85 and kappa >= 0.6
        return CalibrationReport(
            tenant_id=tid,
            sample_size=n,
            tp=tp,
            tn=tn,
            fp=fp,
            fn=fn,
            agreement=round(agreement, 6),
            tpr=round(tpr, 6),
            tnr=round(tnr, 6),
            cohen_kappa=round(kappa, 6),
            passed=passed,
        )

    def cadence_report(
        self,
        tenant_id: str,
        *,
        policy: PolicyConfig,
        region: str = "ap-southeast-1",
        candidate_models: Sequence[str] = (),
        task: str = "extract",
        snapshot: RegionSnapshot | None = None,
        strict_residency: bool = False,
        now_epoch_s: int | None = None,
    ) -> CadenceReport:
        """Build a Phase 2 compliance-safe `evals.cadence` report for Git PRs.

        Guardrails:
        - Emits ONLY aggregate metrics + `trace_id` references (never raw or redacted payloads).
        - Filters candidate Bedrock models strictly through `policy.yaml` residency rules.
        """
        entries = self._active_entries(tenant_id, now_epoch_s=now_epoch_s)

        tier_counts: dict[str, int] = {"tier_1": 0, "tier_2": 0, "tier_3": 0}
        signal_counts: dict[str, int] = {}
        pass_count = 0
        fail_count = 0
        negative_count = 0
        trace_refs: list[str] = []
        seen_traces: set[str] = set()
        discovered_models: list[str] = []

        for entry in entries:
            tier_key = f"tier_{entry.tier}"
            tier_counts[tier_key] = tier_counts.get(tier_key, 0) + 1
            signal_counts[entry.signal] = signal_counts.get(entry.signal, 0) + 1
            if entry.label == "pass":
                pass_count += 1
            elif entry.label == "fail":
                fail_count += 1
                negative_count += 1
            elif entry.signal in _NEGATIVE_SIGNALS or (
                entry.score is not None and entry.score < 0.5
            ):
                negative_count += 1

            if entry.trace_id not in seen_traces:
                seen_traces.add(entry.trace_id)
                trace_refs.append(entry.trace_id)

            if entry.model_id is not None and entry.model_id not in discovered_models:
                discovered_models.append(entry.model_id)

        models_to_check = list(candidate_models) if candidate_models else discovered_models
        approved_models: list[str] = []
        rejected_models: dict[str, str] = {}

        for mid in models_to_check:
            try:
                validate_model_policy(
                    task,
                    mid,
                    region=region,
                    data_residency=policy.data_residency,
                    sector=policy.sector,
                    geo_allowed=policy.geo_allowed,
                    judge_models_allowed=policy.judge_models_allowed,
                    models_signed_opt_in=policy.models_signed_opt_in,
                    models_with_transfer_assessment=policy.models_with_transfer_assessment,
                    snapshot=snapshot,
                )
                approved_models.append(mid)
            except (ResidencyError, PolicyViolationError, OnechError) as exc:
                rejected_models[mid] = exc.code
                if strict_residency:
                    raise

        total_events = len(entries)
        negative_rate = round(negative_count / total_events, 6) if total_events > 0 else 0.0

        return CadenceReport(
            tenant_id=tenant_id.strip(),
            region=region,
            data_residency=policy.data_residency,
            total_events=total_events,
            tier_counts=tier_counts,
            signal_counts=signal_counts,
            pass_count=pass_count,
            fail_count=fail_count,
            negative_rate=negative_rate,
            trace_refs=trace_refs,
            approved_models=approved_models,
            rejected_models=rejected_models,
            generated_at=_utc_now_iso(),
        )

    def delete_subject(self, tenant_id: str, subject_id: str) -> int:
        """Erase all replay buffer entries for `(tenant_id, subject_id)` (72h UU PDP SLA)."""
        tid = tenant_id.strip()
        sid = subject_id.strip()
        if not tid or not sid:
            raise ConfigError(
                "delete_subject requires non-empty tenant_id and subject_id.",
                code="ONECH_FEEDBACK_ERASURE_INVALID",
            )
        before = len(self._buffer)
        self._buffer = [
            entry
            for entry in self._buffer
            if not (entry.tenant_id == tid and entry.subject_id == sid)
        ]
        return before - len(self._buffer)

    def list_entries(self, tenant_id: str) -> list[ReplayBufferEntry]:
        """Inspect raw replay buffer entries for `tenant_id` (internal/testing use only)."""
        tid = tenant_id.strip()
        return [entry for entry in self._buffer if entry.tenant_id == tid]


_DEFAULT_LOOP = FeedbackLoop()


def record(
    tenant_id: str,
    trace_id: str,
    signal: str,
    *,
    subject_id: str | None = None,
    label: Literal["pass", "fail"] | None = None,
    score: float | None = None,
    reason_code: str | None = None,
    source: str = "chat_user",
    payload_text: str | None = None,
    model_id: str | None = None,
    kms_key_arn: str | None = None,
    ttl_days: int | None = None,
    store: FeedbackLoop | None = None,
) -> ReplayBufferEntry:
    """Module-level convenience wrapper for `FeedbackLoop.record`."""
    target = store if store is not None else _DEFAULT_LOOP
    return target.record(
        tenant_id,
        trace_id,
        signal,
        subject_id=subject_id,
        label=label,
        score=score,
        reason_code=reason_code,
        source=source,
        payload_text=payload_text,
        model_id=model_id,
        kms_key_arn=kms_key_arn,
        ttl_days=ttl_days,
    )


def candidates(
    tenant_id: str,
    *,
    store: FeedbackLoop | None = None,
) -> list[CandidateRecord]:
    """Module-level convenience wrapper for `FeedbackLoop.candidates`."""
    target = store if store is not None else _DEFAULT_LOOP
    return target.candidates(tenant_id)


def calibrate(
    tenant_id: str,
    judge_scores: Sequence[bool | int | float],
    human_scores: Sequence[bool | int | float],
    *,
    threshold: float = 0.5,
    store: FeedbackLoop | None = None,
) -> CalibrationReport:
    """Module-level convenience wrapper for `FeedbackLoop.calibrate`."""
    target = store if store is not None else _DEFAULT_LOOP
    return target.calibrate(tenant_id, judge_scores, human_scores, threshold=threshold)


def cadence_report(
    tenant_id: str,
    *,
    policy: PolicyConfig,
    region: str = "ap-southeast-1",
    candidate_models: Sequence[str] = (),
    task: str = "extract",
    snapshot: RegionSnapshot | None = None,
    strict_residency: bool = False,
    store: FeedbackLoop | None = None,
) -> CadenceReport:
    """Module-level convenience wrapper for `FeedbackLoop.cadence_report`."""
    target = store if store is not None else _DEFAULT_LOOP
    return target.cadence_report(
        tenant_id,
        policy=policy,
        region=region,
        candidate_models=candidate_models,
        task=task,
        snapshot=snapshot,
        strict_residency=strict_residency,
    )


def delete_subject(
    tenant_id: str,
    subject_id: str,
    *,
    store: FeedbackLoop | None = None,
) -> int:
    """Module-level convenience wrapper for `FeedbackLoop.delete_subject`."""
    target = store if store is not None else _DEFAULT_LOOP
    return target.delete_subject(tenant_id, subject_id)
