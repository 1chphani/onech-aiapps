"""Region snapshot loading and Bedrock-only / residency / EOL validation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from onech.aiapps.errors import ExitCode, OnechError, PolicyViolationError, ResidencyError

__all__ = [
    "DEFAULT_EOL_WINDOW_DAYS",
    "GuardrailEntry",
    "ModelEntry",
    "RegionSnapshot",
    "default_regions_dir",
    "load_region_snapshot",
    "normalize_data_residency",
    "validate_bedrock_only",
    "validate_guardrail_policy",
    "validate_model_policy",
]

DEFAULT_EOL_WINDOW_DAYS = 60

_NON_BEDROCK_PREFIXES = (
    "openai/",
    "gpt-",
    "o1-",
    "o3-",
    "gemini-",
    "models/gemini",
    "jev-",
    "typesafe/",
    "azure/",
    "vertex/",
)


@dataclass(frozen=True)
class ModelEntry:
    model_id: str
    provider: str
    route: str  # in_region | geo_apac | global
    origin: str  # us | ca | cn | ...
    opt_in_required: bool
    eol_date: date | None


@dataclass(frozen=True)
class GuardrailEntry:
    tier: str
    profile_id: str
    route: str
    languages: tuple[str, ...]
    eol_date: date | None


@dataclass(frozen=True)
class RegionSnapshot:
    region: str
    verified_at: str
    services: frozenset[str]
    models: dict[str, ModelEntry]
    guardrails: dict[str, GuardrailEntry]


def default_regions_dir() -> Path:
    """Locate the repository-level `regions/` directory."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "regions"
        if candidate.is_dir():
            return candidate
    return Path.cwd() / "regions"


def _parse_optional_date(raw: str | None) -> date | None:
    if raw is None:
        return None
    return date.fromisoformat(raw)


def load_region_snapshot(
    region: str,
    *,
    region_dir: Path | None = None,
) -> RegionSnapshot:
    """Load `regions/<region>.json` into a typed immutable `RegionSnapshot`."""
    base = region_dir if region_dir is not None else default_regions_dir()
    path = base / f"{region}.json"
    if not path.is_file():
        raise OnechError(
            f"Region snapshot not found for region {region!r} at {path}.",
            code="ONECH_REGION_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation=f"Add regions/{region}.json or select a supported region such as ap-southeast-1.",
            doc_path="docs/spec.md",
        )
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    models: dict[str, ModelEntry] = {}
    for mid, mdata in raw.get("models", {}).items():
        models[mid] = ModelEntry(
            model_id=mid,
            provider=str(mdata["provider"]),
            route=str(mdata["route"]),
            origin=str(mdata["origin"]),
            opt_in_required=bool(mdata.get("opt_in_required", False)),
            eol_date=_parse_optional_date(mdata.get("eol_date")),
        )
    guardrails: dict[str, GuardrailEntry] = {}
    for tier, gdata in raw.get("guardrails", {}).items():
        guardrails[tier] = GuardrailEntry(
            tier=tier,
            profile_id=str(gdata["profile_id"]),
            route=str(gdata["route"]),
            languages=tuple(gdata.get("languages", [])),
            eol_date=_parse_optional_date(gdata.get("eol_date")),
        )
    return RegionSnapshot(
        region=str(raw["region"]),
        verified_at=str(raw["verified_at"]),
        services=frozenset(raw.get("services", [])),
        models=models,
        guardrails=guardrails,
    )


