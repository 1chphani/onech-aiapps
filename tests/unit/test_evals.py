"""Unit tests for `onech.aiapps.evals` (`M11-EVALS`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from onech.aiapps.config.models import LlmConfig, LlmModelSpec, LlmQuota
from onech.aiapps.evals import (
    GoldenCase,
    golden_set,
    run_eval,
    wilson_lower_bound,
)
from onech.aiapps.llm import LlmClient


def test_wilson_lower_bound_accuracy_and_edge_cases() -> None:
    assert wilson_lower_bound(0, 0) == 0.0
    assert wilson_lower_bound(0, 100) == 0.0

    # 100/100 -> 100 / (100 + 1.959964^2) ~= 0.96300
    ci_100 = wilson_lower_bound(100, 100)
    assert ci_100 == pytest.approx(0.963004, abs=1e-4)

    # 95/100 -> ~= 0.88823
    ci_95 = wilson_lower_bound(95, 100)
    assert ci_95 == pytest.approx(0.88823, abs=1e-4)

    # Small N (e.g. 5/5) has raw pass_rate = 1.0, yet Wilson 95% CI lower bound (~0.5655) < 0.90!
    ci_small = wilson_lower_bound(5, 5)
    assert ci_small == pytest.approx(0.56551, abs=1e-4)
    assert ci_small < 0.9

    with pytest.raises(ValueError):
        wilson_lower_bound(6, 5)
    with pytest.raises(ValueError):
        wilson_lower_bound(-1, 5)


def test_small_n_fails_wilson_gate_even_with_perfect_raw_pass_rate() -> None:
    cases = golden_set(
        [
            {"case_id": f"c_{i}", "language": "en", "input_text": f"q{i}", "expected": f"a{i}"}
            for i in range(10)
        ]
    )
    report = run_eval(cases, lambda c: c.expected, pass_rate_gate=0.9)
    assert report.pass_rate == 1.0
    assert report.wilson_ci95_low < 0.9
    assert report.passed is False


def test_large_n_passes_wilson_and_emits_deterministic_report_json(tmp_path: Path) -> None:
    yaml_path = tmp_path / "golden.yaml"
    cases_payload = [
        {
            "case_id": f"case_{i:03d}",
            "language": "en",
            "input_text": f"in-{i}",
            "expected": f"out-{i}",
        }
        for i in range(100)
    ]
    yaml_path.write_text(
        "cases:\n"
        + "".join(
            f"  - case_id: {c['case_id']}\n    language: en\n    input_text: {c['input_text']}\n    expected: {c['expected']}\n"
            for c in cases_payload
        ),
        encoding="utf-8",
    )

    loaded = golden_set(yaml_path)
    assert len(loaded) == 100

    out1 = tmp_path / "report1.json"
    out2 = tmp_path / "report2.json"

    r1 = run_eval(loaded, lambda c: c.expected, pass_rate_gate=0.9, output_path=out1)
    r2 = run_eval(loaded, lambda c: c.expected, pass_rate_gate=0.9, output_path=out2)

    assert r1.passed is True
    assert r1.wilson_ci95_low >= 0.9
    assert r1.content_hash.startswith("sha256:")
    assert r1.content_hash == r2.content_hash
    assert out1.read_text(encoding="utf-8") == out2.read_text(encoding="utf-8")

    # Verify JSON loader path as well
    json_path = tmp_path / "golden.json"
    json_path.write_text(json.dumps(cases_payload[:5]), encoding="utf-8")
    assert len(golden_set(json_path)) == 5


def test_cost_gate_failure() -> None:
    cases = [
        GoldenCase(case_id=f"c_{i}", language="en", input_text=f"in-{i}", expected="ok")
        for i in range(50)
    ]
    # All 50 pass (Wilson CI ~0.928 >= 0.90), but cost_usd_per_case = 0.08 > max 0.05
    report = run_eval(
        cases,
        lambda _c: (True, 0.08),
        pass_rate_gate=0.9,
        max_cost_usd_per_case=0.05,
    )
    assert report.wilson_ci95_low >= 0.9
    assert report.cost_usd_per_case == pytest.approx(0.08)
    assert report.passed is False


def test_calibrated_judge_via_mock_llm_client() -> None:
    class FakeJudgeRuntime:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def converse(self, **kwargs: Any) -> dict[str, Any]:
            self.calls.append(kwargs)
            verdict = {
                "passed": True,
                "score": 0.98,
                "rationale": "Matches expected ASEAN invoice policy.",
            }
            return {
                "output": {
                    "message": {"role": "assistant", "content": [{"text": json.dumps(verdict)}]}
                },
                "stopReason": "end_turn",
                "usage": {"inputTokens": 400, "outputTokens": 60, "totalTokens": 460},
            }

    runtime = FakeJudgeRuntime()
    cfg = LlmConfig(
        inference="in_region",
        sensitive="in_region",
        models={"extract": LlmModelSpec(id="anthropic.claude-sonnet-5")},
        quota=LlmQuota(enforce="server", tag="tenant_id"),
    )
    judge_client = LlmClient(llm_config=cfg, bedrock_runtime_client=runtime)

    cases = [
        GoldenCase(
            case_id="judge_1",
            language="th",
            input_text="นโยบายคืนสินค้า?",
            expected="30 days return policy",
        ),
        GoldenCase(
            case_id="judge_2",
            language="vi",
            input_text="Chính sách đổi trả?",
            expected="30 days return policy",
        ),
    ]

    report = run_eval(
        cases,
        lambda _c: "Customers may return items within 30 days.",
        pass_rate_gate=0.3,
        max_cost_usd_per_case=0.05,
        judge_client=judge_client,
        tenant_id="t_eval_judge",
    )

    assert len(runtime.calls) == 2
    assert report.total_cases == 2
    assert report.passed_cases == 2
    assert report.cost_usd_per_case > 0.0
    assert report.cases[0].rationale == "Matches expected ASEAN invoice policy."
    assert report.passed is True
