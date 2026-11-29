"""Stage 3 read-only preflight verification (`onech.aiapps.preflight`)."""

from __future__ import annotations

from onech.aiapps.preflight.checks import (
    PREFLIGHT_SCHEMA,
    CheckResult,
    CheckStatus,
    PreflightMode,
    PreflightProbe,
    PreflightReport,
    StaticPreflightProbe,
    run_preflight,
)

__all__ = [
    "PREFLIGHT_SCHEMA",
    "CheckResult",
    "CheckStatus",
    "PreflightMode",
    "PreflightProbe",
    "PreflightReport",
    "StaticPreflightProbe",
    "run_preflight",
]
