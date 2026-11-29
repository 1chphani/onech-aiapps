"""Unit tests for `onech.aiapps.preflight` (F8-PREFLIGHT, 10 offline-testable checks)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from onech.aiapps.config.models import OnechConfig, PolicyConfig
from onech.aiapps.errors import ExitCode
from onech.aiapps.preflight import (
    PREFLIGHT_SCHEMA,
    PreflightProbe,
    StaticPreflightProbe,
    run_preflight,
)

EXPECTED_CHECK_IDS = (
    "preflight.sts_account",
    "preflight.region_snapshot",
    "preflight.bedrock_models",
    "preflight.kms_key",
    "preflight.secrets",
    "preflight.service_quotas",
    "preflight.vpc_network",
    "preflight.auth_idp",
    "preflight.external_connectors",
    "preflight.pricing_freshness",
)


def _base_config_dict(**overrides: Any) -> dict[str, Any]:
    aiapps: dict[str, Any] = {
        "profile": "standard",
        "region": "ap-southeast-1",
        "llm": {
            "models": {
                "chat": {"id": "anthropic.claude-sonnet-5"},
            }
        },
        "apps": [{"recipe": "website-chatbot"}],
    }
    aiapps.update(overrides)
    return {
        "version": 1,
        "customer": "acme",
        "account_id": "123456789012",
        "aiapps": aiapps,
    }


def _make_config(**overrides: Any) -> OnechConfig:
    return OnechConfig.model_validate(_base_config_dict(**overrides))


def test_preflight_all_ten_checks_pass_greenfield() -> None:
    cfg = _make_config()
    probe = StaticPreflightProbe(caller_account_id="123456789012")
    assert isinstance(probe, PreflightProbe)

    report = run_preflight(
        cfg,
        probe,
        environment={},
        today=date(2026, 12, 1),
    )

    assert report.schema == PREFLIGHT_SCHEMA
    assert report.passed is True
    assert report.exit_code == int(ExitCode.OK)
    assert tuple(c.check_id for c in report.checks) == EXPECTED_CHECK_IDS
    assert report.content_hash.startswith("sha256:")

    by_id = {c.check_id: c for c in report.checks}
    assert by_id["preflight.sts_account"].status == "pass"
    assert by_id["preflight.region_snapshot"].status == "pass"
    assert by_id["preflight.bedrock_models"].status == "pass"
    assert by_id["preflight.kms_key"].status == "skip"
    assert by_id["preflight.secrets"].status == "skip"
    assert by_id["preflight.service_quotas"].status == "pass"
    assert by_id["preflight.vpc_network"].status == "skip"
    assert "doctor" in by_id["preflight.vpc_network"].detail.lower()
    assert by_id["preflight.auth_idp"].status == "skip"
    assert by_id["preflight.external_connectors"].status == "skip"
    assert by_id["preflight.pricing_freshness"].status == "pass"

    # Deterministic JSON & content_hash across repeated runs
    report2 = run_preflight(cfg, probe, environment={}, today=date(2026, 12, 1))
    assert report.content_hash == report2.content_hash
    assert report.to_json() == report2.to_json()


def test_preflight_all_optional_checks_activated_pass() -> None:
    kms_arn = "arn:aws:kms:ap-southeast-1:123456789012:key/00000000-0000-0000-0000-000000000001"
    sap_secret_ref = "arn:aws:secretsmanager:ap-southeast-1:123456789012:secret:acme/sap-endpoint"  # pragma: allowlist secret
    idp_issuer = "https://login.microsoftonline.com/acme-tenant/v2.0"

    cfg = _make_config(
        storage={"kms_key_arn": kms_arn},
        sap={
            "kind": "s4_odata",
            "write_mode": "prefill",
            "base_url_secret": sap_secret_ref,
        },
        auth={
            "mode": "cognito_federated",
            "idp": {"type": "oidc", "issuer": idp_issuer},
        },
        knowledge={"embed": "cohere.embed-multilingual-v3"},
    )
    probe = StaticPreflightProbe(
        caller_account_id="123456789012",
        kms_keys={kms_arn: True},
        existing_secrets=frozenset({sap_secret_ref}),
        reachable_idp_issuers=frozenset({idp_issuer}),
        reachable_connectors=frozenset({"sap"}),
    )
    env = {
        "network": {
            "vpc_id": "vpc-0a1b2c3d4e",
            "private_subnet_ids": ["subnet-00112233", "subnet-44556677"],
        }
    }

    report = run_preflight(cfg, probe, environment=env, today=date(2026, 12, 1))
    assert report.passed is True
    assert report.exit_code == 0
    for check in report.checks:
        assert check.status == "pass", f"Expected {check.check_id} to pass, got {check}"


def test_preflight_vpc_greenfield_skip_vs_existing_vpc_probe() -> None:
    cfg = _make_config()

    # Greenfield: no vpc_id -> Check 7 skipped even if probe.vpc_ok is False
    failing_vpc_probe = StaticPreflightProbe(vpc_ok=False, vpc_detail="VPC unreachable")
    greenfield = run_preflight(cfg, failing_vpc_probe, environment={}, today=date(2026, 12, 1))
    by_id_gf = {c.check_id: c for c in greenfield.checks}
    assert by_id_gf["preflight.vpc_network"].status == "skip"
    assert greenfield.passed is True
    assert greenfield.exit_code == 0

    # Existing VPC supplied -> Check 7 runs and fails when probe reports not ok
    brownfield = run_preflight(
        cfg,
        failing_vpc_probe,
        environment={"network": {"vpc_id": "vpc-0123456789"}},
        today=date(2026, 12, 1),
    )
    by_id_bf = {c.check_id: c for c in brownfield.checks}
    assert by_id_bf["preflight.vpc_network"].status == "fail"
    assert brownfield.passed is False
    assert brownfield.exit_code == int(ExitCode.UNHEALTHY)


def test_preflight_pricing_freshness_strict_vs_deploy_and_override(tmp_path: Path) -> None:
    # Create a pricing snapshot older than 30 days relative to today=2027-02-01
    pricing_dir = tmp_path / "pricing"
    pricing_dir.mkdir()
    (pricing_dir / "ap-southeast-1.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "region": "ap-southeast-1",
                "captured_at": "2026-11-01T00:00:00Z",
                "models_per_1m_tokens_usd": {},
                "services_monthly_usd": {},
            }
        ),
        encoding="utf-8",
    )

    cfg = _make_config()
    probe = StaticPreflightProbe()
    stale_today = date(2027, 2, 1)

    # 1. Strict mode fails on >30d stale pricing
    strict_report = run_preflight(
        cfg,
        probe,
        mode="strict",
        pricing_dir=pricing_dir,
        today=stale_today,
    )
    by_id_strict = {c.check_id: c for c in strict_report.checks}
    assert by_id_strict["preflight.pricing_freshness"].status == "fail"
    assert strict_report.passed is False
    assert strict_report.exit_code == int(ExitCode.UNHEALTHY)

    # 2. Deploy mode warns (non-deadlocking) and exits 0
    deploy_report = run_preflight(
        cfg,
        probe,
        mode="deploy",
        pricing_dir=pricing_dir,
        today=stale_today,
    )
    by_id_deploy = {c.check_id: c for c in deploy_report.checks}
    assert by_id_deploy["preflight.pricing_freshness"].status == "warn"
    assert deploy_report.passed is True
    assert deploy_report.exit_code == int(ExitCode.OK)

    # 3. Strict mode with allow_stale_pricing=True warns (non-deadlocking) and exits 0
    override_report = run_preflight(
        cfg,
        probe,
        mode="strict",
        allow_stale_pricing=True,
        pricing_dir=pricing_dir,
        today=stale_today,
    )
    by_id_override = {c.check_id: c for c in override_report.checks}
    assert by_id_override["preflight.pricing_freshness"].status == "warn"
    assert override_report.passed is True
    assert override_report.exit_code == int(ExitCode.OK)


@pytest.mark.parametrize(
    ("fault", "expected_check_id"),
    [
        ("wrong_sts_account", "preflight.sts_account"),
        ("missing_secret", "preflight.secrets"),
        ("blocked_bedrock_model", "preflight.bedrock_models"),
        ("inaccessible_bedrock_model", "preflight.bedrock_models"),
        ("disabled_kms_key", "preflight.kms_key"),
        ("insufficient_quota", "preflight.service_quotas"),
        ("unreachable_idp", "preflight.auth_idp"),
        ("unreachable_sap", "preflight.external_connectors"),
    ],
)
def test_preflight_negative_fault_injection_exits_6(fault: str, expected_check_id: str) -> None:
    kms_arn = "arn:aws:kms:ap-southeast-1:123456789012:key/00000000-0000-0000-0000-000000000002"
    sap_secret_ref = "arn:aws:secretsmanager:ap-southeast-1:123456789012:secret:acme/missing-sap"  # pragma: allowlist secret
    idp_issuer = "https://idp.example.com/oauth2"

    cfg = _make_config()
    probe = StaticPreflightProbe()
    policy = PolicyConfig(data_residency="region_only")

    if fault == "wrong_sts_account":
        probe = StaticPreflightProbe(caller_account_id="999999999999")
    elif fault == "missing_secret":
        cfg = _make_config(
            sap={
                "kind": "s4_odata",
                "write_mode": "prefill",
                "base_url_secret": sap_secret_ref,
            }
        )
        probe = StaticPreflightProbe(
            existing_secrets=frozenset(),
            reachable_connectors=frozenset({"sap"}),
        )
    elif fault == "blocked_bedrock_model":
        cfg = _make_config(
            llm={"models": {"chat": {"id": "global.anthropic.claude-sonnet-5"}}},
        )
        probe = StaticPreflightProbe(
            accessible_bedrock_models=frozenset({"global.anthropic.claude-sonnet-5"})
        )
    elif fault == "inaccessible_bedrock_model":
        probe = StaticPreflightProbe(accessible_bedrock_models=frozenset())
    elif fault == "disabled_kms_key":
        cfg = _make_config(storage={"kms_key_arn": kms_arn})
        probe = StaticPreflightProbe(kms_keys={kms_arn: False})
    elif fault == "insufficient_quota":
        probe = StaticPreflightProbe(
            service_quotas={
                "bedrock": {"ok": False, "detail": "TPM limit 0"},
                "lambda": {"ok": True, "headroom_pct": 90.0},
                "rds_pg_18": {"ok": True, "headroom_pct": 90.0},
            }
        )
    elif fault == "unreachable_idp":
        cfg = _make_config(
            auth={
                "mode": "oidc_direct_api",
                "idp": {"type": "oidc", "issuer": idp_issuer},
            }
        )
        probe = StaticPreflightProbe(reachable_idp_issuers=frozenset())
    elif fault == "unreachable_sap":
        cfg = _make_config(
            sap={
                "kind": "s4_odata",
                "write_mode": "prefill",
                "base_url_secret": sap_secret_ref,
            }
        )
        probe = StaticPreflightProbe(
            existing_secrets=frozenset({sap_secret_ref}),
            reachable_connectors=frozenset(),
        )

    report = run_preflight(cfg, probe, policy=policy, today=date(2026, 12, 1))
    by_id = {c.check_id: c for c in report.checks}
    assert by_id[expected_check_id].status == "fail"
    assert report.passed is False
    assert report.exit_code == int(ExitCode.UNHEALTHY)
