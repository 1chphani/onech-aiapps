"""L1 Unit Tests for F2b-PRICING (offline fallback, live override, and 30-day staleness gate)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from onech.aiapps.compose.pricing import estimate_monthly_cost, resolve_pricing
from onech.aiapps.errors import ExitCode, PolicyViolationError


class _FakeLivePricing:
    def fetch_live_rates(self, region: str) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "region": region,
            "captured_at": "2026-11-29T01:00:00Z",
            "currency": "USD",
            "models_per_1m_tokens_usd": {
                "anthropic.claude-sonnet-5": {"input": 3.0, "output": 15.0}
            },
            "services_monthly_usd": {"lambda": {"low": 10.0, "high": 50.0}},
        }


class _FailingLivePricing:
    def fetch_live_rates(self, region: str) -> dict[str, Any]:
        raise RuntimeError(f"SCP denied pricing API from {region}")


def test_offline_snapshot_fallback_and_cost_estimate() -> None:
    res = resolve_pricing("ap-southeast-1", today=date(2026, 12, 10))
    assert res.pricing_source == "snapshot_fallback"
    assert res.stale_warning is None
    assert res.pricing_hash.startswith("sha256:")

    cost = estimate_monthly_cost(["rds_pg_18", "lambda", "bedrock"], res)
    assert cost["low"] > 0
    assert cost["high"] >= cost["low"]
    assert "snapshot_fallback:ap-southeast-1" in cost["basis"]


def test_live_client_used_and_falls_back_on_scp_error() -> None:
    live = resolve_pricing(
        "ap-southeast-1", live_client=_FakeLivePricing(), today=date(2026, 11, 29)
    )
    assert live.pricing_source == "live"

    fallback = resolve_pricing(
        "ap-southeast-1", live_client=_FailingLivePricing(), today=date(2026, 11, 29)
    )
    assert fallback.pricing_source == "snapshot_fallback"


def test_stale_snapshot_fails_strict_but_warns_or_overrides_on_deploy() -> None:
    stale_day = date(2027, 1, 15)  # 47 days > 30
    with pytest.raises(PolicyViolationError) as exc_info:
        resolve_pricing("ap-southeast-1", today=stale_day, strict=True)
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_STALE_PRICING"

    # Deploy hotfix override succeeds with warning
    res = resolve_pricing("ap-southeast-1", today=stale_day, strict=True, allow_stale_pricing=True)
    assert res.stale_warning is not None
    assert res.age_days == 47
