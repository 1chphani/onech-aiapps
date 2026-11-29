"""Deterministic exact + optional semantic N-way reconciliation engine."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator

from onech.aiapps.errors import ConfigError

__all__ = [
    "MatchMethod",
    "MatchResult",
    "ReconcileRecord",
    "Reconciler",
    "SemanticComparator",
]

MatchMethod = Literal["exact", "semantic"]


class ReconcileRecord(BaseModel):
    """Normalized record participating in 2-way or N-way reconciliation."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1)
    record_id: str = Field(min_length=1)
    fields: dict[str, Any] = Field(default_factory=dict[str, Any])
    amount: float | None = None
    currency: str | None = None

    @field_validator("source", "record_id")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must be a non-empty string")
        return cleaned

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None


class MatchResult(BaseModel):
    """Result of comparing two `ReconcileRecord` instances."""

    model_config = ConfigDict(extra="forbid")

    matched: bool
    score: float = Field(ge=0.0, le=1.0)
    method: MatchMethod
    discrepancies: list[dict[str, Any]] = Field(default_factory=list[dict[str, Any]])


@runtime_checkable
class SemanticComparator(Protocol):
    """Offline-mockable Bedrock-backed semantic comparator callback."""

    def __call__(self, left: ReconcileRecord, right: ReconcileRecord) -> MatchResult: ...


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _normalize_key_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip().casefold()
    if _is_number(value):
        return f"{float(value):.6f}"
    return str(value).strip().casefold()


def _values_equal(left: Any, right: Any, *, tolerance: float) -> tuple[bool, float | None]:
    if _is_number(left) and _is_number(right):
        delta = round(abs(float(left) - float(right)), 10)
        return delta <= tolerance, delta
    if isinstance(left, str) and isinstance(right, str):
        return left.strip().casefold() == right.strip().casefold(), None
    return left == right, None


def _extract_field(record: ReconcileRecord, field_name: str) -> Any:
    if field_name == "amount" and "amount" not in record.fields:
        return record.amount
    if field_name == "currency" and "currency" not in record.fields:
        return record.currency
    return record.fields.get(field_name)


def _record_key(record: ReconcileRecord, key_fields: Sequence[str]) -> tuple[str, ...]:
    return tuple(_normalize_key_value(_extract_field(record, field)) for field in key_fields)