def normalize_data_residency(data_residency: str, region: str) -> str:
    """Normalize legacy `sg_only` alias to `region_only` when `region == 'ap-southeast-1'`."""
    if data_residency == "sg_only":
        if region != "ap-southeast-1":
            raise ResidencyError(
                f"Legacy data_residency='sg_only' is only valid for region 'ap-southeast-1', got {region!r}.",
                code="ONECH_RESIDENCY_ALIAS_INVALID",
                valid_values=["region_only", "apac", "global"],
                remediation="Use data_residency: region_only for non-Singapore regions.",
            )
        return "region_only"
    if data_residency not in {"region_only", "apac", "global"}:
        raise ResidencyError(
            f"Unsupported data_residency {data_residency!r}.",
            code="ONECH_RESIDENCY_INVALID",
            valid_values=["region_only", "sg_only", "apac", "global"],
            remediation="Set policy.data_residency to region_only, apac, or global.",
        )
    return data_residency


def validate_bedrock_only(model_id: str, snapshot: RegionSnapshot) -> ModelEntry:
    """Enforce AWS Bedrock-only runtime models present in the verified region snapshot."""
    lower = model_id.lower()
    if any(lower.startswith(prefix) for prefix in _NON_BEDROCK_PREFIXES):
        raise ResidencyError(
            f"Non-Bedrock model {model_id!r} is forbidden in customer runtime stacks.",
            code="ONECH_BEDROCK_ONLY_VIOLATION",
            valid_values=sorted(snapshot.models.keys()),
            remediation="Use an AWS Bedrock model ID verified in regions/<region>.json.",
        )
    entry = snapshot.models.get(model_id)
    if entry is None or entry.provider != "bedrock":
        raise ResidencyError(
            f"Model {model_id!r} is not a verified AWS Bedrock model in {snapshot.region}.",
            code="ONECH_BEDROCK_ONLY_VIOLATION",
            valid_values=sorted(snapshot.models.keys()),
            remediation=f"Select a verified Bedrock model from regions/{snapshot.region}.json.",
        )
    return entry


def validate_model_policy(
    task: str,
    model_id: str,
    *,
    region: str,
    data_residency: str,
    sector: str = "general",
    geo_allowed: list[str] | tuple[str, ...] = (),
    judge_models_allowed: list[str] | tuple[str, ...] = (),
    models_signed_opt_in: list[str] | tuple[str, ...] = (),
    models_with_transfer_assessment: list[str] | tuple[str, ...] = (),
    snapshot: RegionSnapshot | None = None,
    today: date | None = None,
    eol_window_days: int = DEFAULT_EOL_WINDOW_DAYS,
) -> ModelEntry:
    """Validate a task's Bedrock model against region snapshot, residency, sector, and 60-day EOL gate."""
    snap = snapshot if snapshot is not None else load_region_snapshot(region)
    residency = normalize_data_residency(data_residency, region)
    entry = validate_bedrock_only(model_id, snap)

    # 1. 60-day EOL gate
    ref_date = today if today is not None else date.today()
    if entry.eol_date is not None:
        days_left = (entry.eol_date - ref_date).days
        if days_left <= eol_window_days:
            raise PolicyViolationError(
                f"Model {model_id!r} reaches EOL on {entry.eol_date.isoformat()} ({days_left}d <= {eol_window_days}d window).",
                code="ONECH_MODEL_EOL",
                valid_values=[m for m, e in sorted(snap.models.items()) if e.eol_date is None],
                remediation="Migrate to a non-EOL Bedrock model in regions/<region>.json.",
            )

    # 2. Chinese-origin / opt-in model governance
    if entry.origin == "cn" and sector in {"bfsi", "public_sector"}:
        raise ResidencyError(
            f"Chinese-origin model {model_id!r} is unconditionally forbidden for sector {sector!r}.",
            code="ONECH_CN_MODEL_FORBIDDEN_SECTOR",
            remediation="Select a non-CN Bedrock model (e.g. anthropic.claude-sonnet-5).",
        )
    if (entry.origin == "cn" or entry.opt_in_required) and model_id not in models_signed_opt_in:
        raise ResidencyError(
            f"Model {model_id!r} requires explicit customer opt-in in policy.models_signed_opt_in.",
            code="ONECH_CN_MODEL_OPT_IN_REQUIRED",
            remediation=f"Add {model_id!r} to policy.yaml#models_signed_opt_in with customer sign-off.",
        )

    # 3. Residency route checks
    if residency == "region_only":
        if entry.route == "global":
            raise ResidencyError(
                f"Global inference model {model_id!r} is forbidden under data_residency='region_only'.",
                code="ONECH_GLOBAL_INFERENCE_FORBIDDEN",
                valid_values=[m for m, e in sorted(snap.models.items()) if e.route == "in_region"],
                remediation="Use an in-region Bedrock model (e.g. anthropic.claude-sonnet-5).",
            )
        if entry.route == "geo_apac":
            if task not in geo_allowed:
                raise ResidencyError(
                    f"APAC geo model {model_id!r} for task {task!r} is not allowed under data_residency='region_only' without geo_allowed.",
                    code="ONECH_GEO_INFERENCE_FORBIDDEN",
                    valid_values=["judge", "guardrails"],
                    remediation=f"Add {task!r} to policy.yaml#geo_allowed or select an in-region model.",
                )
            if task == "judge" and model_id not in judge_models_allowed:
                raise ResidencyError(
                    f"Judge model {model_id!r} is not listed in policy.judge_models_allowed.",
                    code="ONECH_JUDGE_MODEL_NOT_ALLOWED",
                    valid_values=list(judge_models_allowed),
                    remediation=f"Add {model_id!r} to policy.yaml#judge_models_allowed.",
                )
    elif (
        residency == "apac"
        and entry.route == "global"
        and model_id not in models_with_transfer_assessment
    ):
        raise ResidencyError(
            f"Global model {model_id!r} under data_residency='apac' requires a transfer assessment.",
            code="ONECH_TRANSFER_ASSESSMENT_REQUIRED",
            remediation=f"Add {model_id!r} to policy.yaml#models_with_transfer_assessment or use an APAC/in-region model.",
        )

    return entry


