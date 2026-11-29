"""L1 Compose 14-case edge-case matrix, orphan/waiver invariants, and Hypothesis property tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jsonschema import Draft202012Validator

from onech.aiapps.compose import compose_solution
from onech.aiapps.deps import find_orphans, waive_leaf, why_leaf
from onech.aiapps.errors import ConfigError, ExitCode, OnechError, PolicyViolationError

FIXED_CLOCK = lambda: datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)  # noqa: E731


def _base_customer(region: str = "ap-southeast-1", sector: str = "general") -> dict[str, Any]:
    return {
        "customer_id": "acme-sg",
        "name": "Acme Pte Ltd",
        "aws_account_id": "123456789012",
        "region": region,
        "sector": sector,
    }


def _base_environment(
    *,
    region: str = "ap-southeast-1",
    include_network: bool = True,
) -> dict[str, Any]:
    env: dict[str, Any] = {
        "region": region,
        "aws_account_id": "123456789012",
        "discovery_method": "questionnaire",
        "bedrock_models_available": ["anthropic.claude-sonnet-5"],
        "_source": {
            "region": "questionnaire",
            "aws_account_id": "questionnaire",
            "bedrock_models_available": "questionnaire",
        },
    }
    if include_network:
        env["network"] = {
            "vpc_id": "vpc-0123456789abcdef0",
            "private_subnet_ids": ["subnet-0aaa1111", "subnet-0bbb2222"],
            "egress": "network_firewall",
        }
        env["_source"]["network"] = "questionnaire"
        env["_source"]["network.vpc_id"] = "questionnaire"
        env["_source"]["network.private_subnet_ids"] = "questionnaire"
        env["_source"]["network.egress"] = "questionnaire"
    return env


def _base_policy(
    *,
    data_residency: str = "region_only",
    sector: str = "general",
    geo_allowed: list[str] | None = None,
    judge_models_allowed: list[str] | None = None,
    models_signed_opt_in: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "data_residency": data_residency,
        "sector": sector,
        "geo_allowed": geo_allowed or [],
        "judge_models_allowed": judge_models_allowed or [],
        "models_signed_opt_in": models_signed_opt_in or [],
        "models_with_transfer_assessment": [],
    }


def _base_requirements(
    *,
    include_repo: bool = True,
    visibility: str = "private",
    include_sap: bool = False,
    profile: str = "standard",
    hardened: bool = False,
    execution_model: str = "bounded_dag",
    ai_enabled: bool = True,
    cloud: str = "aws",
    evals_tier: str = "production",
) -> dict[str, Any]:
    req: dict[str, Any] = {
        "apps": [{"recipe": "doc-ai-erp", "review": "required"}],
        "languages": ["en"],
        "profile": profile,
        "hardened": hardened,
        "execution_model": execution_model,
        "ai_enabled": ai_enabled,
        "cloud": cloud,
        "evals_tier": evals_tier,
    }
    if include_repo:
        req["repo"] = {
            "provider": "github",
            "url": "https://github.com/acme-sg/doc-ai-erp",
            "owner": "acme-sg",
            "visibility": visibility,
            "default_branch": "main",
        }
    if include_sap:
        req["integrations"] = {
            "sap": {
                "kind": "s4_odata",
                "write_mode": "prefill",
                "base_url_secret": "arn:aws:secretsmanager:ap-southeast-1:123456789012:secret:sap",  # pragma: allowlist secret
            }
        }
    return req


def _validate_schema(repo_root: Path, schema_name: str, payload: dict[str, Any]) -> None:
    schema = json.loads((repo_root / "contracts/v1" / schema_name).read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(payload)


# ---------------------------------------------------------------------------
# 14-case L1 Compose Edge-Case Matrix
# ---------------------------------------------------------------------------


def test_case01_complete_inputs_exit_0_and_all_5_artifacts(tmp_path: Path, repo_root: Path) -> None:
    res = compose_solution(
        _base_requirements(),
        _base_environment(),
        _base_policy(),
        _base_customer(),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.OK
    assert res.onech_config is not None
    assert res.deps_graph is not None
    assert res.bom is not None
    assert res.gaps is not None
    assert res.gaps["blocking_count"] == 0
    assert res.gaps["gaps"] == []
    assert set(res.written_files) == {
        "onech.yaml",
        "deps.json",
        "bom.json",
        "gaps.yaml",
        "composition.md",
    }
    for fname in res.written_files:
        assert (tmp_path / fname).is_file()

    # Defaults: pooled ControlPlane tenancy + cognito_native auth
    assert res.onech_config["aiapps"]["tenancy"]["mode"] == "pooled"
    assert res.onech_config["aiapps"]["auth"]["mode"] == "cognito_native"

    _validate_schema(repo_root, "onech.schema.json", res.onech_config)
    _validate_schema(repo_root, "deps.schema.json", res.deps_graph)
    _validate_schema(repo_root, "bom.schema.json", res.bom)
    _validate_schema(repo_root, "gaps.schema.json", res.gaps)


def test_case02_missing_repo_exits_11_with_pre_generate_gap(tmp_path: Path) -> None:
    res = compose_solution(
        _base_requirements(include_repo=False),
        _base_environment(),
        _base_policy(),
        _base_customer(),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.GAPS_FOUND
    assert res.gaps is not None
    assert res.gaps["blocking_count"] == 1
    assert res.gaps["gaps"][0]["leaf_id"] == "leaf.repo.target"
    assert res.gaps["gaps"][0]["phase"] == "pre_generate"
    assert (tmp_path / "onech.yaml").is_file()
    assert (tmp_path / "gaps.yaml").is_file()


def test_case03_missing_network_exits_11_and_never_defaults_network(tmp_path: Path) -> None:
    res = compose_solution(
        _base_requirements(),
        _base_environment(include_network=False),
        _base_policy(),
        _base_customer(),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.GAPS_FOUND
    assert res.onech_config is not None
    assert "network" not in res.onech_config["aiapps"]
    assert res.gaps is not None
    gap_ids = {g["leaf_id"] for g in res.gaps["gaps"]}
    assert {"leaf.network.vpc", "leaf.network.subnets", "leaf.network.egress"} <= gap_ids


def test_case04_public_repo_exits_10_and_writes_only_composition_md(tmp_path: Path) -> None:
    res = compose_solution(
        _base_requirements(visibility="public"),
        _base_environment(),
        _base_policy(),
        _base_customer(),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.POLICY_CONFLICT
    assert res.onech_config is None
    assert res.written_files == ("composition.md",)
    assert (tmp_path / "composition.md").is_file()
    assert not (tmp_path / "onech.yaml").exists()
    assert not (tmp_path / "deps.json").exists()


@pytest.mark.parametrize("exec_model", ["open_ended", "autonomous_loop", "dynamic_plan"])
def test_case05_unbounded_workflow_exits_10_only_composition_md(
    tmp_path: Path, exec_model: str
) -> None:
    res = compose_solution(
        _base_requirements(execution_model=exec_model),
        _base_environment(),
        _base_policy(),
        _base_customer(),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.POLICY_CONFLICT
    assert res.written_files == ("composition.md",)
    assert not (tmp_path / "onech.yaml").exists()


def test_case06_ai_disabled_exits_10(tmp_path: Path) -> None:
    res = compose_solution(
        _base_requirements(ai_enabled=False),
        _base_environment(),
        _base_policy(),
        _base_customer(),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.POLICY_CONFLICT
    assert not (tmp_path / "onech.yaml").exists()


def test_case07_non_aws_cloud_exits_10(tmp_path: Path) -> None:
    res = compose_solution(
        _base_requirements(cloud="gcp"),
        _base_environment(),
        _base_policy(),
        _base_customer(),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.POLICY_CONFLICT
    assert not (tmp_path / "onech.yaml").exists()


def test_case08_poc_evals_on_prod_exits_10(tmp_path: Path) -> None:
    res = compose_solution(
        _base_requirements(evals_tier="poc"),
        _base_environment(),
        _base_policy(),
        _base_customer(),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.POLICY_CONFLICT
    assert not (tmp_path / "onech.yaml").exists()


def test_case09_hardened_requires_strict_profile(tmp_path: Path) -> None:
    res = compose_solution(
        _base_requirements(profile="standard", hardened=True),
        _base_environment(),
        _base_policy(),
        _base_customer(),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.POLICY_CONFLICT
    assert not (tmp_path / "onech.yaml").exists()


def test_case10_global_model_under_region_only_exits_10(tmp_path: Path) -> None:
    res = compose_solution(
        _base_requirements(),
        _base_environment(),
        _base_policy(data_residency="region_only"),
        _base_customer(),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
        model_overrides={"chat": "global.anthropic.claude-sonnet-5"},
    )
    assert res.exit_code == ExitCode.POLICY_CONFLICT
    assert res.conflict_error is not None
    assert res.conflict_error.code == "ONECH_GLOBAL_INFERENCE_FORBIDDEN"
    assert not (tmp_path / "onech.yaml").exists()


@pytest.mark.parametrize("sector", ["bfsi", "public_sector"])
def test_case11_cn_model_forbidden_for_bfsi_and_public_sector(tmp_path: Path, sector: str) -> None:
    res = compose_solution(
        _base_requirements(),
        _base_environment(),
        _base_policy(
            sector=sector,
            models_signed_opt_in=["moonshotai.kimi-k2.5"],
        ),
        _base_customer(sector=sector),
        out_dir=tmp_path,
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.POLICY_CONFLICT
    assert res.conflict_error is not None
    assert res.conflict_error.code == "ONECH_CN_MODEL_FORBIDDEN_SECTOR"
    assert not (tmp_path / "onech.yaml").exists()


def test_case12_sg_only_alias_normalizes_for_ap_southeast_1_and_fails_elsewhere(
    tmp_path: Path,
) -> None:
    ok_res = compose_solution(
        _base_requirements(),
        _base_environment(region="ap-southeast-1"),
        _base_policy(data_residency="sg_only"),
        _base_customer(region="ap-southeast-1"),
        out_dir=tmp_path / "sg",
        clock=FIXED_CLOCK,
    )
    assert ok_res.exit_code == ExitCode.OK

    bad_res = compose_solution(
        _base_requirements(),
        _base_environment(region="us-east-1"),
        _base_policy(data_residency="sg_only"),
        _base_customer(region="us-east-1"),
        out_dir=tmp_path / "us",
        clock=FIXED_CLOCK,
    )
    assert bad_res.exit_code == ExitCode.POLICY_CONFLICT
    assert not (tmp_path / "us" / "onech.yaml").exists()


def test_case13_nothing_without_requirement_sap_and_orphans_and_waivers() -> None:
    # No SAP requirement => zero SAP nodes/leaves and no aiapps.sap
    res = compose_solution(
        _base_requirements(include_sap=False),
        _base_environment(),
        _base_policy(),
        _base_customer(),
        clock=FIXED_CLOCK,
    )
    assert res.exit_code == ExitCode.OK
    assert res.onech_config is not None
    assert res.deps_graph is not None
    assert "sap" not in res.onech_config["aiapps"]
    assert all("sap" not in n["id"] for n in res.deps_graph["nodes"])
    assert all("sap" not in lf["id"] for lf in res.deps_graph["leaves"])
    assert find_orphans(res.onech_config, res.deps_graph) == []

    # Injecting unrequired `sap:` fails orphan check unless escape_hatch is declared
    mutated = json.loads(json.dumps(res.onech_config))
    mutated["aiapps"]["sap"] = {"kind": "s4_odata", "write_mode": "prefill"}
    assert find_orphans(mutated, res.deps_graph) == ["aiapps.sap"]

    mutated["aiapps"]["escape_hatches"] = [
        {
            "id": "eh-sap",
            "requirement_id": "req.custom.sap",
            "resource_type": "aiapps.sap",
            "reason": "Temporary migration bridge",
        }
    ]
    assert find_orphans(mutated, res.deps_graph) == []

    # Waiving residency / security tagged leaves is refused (exit 10)
    with pytest.raises(PolicyViolationError) as exc_info:
        waive_leaf(res.deps_graph, "leaf.network.egress", by="alice", reason="test")
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT

    with pytest.raises(PolicyViolationError):
        waive_leaf(res.deps_graph, "leaf.network.vpc", by="alice", reason="test")

    # Non-protected leaf can be waived and provenance traced via why_leaf
    waived = waive_leaf(
        res.deps_graph,
        "leaf.data.golden_set",
        by="alice",
        reason="Delivered in sprint 2",
        now=FIXED_CLOCK(),
    )
    target = next(lf for lf in waived["leaves"] if lf["id"] == "leaf.data.golden_set")
    assert target["status"] == "waived"
    assert target["waiver"]["by"] == "alice"

    trace = why_leaf(res.deps_graph, "leaf.repo.target")
    assert "core.repo" in trace["capabilities"]
    assert "req.app.doc-ai-erp" in trace["requirements"]


def test_case14_aws_execution_env_refuses_context_exit_12(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AWS_EXECUTION_ENV", "AWS_Lambda_python3.14")
    with pytest.raises(OnechError) as exc_info:
        compose_solution(
            _base_requirements(),
            _base_environment(),
            _base_policy(),
            _base_customer(),
            out_dir=tmp_path,
            clock=FIXED_CLOCK,
        )
    assert exc_info.value.exit_code == ExitCode.REFUSED_CONTEXT
    assert list(tmp_path.iterdir()) == []


def test_malformed_input_raises_config_error_exit_64(tmp_path: Path) -> None:
    bad_req: dict[str, Any] = {"apps": [], "languages": ["en"]}
    with pytest.raises(ConfigError) as exc_info:
        compose_solution(
            bad_req,
            _base_environment(),
            _base_policy(),
            _base_customer(),
            out_dir=tmp_path,
            clock=FIXED_CLOCK,
        )
    assert exc_info.value.exit_code == ExitCode.USAGE
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# Hypothesis Property Tests: Idempotency & Order-Independence
# ---------------------------------------------------------------------------

_RECIPES = st.sampled_from(["doc-ai-erp", "website-chatbot", "rag-helpdesk", "kyc", "reconcile"])
_LANGS = st.sampled_from(["en", "th", "vi", "ms", "id", "zh"])
_PROFILES = st.sampled_from(["standard", "budget", "strict"])


@settings(max_examples=25, deadline=None)
@given(
    recipes=st.lists(_RECIPES, min_size=1, max_size=4, unique=True),
    languages=st.lists(_LANGS, min_size=1, max_size=4, unique=True),
    profile=_PROFILES,
    include_repo=st.booleans(),
    include_network=st.booleans(),
)
def test_hypothesis_compose_idempotent_and_order_independent(
    recipes: list[str],
    languages: list[str],
    profile: str,
    include_repo: bool,
    include_network: bool,
) -> None:
    apps_a = [{"recipe": r, "review": "required"} for r in recipes]
    apps_b = list(reversed(apps_a))
    langs_b = list(reversed(languages))

    req_a = _base_requirements(include_repo=include_repo, profile=profile)
    req_a["apps"] = apps_a
    req_a["languages"] = languages

    req_b = _base_requirements(include_repo=include_repo, profile=profile)
    req_b["apps"] = apps_b
    req_b["languages"] = langs_b

    env = _base_environment(include_network=include_network)
    pol = _base_policy()
    cust = _base_customer()

    res_1 = compose_solution(req_a, env, pol, cust, clock=FIXED_CLOCK)
    res_2 = compose_solution(req_a, env, pol, cust, clock=FIXED_CLOCK)
    res_rev = compose_solution(req_b, env, pol, cust, clock=FIXED_CLOCK)

    # Idempotency
    assert res_1.exit_code == res_2.exit_code
    assert res_1.content_hash == res_2.content_hash
    assert res_1.onech_config == res_2.onech_config
    assert res_1.deps_graph == res_2.deps_graph
    assert res_1.composition_md == res_2.composition_md

    # Order-independence
    assert res_1.exit_code == res_rev.exit_code
    assert res_1.content_hash == res_rev.content_hash
    assert res_1.onech_config == res_rev.onech_config
    assert res_1.deps_graph == res_rev.deps_graph
    assert res_1.bom == res_rev.bom
    assert res_1.gaps == res_rev.gaps
    assert res_1.composition_md == res_rev.composition_md
