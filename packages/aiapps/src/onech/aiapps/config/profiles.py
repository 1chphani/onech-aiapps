"""Profile defaults (`standard`, `budget`, `strict`) and hardened overlay guard."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from onech.aiapps.errors import PolicyViolationError

__all__ = [
    "PROFILE_DEFAULTS",
    "profile_defaults",
    "validate_profile_rules",
]

PROFILE_DEFAULTS: dict[str, dict[str, Any]] = {
    "standard": {
        "tenancy": {"mode": "pooled", "byoa": False},
        "db": {"engine": "aurora_pg_serverless_v2", "min_acu": 0.5, "max_acu": 4, "proxy": False},
        "llm": {
            "inference": "in_region",
            "sensitive": "in_region",
            "models": {
                "chat": {"id": "anthropic.claude-sonnet-5", "budget_usd_per_unit": 0.02},
                "extract": {"id": "anthropic.claude-sonnet-5", "budget_usd_per_unit": 0.01},
            },
        },
        "auth": {"mode": "cognito_native", "mfa": "optional"},
        "guardrails": {"tier": "classic"},
        "observability": {"log_retention_days": 90, "pii": "redact"},
    },
    "budget": {
        "tenancy": {"mode": "pooled", "byoa": False},
        "db": {"engine": "rds_pg_18", "instance_class": "db.t4g.small", "multi_az": False},
        "llm": {
            "inference": "geo",
            "sensitive": "in_region",
            "models": {
                "chat": {"id": "apac.amazon.nova-lite-v1:0", "budget_usd_per_unit": 0.002},
                "extract": {"id": "apac.amazon.nova-pro-v1:0", "budget_usd_per_unit": 0.005},
            },
        },
        "auth": {"mode": "cognito_native", "mfa": "optional"},
        "guardrails": {"tier": "classic"},
        "observability": {"log_retention_days": 30, "pii": "redact"},
    },
    "strict": {
        "tenancy": {"mode": "pooled", "byoa": False},
        "db": {
            "engine": "aurora_pg_serverless_v2",
            "min_acu": 0.5,
            "max_acu": 8,
            "proxy": False,
            "multi_az": True,
        },
        "llm": {
            "inference": "in_region",
            "sensitive": "in_region",
            "models": {
                "chat": {"id": "anthropic.claude-sonnet-5", "budget_usd_per_unit": 0.02},
                "extract": {"id": "anthropic.claude-sonnet-5", "budget_usd_per_unit": 0.01},
            },
        },
        "auth": {"mode": "cognito_native", "mfa": "required"},
        "guardrails": {"tier": "classic"},
        "observability": {"log_retention_days": 365, "pii": "redact"},
    },
}


def profile_defaults(profile: str) -> dict[str, Any]:
    """Return a fresh copy of defaults for `standard`, `budget`, or `strict`."""
    if profile not in PROFILE_DEFAULTS:
        raise PolicyViolationError(
            f"Unknown profile {profile!r}.",
            code="ONECH_PROFILE_INVALID",
            valid_values=sorted(PROFILE_DEFAULTS.keys()),
            remediation="Set aiapps.profile to standard, budget, or strict.",
        )
    return deepcopy(PROFILE_DEFAULTS[profile])


def validate_profile_rules(profile: str, hardened: bool) -> None:
    """Reject `hardened: true` unless `profile == 'strict'` (exit 10)."""
    if hardened and profile != "strict":
        raise PolicyViolationError(
            f"hardened=true is only allowed when profile='strict' (got profile={profile!r}).",
            code="ONECH_HARDENED_REQUIRES_STRICT",
            valid_values=["strict"],
            remediation="Set aiapps.profile: strict or set aiapps.hardened: false.",
            doc_path="docs/spec.md",
        )
