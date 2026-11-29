"""L1 Unit Tests for F2-REGIONS & F3-CONFIG (residency, Bedrock-only, EOL, profiles, overlays, Money)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator

from onech.aiapps.config import (
    Money,
    OnechConfig,
    PolicyConfig,
    load,
    load_region_snapshot,
    normalize_data_residency,
    profile_defaults,
    validate_config,
    validate_guardrail_policy,
    validate_model_policy,
)
from onech.aiapps.errors import ConfigError, ExitCode, PolicyViolationError, ResidencyError


def _base_onech_dict() -> dict[str, Any]:
    return {
        "version": 1,
        "customer": "acme",
        "account_id": "123456789012",
        "aiapps": {
            "profile": "standard",
            "hardened": False,
            "region": "ap-southeast-1",
            "tenancy": {"mode": "pooled", "byoa": False},
            "llm": {
                "inference": "in_region",
                "models": {
                    "chat": {"id": "anthropic.claude-sonnet-5", "budget_usd_per_unit": 0.02},
                },
            },
            "auth": {"mode": "cognito_native"},
            "db": {"engine": "rds_pg_18"},
            "guardrails": {"tier": "classic"},
            "apps": [{"recipe": "doc-ai-erp", "review": "required"}],
            "environments": {
                "dev": {"db": {"engine": "rds_pg_18", "multi_az": False}},
                "prod": {"db": {"engine": "aurora_pg_serverless_v2", "multi_az": True}},
            },
        },
    }


def test_region_snapshot_contains_gate0_verified_models() -> None:
    snap = load_region_snapshot("ap-southeast-1")
    for model_id in (
        "anthropic.claude-sonnet-5",
        "anthropic.claude-sonnet-5-5",
        "apac.amazon.nova-pro-v1:0",
        "apac.amazon.nova-lite-v1:0",
        "cohere.embed-multilingual-v3",
        "moonshotai.kimi-k3",
        "moonshotai.kimi-k3.1",
    ):
        assert model_id in snap.models


def test_pooled_control_plane_default_and_schema_roundtrip(repo_root: Path) -> None:
    cfg = validate_config(_base_onech_dict())
    assert cfg.aiapps.tenancy.mode == "pooled"
    assert cfg.aiapps.tenancy.byoa is False
    assert cfg.aiapps.auth.mode == "cognito_native"

    schema = json.loads((repo_root / "contracts/v1/onech.schema.json").read_text(encoding="utf-8"))
    dumped = cfg.model_dump(mode="json", exclude_none=True)
    Draft202012Validator(schema).validate(dumped)


def test_extra_forbid_rejects_unknown_keys() -> None:
    bad = _base_onech_dict()
    bad["aiapps"]["unknown_phase2_key"] = True
    with pytest.raises(ConfigError) as exc_info:
        validate_config(bad)
    assert exc_info.value.exit_code == ExitCode.USAGE


def test_hardened_requires_strict_profile() -> None:
    for prof in ("standard", "budget"):
        bad = _base_onech_dict()
        bad["aiapps"]["profile"] = prof
        bad["aiapps"]["hardened"] = True
        with pytest.raises(PolicyViolationError) as exc_info:
            validate_config(bad)
        assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT

    ok = _base_onech_dict()
    ok["aiapps"]["profile"] = "strict"
    ok["aiapps"]["hardened"] = True
    assert validate_config(ok).aiapps.hardened is True


def test_sg_only_alias_normalizes_for_singapore_only() -> None:
    assert normalize_data_residency("sg_only", "ap-southeast-1") == "region_only"
    with pytest.raises(ResidencyError) as exc_info:
        normalize_data_residency("sg_only", "us-east-1")
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT


@pytest.mark.parametrize("bad_model", ["gpt-5", "openai/gpt-4o", "gemini-2.5-pro", "jev-latest"])
def test_bedrock_only_rejects_non_bedrock_models(bad_model: str) -> None:
    with pytest.raises(ResidencyError) as exc_info:
        validate_model_policy(
            "chat",
            bad_model,
            region="ap-southeast-1",
            data_residency="global",
        )
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_BEDROCK_ONLY_VIOLATION"


@pytest.mark.parametrize("residency", ["region_only", "sg_only"])
def test_region_only_rejects_global_models_and_unapproved_geo(residency: str) -> None:
    with pytest.raises(ResidencyError) as exc_info:
        validate_model_policy(
            "chat",
            "global.anthropic.claude-haiku-5-5",
            region="ap-southeast-1",
            data_residency=residency,
        )
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT

    # Nova Pro APAC geo rejected for judge unless geo_allowed includes "judge"
    with pytest.raises(ResidencyError):
        validate_model_policy(
            "judge",
            "apac.amazon.nova-pro-v1:0",
            region="ap-southeast-1",
            data_residency=residency,
            geo_allowed=(),
        )

    # Allowed when geo_allowed includes "judge"
    entry = validate_model_policy(
        "judge",
        "apac.amazon.nova-pro-v1:0",
        region="ap-southeast-1",
        data_residency=residency,
        geo_allowed=("judge",),
        judge_models_allowed=("apac.amazon.nova-pro-v1:0",),
    )
    assert entry.route == "geo_apac"


def test_standard_guardrails_requires_geo_allowed_under_region_only() -> None:
    with pytest.raises(ResidencyError):
        validate_guardrail_policy(
            "standard",
            region="ap-southeast-1",
            data_residency="region_only",
            geo_allowed=(),
        )
    entry = validate_guardrail_policy(
        "standard",
        region="ap-southeast-1",
        data_residency="region_only",
        geo_allowed=("guardrails",),
    )
    assert entry.profile_id == "apac.guardrail.v1:0"


def test_chinese_origin_model_opt_in_and_bfsi_public_sector_block() -> None:
    # Blocked without opt-in
    with pytest.raises(ResidencyError) as exc_info:
        validate_model_policy(
            "chat",
            "moonshotai.kimi-k3",
            region="ap-southeast-1",
            data_residency="region_only",
            sector="general",
        )
    assert exc_info.value.code == "ONECH_CN_MODEL_OPT_IN_REQUIRED"

    # Allowed for general with opt-in
    entry = validate_model_policy(
        "chat",
        "moonshotai.kimi-k3",
        region="ap-southeast-1",
        data_residency="region_only",
        sector="general",
        models_signed_opt_in=("moonshotai.kimi-k3",),
    )
    assert entry.origin == "cn"

    # Unconditionally blocked for bfsi & public_sector even with opt-in
    for sector in ("bfsi", "public_sector"):
        with pytest.raises(ResidencyError) as exc_info:
            validate_model_policy(
                "chat",
                "moonshotai.kimi-k3",
                region="ap-southeast-1",
                data_residency="region_only",
                sector=sector,
                models_signed_opt_in=("moonshotai.kimi-k3",),
            )
        assert exc_info.value.code == "ONECH_CN_MODEL_FORBIDDEN_SECTOR"


def test_60_day_model_eol_gate(tmp_path: Path) -> None:
    snap_data = json.loads(
        (Path(__file__).resolve().parents[2] / "regions/ap-southeast-1.json").read_text("utf-8")
    )
    snap_data["models"]["anthropic.claude-sonnet-5"]["eol_date"] = "2027-01-15"
    (tmp_path / "ap-southeast-1.json").write_text(json.dumps(snap_data), encoding="utf-8")

    snap = load_region_snapshot("ap-southeast-1", region_dir=tmp_path)
    with pytest.raises(PolicyViolationError) as exc_info:
        validate_model_policy(
            "chat",
            "anthropic.claude-sonnet-5",
            region="ap-southeast-1",
            data_residency="region_only",
            snapshot=snap,
            today=date(2026, 12, 1),  # 45 days <= 60
        )
    assert exc_info.value.code == "ONECH_MODEL_EOL"


def test_loader_environment_overlay_and_money_codec(tmp_path: Path) -> None:
    cfg_file = tmp_path / "onech.yaml"
    cfg_file.write_text(yaml.safe_dump(_base_onech_dict()), encoding="utf-8")

    prod = load(cfg_file, env="prod", policy=PolicyConfig(data_residency="region_only"))
    assert prod.aiapps.db.engine == "aurora_pg_serverless_v2"
    assert prod.aiapps.db.multi_az is True

    assert profile_defaults("standard")["tenancy"]["mode"] == "pooled"
    assert OnechConfig.export_json_schema()["title"] == "OnechConfig"

    sgd = Money.from_major(Decimal("128.40"), "SGD")
    assert sgd.minor == 12840
    assert sgd.to_major() == Decimal("128.40")

    idr = Money.from_major("150000", "IDR")
    assert idr.minor == 150000
    assert idr.decimals == 0
    assert idr.to_major() == Decimal("150000")


def test_knowledge_embed_enforces_bedrock_only_and_residency() -> None:
    bad_global = _base_onech_dict()
    bad_global["aiapps"]["knowledge"] = {"vectors": "pgvector", "embed": "global.cohere.embed-v4"}
    with pytest.raises(ResidencyError) as exc_info:
        validate_config(bad_global, policy=PolicyConfig(data_residency="region_only"))
    assert exc_info.value.code == "ONECH_GLOBAL_INFERENCE_FORBIDDEN"

    bad_openai = _base_onech_dict()
    bad_openai["aiapps"]["knowledge"] = {
        "vectors": "pgvector",
        "embed": "openai/text-embedding-3-large",
    }
    with pytest.raises(ResidencyError) as exc_info:
        validate_config(bad_openai, policy=PolicyConfig(data_residency="global"))
    assert exc_info.value.code == "ONECH_BEDROCK_ONLY_VIOLATION"

    ok = _base_onech_dict()
    ok["aiapps"]["knowledge"] = {
        "vectors": "pgvector",
        "embed": "cohere.embed-multilingual-v3",
    }
    assert (
        validate_config(ok, policy=PolicyConfig(data_residency="region_only")).aiapps.knowledge
        is not None
    )


def test_empty_judge_models_allowed_fails_closed() -> None:
    with pytest.raises(ResidencyError) as exc_info:
        validate_model_policy(
            "judge",
            "apac.amazon.nova-pro-v1:0",
            region="ap-southeast-1",
            data_residency="region_only",
            geo_allowed=("judge",),
            judge_models_allowed=(),
        )
    assert exc_info.value.code == "ONECH_JUDGE_MODEL_NOT_ALLOWED"