def validate_guardrail_policy(
    tier: str,
    *,
    region: str,
    data_residency: str,
    geo_allowed: list[str] | tuple[str, ...] = (),
    snapshot: RegionSnapshot | None = None,
    today: date | None = None,
    eol_window_days: int = DEFAULT_EOL_WINDOW_DAYS,
) -> GuardrailEntry:
    """Validate Bedrock Guardrails tier (`classic` vs `standard` APAC geo) against residency and EOL."""
    snap = snapshot if snapshot is not None else load_region_snapshot(region)
    residency = normalize_data_residency(data_residency, region)
    entry = snap.guardrails.get(tier)
    if entry is None:
        raise ResidencyError(
            f"Unknown guardrail tier {tier!r} in region {region!r}.",
            code="ONECH_GUARDRAIL_INVALID",
            valid_values=sorted(snap.guardrails.keys()),
            remediation="Set guardrails.tier to 'classic' or 'standard'.",
        )
    ref_date = today if today is not None else date.today()
    if entry.eol_date is not None:
        days_left = (entry.eol_date - ref_date).days
        if days_left <= eol_window_days:
            raise PolicyViolationError(
                f"Guardrail tier {tier!r} ({entry.profile_id}) reaches EOL on {entry.eol_date.isoformat()} ({days_left}d <= {eol_window_days}d window).",
                code="ONECH_GUARDRAIL_EOL",
                remediation="Migrate to a supported Bedrock Guardrails tier.",
            )
    if residency == "region_only" and entry.route == "geo_apac" and "guardrails" not in geo_allowed:
        raise ResidencyError(
            f"Standard-tier Guardrails ({entry.profile_id}) uses APAC geo routing and requires 'guardrails' in policy.geo_allowed under region_only.",
            code="ONECH_GEO_GUARDRAILS_FORBIDDEN",
            valid_values=["classic"],
            remediation="Use guardrails.tier: classic (in-region) or add 'guardrails' to policy.yaml#geo_allowed.",
        )
    return entry
