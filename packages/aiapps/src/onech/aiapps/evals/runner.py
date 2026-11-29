"""Golden-set evaluation harness with Wilson 95% CI lower bound and Bedrock judge (`M11-EVALS`)."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.errors import ConfigError
from onech.aiapps.llm.client import LlmClient

__all__ = [
    "WILSON_Z_95",
    "CaseEvalResult",
    "EvalReport",
    "GoldenCase",
    "golden_set",
    "run_eval",
    "wilson_lower_bound",
]

WILSON_Z_95: float = 1.959963984540054


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GoldenCase(_StrictModel):
    """Single golden evaluation case supporting multi-language ASEAN test suites."""

    case_id: str = Field(min_length=1)
    language: str = Field(default="en", min_length=2)
    input_text: str
    expected: Any
    metadata: dict[str, Any] = Field(default_factory=dict)


class CaseEvalResult(_StrictModel):
    """Per-case evaluation outcome and cost accounting."""

    case_id: str = Field(min_length=1)
    language: str = Field(min_length=2)
    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    output: Any = None
    cost_usd: float = Field(default=0.0, ge=0.0)
    rationale: str | None = None


class EvalReport(_StrictModel):
    """Deterministic `evals/report.json` payload with Wilson 95% CI lower bound and `content_hash`."""

    schema_version: str = "onech.eval-report/1"
    total_cases: int = Field(ge=0)
    passed_cases: int = Field(ge=0)
    pass_rate: float = Field(ge=0.0, le=1.0)
    wilson_ci95_low: float = Field(ge=0.0, le=1.0)
    pass_rate_gate: float = Field(ge=0.0, le=1.0)
    total_cost_usd: float = Field(ge=0.0)
    cost_usd_per_case: float = Field(ge=0.0)
    max_cost_usd_per_case: float = Field(ge=0.0)
    passed: bool
    cases: list[CaseEvalResult] = Field(default_factory=list[CaseEvalResult])
    content_hash: str = Field(min_length=1)

    def to_report_json(self) -> str:
        """Serialize to canonical sorted-key UTF-8 JSON for deterministic `report.json` output."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, indent=2) + "\n"

    def write_report(self, path: Path | str) -> Path:
        """Write deterministic `report.json` to `path`."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.to_report_json(), encoding="utf-8")
        return target


class _JudgeVerdict(_StrictModel):
    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(default="")


def wilson_lower_bound(
    successes: int,
    total: int,
    *,
    z: float = WILSON_Z_95,
) -> float:
    """Compute the exact Wilson score confidence interval lower bound.

    Returns `0.0` when `total == 0`.
    """
    if total < 0 or successes < 0 or successes > total:
        raise ValueError(
            f"Invalid Wilson inputs: successes={successes}, total={total} (require 0 <= successes <= total)."
        )
    if total == 0 or successes == 0:
        return 0.0

    p_hat = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = p_hat + z2 / (2.0 * total)
    margin = z * math.sqrt((p_hat * (1.0 - p_hat) + z2 / (4.0 * total)) / total)
    lower = (center - margin) / denom
    return max(0.0, min(1.0, lower))


def golden_set(
    path_or_cases: Path | str | Sequence[GoldenCase | Mapping[str, Any]],
) -> list[GoldenCase]:
    """Load golden evaluation cases from a YAML/JSON file or in-memory sequence."""
    raw_items: list[Any]

    if isinstance(path_or_cases, (Path, str)):
        path = Path(path_or_cases)
        if not path.is_file():
            raise ConfigError(
                f"Golden set file not found: {path}",
                code="ONECH_EVALS_GOLDEN_NOT_FOUND",
                remediation="Provide a valid path to a .yaml, .yml, or .json golden set file.",
                doc_path="docs/spec.md",
            )
        raw_text = path.read_text(encoding="utf-8")
        suffix = path.suffix.lower()
        try:
            loaded: Any = json.loads(raw_text) if suffix == ".json" else yaml.safe_load(raw_text)
        except Exception as exc:
            raise ConfigError(
                f"Failed to parse golden set file {path}: {exc}",
                code="ONECH_EVALS_GOLDEN_PARSE_ERROR",
                remediation="Ensure the golden set file is valid YAML or JSON.",
            ) from exc

        if isinstance(loaded, dict):
            loaded_map = cast(dict[str, Any], loaded)
            cases_obj = loaded_map.get("cases")
            if not isinstance(cases_obj, list):
                raise ConfigError(
                    f"Golden set mapping in {path} must contain a 'cases' list.",
                    code="ONECH_EVALS_GOLDEN_INVALID",
                )
            raw_items = cast(list[Any], cases_obj)
        elif isinstance(loaded, list):
            raw_items = cast(list[Any], loaded)
        else:
            raise ConfigError(
                f"Golden set file {path} must contain a list of cases or a mapping with 'cases'.",
                code="ONECH_EVALS_GOLDEN_INVALID",
            )
    else:
        raw_items = list(path_or_cases)

    cases: list[GoldenCase] = []
    for item in raw_items:
        if isinstance(item, GoldenCase):
            cases.append(item)
        elif isinstance(item, Mapping):
            cases.append(GoldenCase.model_validate(dict(cast(Mapping[str, Any], item))))
        else:
            raise ConfigError(
                f"Invalid golden case entry of type {type(item).__name__}.",
                code="ONECH_EVALS_GOLDEN_INVALID",
            )
    return cases


def _compute_report_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(canonical).hexdigest()}"


def _evaluate_single_case(
    case: GoldenCase,
    evaluator: Callable[[GoldenCase], Any],
    *,
    judge_client: LlmClient | None,
    tenant_id: str,
    judge_task: str,
    judge_model_id: str | None,
) -> CaseEvalResult:
    raw = evaluator(case)

    if isinstance(raw, CaseEvalResult):
        return raw

    if isinstance(raw, bool):
        return CaseEvalResult(
            case_id=case.case_id,
            language=case.language,
            passed=raw,
            score=1.0 if raw else 0.0,
            output=raw,
            cost_usd=0.0,
        )

    if isinstance(raw, tuple):
        raw_tuple = cast(tuple[Any, ...], raw)
        if (
            len(raw_tuple) == 2
            and not isinstance(raw_tuple[1], bool)
            and isinstance(raw_tuple[1], (int, float))
        ):
            first, second = raw_tuple[0], float(raw_tuple[1])
            if isinstance(first, bool):
                return CaseEvalResult(
                    case_id=case.case_id,
                    language=case.language,
                    passed=first,
                    score=1.0 if first else 0.0,
                    output=first,
                    cost_usd=second,
                )
            candidate_output: Any = first
            base_cost = second
        else:
            candidate_output = raw_tuple
            base_cost = 0.0
    else:
        candidate_output = raw
        base_cost = 0.0

    if judge_client is not None:
        judge_prompt = (
            f"Language: {case.language}\n"
            f"Input: {case.input_text}\n"
            f"Expected: {json.dumps(case.expected, ensure_ascii=False, sort_keys=True)}\n"
            f"Actual: {json.dumps(candidate_output, ensure_ascii=False, sort_keys=True)}"
        )
        verdict_res = judge_client.extract(
            judge_prompt,
            _JudgeVerdict,
            tenant_id=tenant_id,
            task=judge_task,
            model_id=judge_model_id,
            instructions=(
                "Grade whether the Actual output satisfies the Expected reference for the given Input. "
                "Return JSON with boolean 'passed', numeric 'score' in [0, 1], and brief 'rationale'."
            ),
        )
        verdict = verdict_res.data
        total_case_cost = base_cost + verdict_res.response.cost_usd
        return CaseEvalResult(
            case_id=case.case_id,
            language=case.language,
            passed=verdict.passed,
            score=verdict.score,
            output=candidate_output,
            cost_usd=total_case_cost,
            rationale=verdict.rationale or None,
        )

    matched = bool(candidate_output == case.expected)
    return CaseEvalResult(
        case_id=case.case_id,
        language=case.language,
        passed=matched,
        score=1.0 if matched else 0.0,
        output=candidate_output,
        cost_usd=base_cost,
    )


def run_eval(
    cases: Sequence[GoldenCase],
    evaluator: Callable[[GoldenCase], Any],
    *,
    pass_rate_gate: float = 0.9,
    max_cost_usd_per_case: float = 0.05,
    judge_client: LlmClient | None = None,
    tenant_id: str = "eval",
    judge_task: str = "extract",
    judge_model_id: str | None = None,
    output_path: Path | str | None = None,
) -> EvalReport:
    """Execute golden-set evaluation, enforce Wilson 95% CI + cost gates, and emit `EvalReport`."""
    results = [
        _evaluate_single_case(
            case,
            evaluator,
            judge_client=judge_client,
            tenant_id=tenant_id,
            judge_task=judge_task,
            judge_model_id=judge_model_id,
        )
        for case in cases
    ]

    total = len(results)
    passed_cases = sum(1 for r in results if r.passed)
    pass_rate = (passed_cases / total) if total > 0 else 0.0
    ci95_low = wilson_lower_bound(passed_cases, total)
    total_cost = round(sum(r.cost_usd for r in results), 10)
    cost_per_case = (total_cost / total) if total > 0 else 0.0

    gate_passed = (
        total > 0 and ci95_low >= pass_rate_gate and cost_per_case <= max_cost_usd_per_case
    )

    body_for_hash: dict[str, Any] = {
        "schema_version": "onech.eval-report/1",
        "total_cases": total,
        "passed_cases": passed_cases,
        "pass_rate": pass_rate,
        "wilson_ci95_low": ci95_low,
        "pass_rate_gate": pass_rate_gate,
        "total_cost_usd": total_cost,
        "cost_usd_per_case": cost_per_case,
        "max_cost_usd_per_case": max_cost_usd_per_case,
        "passed": gate_passed,
        "cases": [r.model_dump(mode="json") for r in results],
    }
    content_hash = _compute_report_hash(body_for_hash)

    report = EvalReport(
        total_cases=total,
        passed_cases=passed_cases,
        pass_rate=pass_rate,
        wilson_ci95_low=ci95_low,
        pass_rate_gate=pass_rate_gate,
        total_cost_usd=total_cost,
        cost_usd_per_case=cost_per_case,
        max_cost_usd_per_case=max_cost_usd_per_case,
        passed=gate_passed,
        cases=results,
        content_hash=content_hash,
    )

    if output_path is not None:
        report.write_report(output_path)

    return report
