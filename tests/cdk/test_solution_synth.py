"""Synthesis, tenancy, residency, orphan-check, and cdk-nag tests for `onech-aiapps-cdk`."""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Annotations, Match, Template
from cdk_nag import AwsSolutionsChecks
from pydantic import BaseModel

_CDK_SRC = Path(__file__).resolve().parents[2] / "packages" / "aiapps-cdk" / "src"
if str(_CDK_SRC) not in sys.path:
    sys.path.insert(0, str(_CDK_SRC))

from onech.aiapps_cdk import (  # noqa: E402
    DEFAULT_PHASE1_CAPABILITIES,
    Api,
    Auth,
    ControlPlane,
    Database,
    ErpConnector,
    IngestBucket,
    Solution,
    Workflow,
)

from onech.aiapps.errors import ExitCode, ResidencyError  # noqa: E402


def _synth_solution(
    *,
    customer: str = "acme",
    region: str = "ap-southeast-1",
    profile: str = "standard",
    tenancy_mode: str = "pooled",
    env_name: str = "prod",
    data_residency: str = "region_only",
    activated_capabilities: tuple[str, ...] = DEFAULT_PHASE1_CAPABILITIES,
    enable_bda: bool = False,
    apply_nag: bool = False,
) -> tuple[cdk.Stack, Solution, Template]:
    app = cdk.App()
    stack = cdk.Stack(
        app,
        "TestSolutionStack",
        env=cdk.Environment(account="123456789012", region=region),
    )
    solution = Solution(
        stack,
        "Solution",
        customer=customer,
        region=region,
        profile=profile,
        tenancy_mode=tenancy_mode,
        env_name=env_name,
        data_residency=data_residency,
        activated_capabilities=activated_capabilities,
        enable_bda=enable_bda,
    )
    if apply_nag:
        cdk.Aspects.of(app).add(AwsSolutionsChecks(verbose=True))
    template = Template.from_stack(stack)
    return stack, solution, template


def test_pooled_default_synthesizes_control_plane_arm64_kms_s3_and_tags() -> None:
    """Pooled default creates ControlPlane, ARM64 Lambdas, KMS/SSL S3 bucket, and standard tags."""
    _stack, solution, template = _synth_solution(tenancy_mode="pooled")

    assert solution.control_plane is not None
    assert solution.ingest_bucket is not None
    assert solution.database is not None
    assert solution.auth is not None
    assert solution.api is not None
    assert solution.workflow is not None
    assert solution.erp_connector is None

    # ControlPlane DynamoDB table with deterministic name, CMK, and PITR
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "TableName": "onech-acme-prod-tenant-registry",
            "PointInTimeRecoverySpecification": {"PointInTimeRecoveryEnabled": True},
            "SSESpecification": {"SSEEnabled": True, "SSEType": "KMS"},
        },
    )

    # Every Lambda function must be ARM64 + Python 3.14
    lambdas = template.find_resources("AWS::Lambda::Function")
    assert len(lambdas) >= 2
    for props in (res["Properties"] for res in lambdas.values()):
        assert props["Architectures"] == ["arm64"]
        assert props["Runtime"] == "python3.14"

    # KMS-encrypted, versioned, block-public-access S3 ingest bucket with SSL-only policy
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "BucketName": "onech-acme-prod-ingest",
            "BucketEncryption": {
                "ServerSideEncryptionConfiguration": [
                    {
                        "BucketKeyEnabled": True,
                        "ServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms"},
                    }
                ]
            },
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            },
            "VersioningConfiguration": {"Status": "Enabled"},
        },
    )
    template.has_resource_properties(
        "AWS::S3::BucketPolicy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Effect": "Deny",
                                "Condition": {"Bool": {"aws:SecureTransport": "false"}},
                            }
                        )
                    ]
                )
            }
        },
    )

    # Graviton RDS PostgreSQL 18.3 encrypted with CMK
    template.has_resource_properties(
        "AWS::RDS::DBInstance",
        {
            "DBInstanceIdentifier": "onech-acme-prod-pg",
            "DBInstanceClass": "db.t4g.medium",
            "Engine": "postgres",
            "EngineVersion": "18.3",
            "StorageEncrypted": True,
            "PubliclyAccessible": False,
        },
    )

    # Standard onech tags on synthesized resources
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "Tags": Match.array_with(
                [
                    {"Key": "onech:customer", "Value": "acme"},
                    {"Key": "onech:env", "Value": "prod"},
                    {"Key": "onech:sdk-version", "Value": "0.0.0"},
                    {"Key": "onech:tenancy-mode", "Value": "pooled"},
                ]
            )
        },
    )


def test_single_tenancy_omits_control_plane() -> None:
    """`single` tenancy mode omits the pooled ControlPlane and its DynamoDB registry."""
    _stack, solution, template = _synth_solution(tenancy_mode="single")

    assert solution.control_plane is None
    template.resource_count_is("AWS::DynamoDB::Table", 0)


def test_orphan_check_no_sap_capability_produces_zero_sap_resources() -> None:
    """When `core.sap` is not activated, ErpConnector is None and zero SAP resources exist."""
    _stack, solution, template = _synth_solution(
        activated_capabilities=("core.storage", "core.auth", "core.api", "core.jobs")
    )

    assert solution.erp_connector is None
    template.resource_count_is("AWS::SecretsManager::Secret", 0)
    template_json = json.dumps(template.to_json()).lower()
    assert "sap-connector" not in template_json
    assert "sap-credentials" not in template_json


