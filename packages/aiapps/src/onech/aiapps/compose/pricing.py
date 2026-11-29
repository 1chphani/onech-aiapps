"""Live AWS Price List resolver with offline snapshot fallback and 30-day staleness gate."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol

from onech.aiapps.errors import ExitCode, OnechError, PolicyViolationError

__all__ = [
    "MAX_SNAPSHOT_AGE_DAYS",
    "PricingClient",
    "PricingResolution",
    "default_pricing_dir",
    "estimate_monthly_cost",
    "resolve_pricing",
]

MAX_SNAPSHOT_AGE_DAYS = 30


class PricingClient(Protocol):
    """Protocol for live AWS Price List API fetcher (`pricing:GetProducts`)."""

    def fetch_live_rates(self, region: str) -> dict[str, Any]: ...


@dataclass(frozen=True)
class PricingResolution:
    region: str
    pricing_source: str  # live | snapshot_fallback
    captured_at: str
    pricing_hash: str
    age_days: int
    stale_warning: str | None
    models_per_1m_tokens_usd: dict[str, dict[str, float]]
    services_monthly_usd: dict[str, dict[str, float]]


def default_pricing_dir() -> Path:
    """Locate the repository-level `pricing/` directory."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "pricing"
        if candidate.is_dir():
            return candidate
    return Path.cwd() / "pricing"


def _canonical_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def _parse_date(iso_ts: str) -> date:
    cleaned = iso_ts.replace("Z", "+00:00")
    return datetime.fromisoformat(cleaned).date()


def resolve_pricing(
    region: str,
    *,
    live_client: PricingClient | None = None,
    pricing_dir: Path | None = None,
    today: date | None = None,
    strict: bool = False,
    allow_stale_pricing: bool = False,
) -> PricingResolution:
    """Resolve pricing from live AWS Price List API or offline `pricing/<region>.json` snapshot."""
    ref_date = today if today is not None else date.today()
    raw_opt: dict[str, Any] | None = None
    pricing_source = "snapshot_fallback"

    if live_client is not None:
        try:
            raw_opt = live_client.fetch_live_rates(region)
            pricing_source = "live"
        except Exception:
            raw_opt = None

    if raw_opt is None:
        base = pricing_dir if pricing_dir is not None else default_pricing_dir()
        path = base / f"{region}.json"
        if not path.is_file():
            raise OnechError(
                f"Pricing snapshot not found for region {region!r} at {path}.",
                code="ONECH_PRICING_NOT_FOUND",
                exit_code=ExitCode.NOT_FOUND,
                remediation=f"Run `onech aiapps pricing sync --region {region}` or provide pricing/{region}.json.",
                doc_path="docs/spec.md",
            )
        loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        raw = loaded
        pricing_source = "snapshot_fallback"
    else:
        raw = raw_opt

    captured_at = str(raw["captured_at"])
    age_days = max(0, (ref_date - _parse_date(captured_at)).days)
    stale_warning: str | None = None

    if age_days > MAX_SNAPSHOT_AGE_DAYS:
        msg = (
            f"Pricing snapshot for {region} is {age_days} days old "
            f"(> {MAX_SNAPSHOT_AGE_DAYS}-day limit; captured_at={captured_at})."
        )
        if strict and not allow_stale_pricing:
            raise PolicyViolationError(
                msg,
                code="ONECH_STALE_PRICING",
                remediation=f"Run `onech aiapps pricing sync --region {region}` or pass --allow-stale-pricing on emergency deploy.",
                doc_path="docs/spec.md",
            )
        stale_warning = msg

    return PricingResolution(
        region=str(raw["region"]),
        pricing_source=pricing_source,
        captured_at=captured_at,
        pricing_hash=_canonical_hash(raw),
        age_days=age_days,
        stale_warning=stale_warning,
        models_per_1m_tokens_usd=raw.get("models_per_1m_tokens_usd", {}),
        services_monthly_usd=raw.get("services_monthly_usd", {}),
    )


def estimate_monthly_cost(
    services: list[str] | tuple[str, ...],
    pricing: PricingResolution,
) -> dict[str, Any]:
    """Compute deterministic monthly USD cost range `{low, high, basis}` for `bom.json`."""
    low = 0.0
    high = 0.0
    for svc in sorted(set(services)):
        rate = pricing.services_monthly_usd.get(svc)
        if rate is not None:
            low += float(rate["low"])
            high += float(rate["high"])
    return {
        "low": round(low, 2),
        "high": round(high, 2),
        "basis": f"{pricing.pricing_source}:{pricing.region}:{pricing.captured_at[:10]}",
    }
