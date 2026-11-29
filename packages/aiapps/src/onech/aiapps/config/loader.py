"""Configuration loader with YAML safe_load, environment overlays, and residency validation."""

from __future__ import annotations

from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any, cast

import yaml
from pydantic import ValidationError

from onech.aiapps.config.models import OnechConfig, PolicyConfig
from onech.aiapps.config.profiles import validate_profile_rules
from onech.aiapps.config.region import (
    load_region_snapshot,
    validate_guardrail_policy,
    validate_model_policy,
)
from onech.aiapps.errors import ConfigError, ExitCode, OnechError

__all__ = [
    "deep_merge",
    "load",
    "validate_config",
]


def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Pure recursive dict merge where `overlay` overrides `base`."""
    merged: dict[str, Any] = deepcopy(base)
    for key, val in overlay.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(val, dict):
            merged[key] = deep_merge(
                cast(dict[str, Any], merged[key]),
                cast(dict[str, Any], val),
            )
        else:
            merged[key] = deepcopy(val)
    return merged


def validate_config(
    raw: dict[str, Any],
    *,
    env: str | None = None,
    policy: PolicyConfig | None = None,
    region_dir: Path | None = None,
    today: date | None = None,
) -> OnechConfig:
    """Apply optional `environments.<env>` overlay, validate Pydantic schema, and check region/policy rules."""
    data = deepcopy(raw)
    data.pop("_provenance", None)

    aiapps_raw = data.get("aiapps")
    if env is not None:
        if not isinstance(aiapps_raw, dict):
            raise ConfigError("Missing 'aiapps' section in onech.yaml.")
        aiapps_map = cast(dict[str, Any], aiapps_raw)
        envs_raw = aiapps_map.get("environments")
        if not isinstance(envs_raw, dict) or env not in envs_raw:
            available = (
                sorted(str(k) for k in cast(dict[str, Any], envs_raw))
                if isinstance(envs_raw, dict)
                else []
            )
            raise ConfigError(
                f"Environment overlay {env!r} not found in aiapps.environments.",
                code="ONECH_ENV_NOT_FOUND",
                valid_values=available,
                remediation=f"Add environments.{env} to onech.yaml or omit --env.",
            )
        envs_map = cast(dict[str, Any], envs_raw)
        overlay_raw = envs_map[env]
        if not isinstance(overlay_raw, dict):
            raise ConfigError(f"Environment overlay environments.{env} must be a mapping.")
        data["aiapps"] = deep_merge(aiapps_map, cast(dict[str, Any], overlay_raw))

    try:
        cfg = OnechConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(
            f"onech.yaml validation failed: {exc.error_count()} error(s) — {exc.errors()[0]['msg']}",
            code="ONECH_CONFIG_INVALID",
            remediation="Fix the invalid fields in onech.yaml to match contracts/v1/onech.schema.json.",
            doc_path="docs/spec.md",
        ) from exc

    validate_profile_rules(cfg.aiapps.profile, cfg.aiapps.hardened)

    pol = policy if policy is not None else PolicyConfig()
    snapshot = load_region_snapshot(cfg.aiapps.region, region_dir=region_dir)

    for task, model_spec in cfg.aiapps.llm.models.items():
        validate_model_policy(
            task,
            model_spec.id,
            region=cfg.aiapps.region,
            data_residency=pol.data_residency,
            sector=pol.sector,
            geo_allowed=pol.geo_allowed,
            judge_models_allowed=pol.judge_models_allowed,
            models_signed_opt_in=pol.models_signed_opt_in,
            models_with_transfer_assessment=pol.models_with_transfer_assessment,
            snapshot=snapshot,
            today=today,
        )

    if cfg.aiapps.knowledge is not None:
        validate_model_policy(
            "embed",
            cfg.aiapps.knowledge.embed,
            region=cfg.aiapps.region,
            data_residency=pol.data_residency,
            sector=pol.sector,
            geo_allowed=pol.geo_allowed,
            judge_models_allowed=pol.judge_models_allowed,
            models_signed_opt_in=pol.models_signed_opt_in,
            models_with_transfer_assessment=pol.models_with_transfer_assessment,
            snapshot=snapshot,
            today=today,
        )

    if cfg.aiapps.guardrails is not None:
        validate_guardrail_policy(
            cfg.aiapps.guardrails.tier,
            region=cfg.aiapps.region,
            data_residency=pol.data_residency,
            geo_allowed=pol.geo_allowed,
            snapshot=snapshot,
            today=today,
        )

    return cfg


def load(
    path: str | Path,
    *,
    env: str | None = None,
    policy: PolicyConfig | None = None,
    region_dir: Path | None = None,
    today: date | None = None,
) -> OnechConfig:
    """Load and strictly validate `onech.yaml` from disk."""
    cfg_path = Path(path)
    if not cfg_path.is_file():
        raise OnechError(
            f"Configuration file not found: {cfg_path}",
            code="ONECH_CONFIG_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation="Pass a valid --config path or run `onech aiapps compose` first.",
        )
    try:
        parsed: Any = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(
            f"Malformed YAML in {cfg_path}: {exc}",
            code="ONECH_YAML_PARSE_ERROR",
            remediation="Fix the YAML syntax error and re-run validation.",
        ) from exc

    if not isinstance(parsed, dict):
        raise ConfigError(f"Expected top-level YAML mapping in {cfg_path}.")

    return validate_config(
        cast(dict[str, Any], parsed),
        env=env,
        policy=policy,
        region_dir=region_dir,
        today=today,
    )