class Reconciler:
    """Exact code comparator with configurable numeric tolerance and optional semantic fallback."""

    def __init__(
        self,
        *,
        numeric_tolerance: float = 0.01,
        semantic_comparator: SemanticComparator | None = None,
        semantic_threshold: float = 0.85,
    ) -> None:
        if numeric_tolerance < 0.0:
            raise ConfigError(
                f"numeric_tolerance must be >= 0.0; got {numeric_tolerance}.",
                code="ONECH_RECONCILE_TOLERANCE_INVALID",
                remediation="Provide a non-negative numeric_tolerance.",
            )
        if not (0.0 <= semantic_threshold <= 1.0):
            raise ConfigError(
                f"semantic_threshold must be between 0.0 and 1.0; got {semantic_threshold}.",
                code="ONECH_RECONCILE_THRESHOLD_INVALID",
                remediation="Provide a semantic_threshold in [0.0, 1.0].",
            )
        self._numeric_tolerance = float(numeric_tolerance)
        self._semantic_comparator = semantic_comparator
        self._semantic_threshold = float(semantic_threshold)

    @property
    def numeric_tolerance(self) -> float:
        """Return the configured numeric comparison tolerance."""
        return self._numeric_tolerance

    def compare(
        self,
        left: ReconcileRecord,
        right: ReconcileRecord,
        *,
        key_fields: Sequence[str] = (),
        compare_fields: Sequence[str] | None = None,
    ) -> MatchResult:
        """Compare two records using exact code comparison with optional semantic fallback."""
        fields_to_check: list[str] = []
        seen: set[str] = set()

        def _add(name: str) -> None:
            if name not in seen:
                seen.add(name)
                fields_to_check.append(name)

        for field_name in key_fields:
            _add(field_name)

        if compare_fields is not None:
            for field_name in compare_fields:
                _add(field_name)
        else:
            for field_name in sorted(set(left.fields.keys()) | set(right.fields.keys())):
                _add(field_name)
            if left.amount is not None or right.amount is not None:
                _add("amount")
            if left.currency is not None or right.currency is not None:
                _add("currency")

        discrepancies: list[dict[str, Any]] = []
        matched_count = 0

        for field_name in fields_to_check:
            left_val = _extract_field(left, field_name)
            right_val = _extract_field(right, field_name)
            equal, delta = _values_equal(left_val, right_val, tolerance=self._numeric_tolerance)
            if equal:
                matched_count += 1
            else:
                entry: dict[str, Any] = {
                    "field": field_name,
                    "left_source": left.source,
                    "left_record_id": left.record_id,
                    "left": left_val,
                    "right_source": right.source,
                    "right_record_id": right.record_id,
                    "right": right_val,
                }
                if delta is not None:
                    entry["delta"] = delta
                discrepancies.append(entry)

        total = len(fields_to_check)
        exact_score = 1.0 if total == 0 else round(matched_count / total, 6)
        if not discrepancies:
            return MatchResult(matched=True, score=1.0, method="exact", discrepancies=[])

        if self._semantic_comparator is not None:
            sem = self._semantic_comparator(left, right)
            return MatchResult(
                matched=sem.matched and sem.score >= self._semantic_threshold,
                score=sem.score,
                method="semantic",
                discrepancies=list(sem.discrepancies) if sem.discrepancies else discrepancies,
            )

        return MatchResult(
            matched=False,
            score=exact_score,
            method="exact",
            discrepancies=discrepancies,
        )

    def consolidate_n_way(
        self,
        sources: Mapping[str, Sequence[ReconcileRecord]],
        *,
        key_fields: Sequence[str],
        compare_fields: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Consolidate records across N named sources into a deterministic report."""
        if len(sources) < 2:
            raise ConfigError(
                f"consolidate_n_way requires at least 2 sources; got {len(sources)}.",
                code="ONECH_RECONCILE_SOURCES_TOO_FEW",
                remediation="Provide at least two named record sources for N-way reconciliation.",
            )
        if not key_fields:
            raise ConfigError(
                "consolidate_n_way requires at least one key_field.",
                code="ONECH_RECONCILE_KEYS_REQUIRED",
                remediation="Provide one or more key_fields to join records across sources.",
            )

        sorted_sources = sorted(sources.keys())
        indexed: dict[str, dict[tuple[str, ...], list[ReconcileRecord]]] = {}
        for src in sorted_sources:
            buckets: dict[tuple[str, ...], list[ReconcileRecord]] = {}
            for rec in sorted(sources[src], key=lambda r: r.record_id):
                key = _record_key(rec, key_fields)
                buckets.setdefault(key, []).append(rec)
            indexed[src] = buckets

        all_keys = sorted({key for buckets in indexed.values() for key in buckets})
        matched_groups: list[dict[str, Any]] = []
        discrepancies: list[dict[str, Any]] = []
        unmatched_by_source: dict[str, list[dict[str, Any]]] = {src: [] for src in sorted_sources}
        used_ids: dict[str, set[str]] = {src: set() for src in sorted_sources}

        anchor_src = sorted_sources[0]
        other_sources = sorted_sources[1:]

        for key in all_keys:
            present_in_all = all(key in indexed[src] for src in sorted_sources)
            if not present_in_all:
                continue

            anchor_list = indexed[anchor_src][key]
            group_size = min(len(indexed[src][key]) for src in sorted_sources)
            for idx in range(group_size):
                anchor_rec = anchor_list[idx]
                group_records: dict[str, ReconcileRecord] = {anchor_src: anchor_rec}
                pair_results: list[MatchResult] = []
                for other_src in other_sources:
                    other_rec = indexed[other_src][key][idx]
                    group_records[other_src] = other_rec
                    pair_results.append(
                        self.compare(
                            anchor_rec,
                            other_rec,
                            key_fields=key_fields,
                            compare_fields=compare_fields,
                        )
                    )

                for src, rec in group_records.items():
                    used_ids[src].add(rec.record_id)

                all_matched = all(res.matched for res in pair_results)
                min_score = min((res.score for res in pair_results), default=1.0)
                method: MatchMethod = (
                    "semantic" if any(res.method == "semantic" for res in pair_results) else "exact"
                )
                group_discrepancies = [d for res in pair_results for d in res.discrepancies]

                if all_matched:
                    matched_groups.append(
                        {
                            "key": {field: val for field, val in zip(key_fields, key, strict=True)},
                            "method": method,
                            "score": min_score,
                            "records": {
                                src: group_records[src].model_dump(mode="json")
                                for src in sorted_sources
                            },
                        }
                    )
                else:
                    discrepancies.append(
                        {
                            "key": {field: val for field, val in zip(key_fields, key, strict=True)},
                            "score": min_score,
                            "method": method,
                            "records": {
                                src: group_records[src].record_id for src in sorted_sources
                            },
                            "details": group_discrepancies,
                        }
                    )

        # Optional semantic pass across remaining unmatched records when semantic_comparator is set
        if self._semantic_comparator is not None:
            remaining_anchor = [
                r
                for r in sorted(sources[anchor_src], key=lambda x: x.record_id)
                if r.record_id not in used_ids[anchor_src]
            ]
            for anchor_rec in remaining_anchor:
                candidates: dict[str, tuple[ReconcileRecord, MatchResult]] = {}
                for other_src in other_sources:
                    best_match: tuple[ReconcileRecord, MatchResult] | None = None
                    for cand in sorted(sources[other_src], key=lambda x: x.record_id):
                        if cand.record_id in used_ids[other_src]:
                            continue
                        res = self.compare(
                            anchor_rec,
                            cand,
                            key_fields=key_fields,
                            compare_fields=compare_fields,
                        )
                        if res.matched and (best_match is None or res.score > best_match[1].score):
                            best_match = (cand, res)
                    if best_match is not None:
                        candidates[other_src] = best_match

                if len(candidates) == len(other_sources):
                    used_ids[anchor_src].add(anchor_rec.record_id)
                    group_records_sem: dict[str, ReconcileRecord] = {anchor_src: anchor_rec}
                    scores: list[float] = []
                    for other_src, (cand_rec, res) in candidates.items():
                        used_ids[other_src].add(cand_rec.record_id)
                        group_records_sem[other_src] = cand_rec
                        scores.append(res.score)
                    matched_groups.append(
                        {
                            "key": {
                                field: _normalize_key_value(_extract_field(anchor_rec, field))
                                for field in key_fields
                            },
                            "method": "semantic",
                            "score": min(scores) if scores else 1.0,
                            "records": {
                                src: group_records_sem[src].model_dump(mode="json")
                                for src in sorted_sources
                            },
                        }
                    )

        for src in sorted_sources:
            for rec in sorted(sources[src], key=lambda r: r.record_id):
                if rec.record_id not in used_ids[src]:
                    unmatched_by_source[src].append(rec.model_dump(mode="json"))

        total_unmatched = sum(len(items) for items in unmatched_by_source.values())
        return {
            "sources": sorted_sources,
            "key_fields": list(key_fields),
            "matched_groups": matched_groups,
            "unmatched_by_source": unmatched_by_source,
            "discrepancies": discrepancies,
            "summary": {
                "total_matched_groups": len(matched_groups),
                "total_unmatched": total_unmatched,
                "total_discrepancies": len(discrepancies),
            },
        }