def test_sap_capability_synthesizes_erp_connector() -> None:
    """When `core.sap` is activated, ErpConnector creates the ARM64 SAP connector and secret."""
    _stack, solution, template = _synth_solution(
        activated_capabilities=(*DEFAULT_PHASE1_CAPABILITIES, "core.sap")
    )

    assert solution.erp_connector is not None
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "FunctionName": "onech-acme-prod-sap-connector",
            "Architectures": ["arm64"],
            "Runtime": "python3.14",
        },
    )
    template.has_resource_properties(
        "AWS::SecretsManager::Secret",
        {"Name": "onech/acme/prod/sap-credentials"},
    )


@pytest.mark.parametrize("residency", ["region_only", "sg_only"])
def test_enable_bda_under_restricted_residency_raises_residency_error(residency: str) -> None:
    """`enable_bda=True` under `region_only` or `sg_only` raises ResidencyError (exit 10)."""
    with pytest.raises(ResidencyError) as exc_info:
        _synth_solution(data_residency=residency, enable_bda=True)

    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert int(exc_info.value.exit_code) == 10


def test_solution_from_config_file_with_and_without_deps(tmp_path: Path) -> None:
    """`Solution.from_config_file` validates `onech.yaml` + optional `deps.json` and synthesizes."""
    onech_yaml = tmp_path / "onech.yaml"
    onech_yaml.write_text(
        "\n".join(
            [
                "version: 1",
                "customer: acme-fin",
                'account_id: "123456789012"',
                "aiapps:",
                "  profile: strict",
                "  region: ap-southeast-1",
                "  tenancy:",
                "    mode: pooled",
                "  llm:",
                "    inference: in_region",
                "    sensitive: in_region",
                "    models:",
                "      chat:",
                "        id: anthropic.claude-sonnet-5",
                "  auth:",
                "    mode: cognito_native",
                "    mfa: required",
                "  db:",
                "    engine: rds_pg_18",
                "  jobs:",
                "    timeout_minutes: 30",
                "    max_steps: 8",
                "    max_hops: 8",
                "    max_retries: 2",
                "  apps:",
                "    - recipe: doc-ai-erp",
            ]
        ),
        encoding="utf-8",
    )

    deps_json = tmp_path / "deps.json"
    deps_json.write_text(
        json.dumps(
            {
                "schema": "onech.deps/1",
                "nodes": [
                    {
                        "id": "core.storage",
                        "kind": "capability",
                        "label": "Storage",
                        "activated_by": ["req.1"],
                    },
                    {
                        "id": "core.auth",
                        "kind": "capability",
                        "label": "Auth",
                        "activated_by": ["req.1"],
                    },
                    {
                        "id": "core.api",
                        "kind": "capability",
                        "label": "API",
                        "activated_by": ["req.1"],
                    },
                    {
                        "id": "core.jobs",
                        "kind": "capability",
                        "label": "Jobs",
                        "activated_by": ["req.1"],
                    },
                ],
                "edges": [],
                "leaves": [],
            }
        ),
        encoding="utf-8",
    )

    app = cdk.App()
    stack = cdk.Stack(
        app,
        "FromConfigStack",
        env=cdk.Environment(account="123456789012", region="ap-southeast-1"),
    )
    solution = Solution.from_config_file(
        stack,
        "AcmeSolution",
        path=str(onech_yaml),
        deps_path=str(deps_json),
    )

    assert solution.customer == "acme-fin"
    assert solution.tenancy_mode == "pooled"
    assert solution.control_plane is not None
    assert solution.ingest_bucket is not None
    assert solution.database is None
    assert solution.erp_connector is None

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::RDS::DBInstance", 0)
    template.resource_count_is("AWS::DynamoDB::Table", 1)


def test_construct_signatures_are_jsii_safe() -> None:
    """No construct `__init__` accepts `*args`, `**kwargs`, or Pydantic `BaseModel` params."""
    construct_classes = (
        Solution,
        ControlPlane,
        IngestBucket,
        Auth,
        Database,
        Api,
        Workflow,
        ErpConnector,
    )
    for cls in construct_classes:
        sig = inspect.signature(cls.__init__)
        for param_name, param in sig.parameters.items():
            assert param.kind not in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            ), f"{cls.__name__}.__init__ must not accept *args/**kwargs ({param_name})"
            annotation = param.annotation
            if isinstance(annotation, type):
                assert not issubclass(annotation, BaseModel), (
                    f"{cls.__name__}.__init__ param {param_name} must not be a Pydantic model"
                )


def test_cdk_nag_aws_solutions_zero_unsuppressed_errors_pooled_and_sap() -> None:
    """`cdk_nag.AwsSolutionsChecks` produces ZERO unsuppressed errors on full pooled + SAP stack."""
    stack, _solution, _template = _synth_solution(
        tenancy_mode="pooled",
        activated_capabilities=(*DEFAULT_PHASE1_CAPABILITIES, "core.sap"),
        apply_nag=True,
    )

    errors = Annotations.from_stack(stack).find_error(
        "*",
        Match.string_like_regexp(r"AwsSolutions-.*"),
    )
    assert errors == [], f"Unexpected cdk-nag errors: {errors}"
