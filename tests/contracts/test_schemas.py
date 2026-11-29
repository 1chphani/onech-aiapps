"""L1 Contract Tests for all 12 Draft 2020-12 JSON Schemas under contracts/v1/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

EXPECTED_SCHEMAS = {
    "bom.schema.json",
    "cli-envelope.schema.json",
    "customer.schema.json",
    "deps.schema.json",
    "environment.schema.json",
    "error.schema.json",
    "gaps.schema.json",
    "onech.schema.json",
    "policy.schema.json",
    "requirements.schema.json",
    "state.schema.json",
    "step.schema.json",
}

SHA256_SAMPLE = "a" * 64


def _build_registry(contracts_dir: Path) -> Registry[Any]:
    resources: list[tuple[str, Resource[Any]]] = []
    for schema_path in sorted(contracts_dir.glob("*.schema.json")):
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        res = Resource.from_contents(schema)
        resources.append((schema["$id"], res))
        resources.append((schema_path.name, res))
    return Registry().with_resources(resources)


def _validator(contracts_dir: Path, name: str) -> Draft202012Validator:
    schema = json.loads((contracts_dir / name).read_text(encoding="utf-8"))
    return Draft202012Validator(schema, registry=_build_registry(contracts_dir))


def _valid_fixtures() -> dict[str, dict[str, Any]]:
    return {
        "onech.schema.json": {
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
                    "models": {"chat": {"id": "anthropic.claude-sonnet-5"}},
                },
                "auth": {"mode": "cognito_native"},
                "db": {"engine": "rds_pg_18"},
                "apps": [{"recipe": "doc-ai-erp", "review": "required"}],
            },
        },
        "requirements.schema.json": {
            "apps": [{"recipe": "doc-ai-erp", "review": "required"}],
            "languages": ["en", "th"],
        },
        "environment.schema.json": {
            "region": "ap-southeast-1",
            "aws_account_id": "123456789012",
            "discovery_method": "questionnaire",
            "_source": {"region": "questionnaire"},
        },
        "policy.schema.json": {
            "data_residency": "region_only",
            "sector": "bfsi",
            "geo_allowed": ["judge", "guardrails"],
            "judge_models_allowed": ["apac.amazon.nova-pro-v1:0"],
            "models_signed_opt_in": [],
            "models_with_transfer_assessment": [],
        },
        "customer.schema.json": {
            "customer_id": "acme-sg",
            "name": "Acme Pte Ltd",
            "aws_account_id": "123456789012",
            "region": "ap-southeast-1",
            "sector": "general",
        },
        "deps.schema.json": {
            "schema": "onech.deps/1",
            "nodes": [
                {
                    "id": "req.docai",
                    "kind": "requirement",
                    "label": "Doc-AI ERP",
                    "activated_by": ["req.docai"],
                }
            ],
            "edges": [{"from": "req.docai", "to": "leaf.repo"}],
            "leaves": [
                {
                    "id": "leaf.repo",
                    "kind": "external",
                    "phase": "pre_deploy",
                    "owner": "customer",
                    "role": "devops",
                    "status": "unknown",
                    "evidence": None,
                    "source": "compose",
                    "blocking": True,
                    "tags": ["repo"],
                    "due_date": None,
                    "activated_by": ["req.docai"],
                }
            ],
        },
        "state.schema.json": {
            "schema": "onech.state/1",
            "customer": "acme",
            "environment": "dev",
            "git_sha": "abcdef1",
            "captured_at": "2026-11-29T10:00:00Z",
            "content_hash": f"sha256:{SHA256_SAMPLE}",
            "desired_ref": {
                "onech_yaml_sha256": SHA256_SAMPLE,
                "deps_json_sha256": SHA256_SAMPLE,
            },
            "observed": {"account": {"source": "questionnaire"}},
            "drift": [
                {
                    "kind": "infra",
                    "path": "aiapps.network.egress",
                    "severity": "blocking",
                    "desired": "network_firewall",
                    "observed": "nat",
                    "detected_by": "preflight.network",
                    "owner": "customer",
                    "remediation": "Restore Network Firewall route.",
                }
            ],
        },
        "step.schema.json": {
            "schema": "onech.step/1",
            "ctx": {
                "run_id": "run_01",
                "step_id": "extract",
                "tenant_id": "t_acme",
                "trace_id": "tr_01",
                "causation_id": "evt_01",
                "hop_count": 1,
                "budget_remaining_usd": 0.95,
                "deadline_epoch_s": 1800000000,
                "parent_hashes": [],
            },
            "payload": {"document_id": "doc_01"},
            "usage": {"input_tokens": 120, "output_tokens": 40, "cost_usd": 0.002},
        },
        "bom.schema.json": {
            "schema_version": "1.0",
            "region": "ap-southeast-1",
            "profile": "standard",
            "pricing_source": "static_table",
            "services": ["lambda", "rds", "bedrock"],
            "packages": [{"name": "onech-aiapps", "version": "0.0.0", "extra": "db"}],
            "models": [
                {
                    "task": "chat",
                    "model_id": "anthropic.claude-sonnet-5",
                    "route": "in_region",
                }
            ],
            "monthly_cost_estimate_usd": {"low": 120.0, "high": 450.0, "basis": "static_v1"},
        },
        "gaps.schema.json": {
            "schema_version": "1.0",
            "blocking_count": 1,
            "gaps": [
                {
                    "leaf_id": "leaf.repo",
                    "kind": "external",
                    "phase": "pre_deploy",
                    "owner": "customer",
                    "role": "devops",
                    "reason": "Target repository not configured.",
                    "remediation": "Add repo: block to requirements.yaml.",
                    "due_date": None,
                }
            ],
        },
        "error.schema.json": {
            "code": "ONECH_POLICY_CONFLICT",
            "exit_code": 10,
            "http_status": 409,
            "cause": "global.* inference is forbidden under data_residency: region_only.",
            "valid_values": ["anthropic.claude-sonnet-5"],
            "remediation": "Select an in-region model ID in onech.yaml.",
            "doc_path": "docs/spec.md",
            "retryable": False,
        },
        "cli-envelope.schema.json": {
            "schema_version": "1.0",
            "command": "onech aiapps validate",
            "ok": True,
            "exit_code": 0,
            "content_hash": f"sha256:{SHA256_SAMPLE}",
            "data": {"valid": True},
            "error": None,
        },
    }


def test_all_12_schemas_present_and_valid_draft_2020_12(repo_root: Path) -> None:
    contracts_dir = repo_root / "contracts/v1"
    found = {p.name for p in contracts_dir.glob("*.schema.json")}
    assert found == EXPECTED_SCHEMAS

    for name in sorted(EXPECTED_SCHEMAS):
        schema = json.loads((contracts_dir / name).read_text(encoding="utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema.get("additionalProperties") is False
        Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize("schema_name", sorted(EXPECTED_SCHEMAS))
def test_valid_fixture_passes_and_extra_property_fails(repo_root: Path, schema_name: str) -> None:
    contracts_dir = repo_root / "contracts/v1"
    validator = _validator(contracts_dir, schema_name)
    fixture = _valid_fixtures()[schema_name]

    validator.validate(fixture)

    bad = dict(fixture)
    bad["_unexpected_extra_key"] = "boom"
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(bad)


def test_requirements_repo_optional_and_public_visibility_allowed(repo_root: Path) -> None:
    validator = _validator(repo_root / "contracts/v1", "requirements.schema.json")
    # Missing repo is valid at schema level so compose exits 11 (GAPS_FOUND)
    validator.validate({"apps": [{"recipe": "doc-ai-erp"}], "languages": ["en"]})
    # Public repo is valid at schema level so compose exits 10 (POLICY_CONFLICT)
    validator.validate(
        {
            "apps": [{"recipe": "doc-ai-erp"}],
            "languages": ["en"],
            "repo": {
                "provider": "github",
                "url": "https://github.com/acme/app",
                "owner": "acme",
                "visibility": "public",
                "default_branch": "main",
            },
        }
    )


def test_policy_geo_allowed_task_names_and_sg_only_alias(repo_root: Path) -> None:
    validator = _validator(repo_root / "contracts/v1", "policy.schema.json")
    validator.validate({"data_residency": "sg_only", "geo_allowed": ["judge"]})
    with pytest.raises(jsonschema.ValidationError):
        validator.validate({"data_residency": "region_only", "geo_allowed": ["chat"]})


def test_step_envelope_requires_exactly_one_of_payload_or_artifact_ref(repo_root: Path) -> None:
    validator = _validator(repo_root / "contracts/v1", "step.schema.json")
    base = _valid_fixtures()["step.schema.json"]

    # ArtifactRef without payload passes
    with_ref = {
        "schema": base["schema"],
        "ctx": base["ctx"],
        "artifact_ref": {
            "bucket": "acme-ingest",
            "key": "runs/01/out.json",
            "sha256": SHA256_SAMPLE,
            "content_type": "application/json",
            "size_bytes": 65536,
        },
        "usage": base["usage"],
    }
    validator.validate(with_ref)

    # Both payload and artifact_ref fails
    both = dict(with_ref)
    both["payload"] = {"inline": True}
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(both)

    # Neither payload nor artifact_ref fails
    neither = {"schema": base["schema"], "ctx": base["ctx"], "usage": base["usage"]}
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(neither)


def test_cli_envelope_error_ref_validates(repo_root: Path) -> None:
    validator = _validator(repo_root / "contracts/v1", "cli-envelope.schema.json")
    fixtures = _valid_fixtures()
    err_envelope = {
        "schema_version": "1.0",
        "command": "onech aiapps compose",
        "ok": False,
        "exit_code": 10,
        "content_hash": f"sha256:{SHA256_SAMPLE}",
        "data": None,
        "error": fixtures["error.schema.json"],
    }
    validator.validate(err_envelope)
