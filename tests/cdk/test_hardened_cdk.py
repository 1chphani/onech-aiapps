"""CDK synthesis, cdk-nag, and jsii-safety tests for `HardenedOverlay` and `ByoaDataPlaneLink`."""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_s3 as s3
from aws_cdk.assertions import Annotations, Match, Template
from cdk_nag import AwsSolutionsChecks
from pydantic import BaseModel

_CDK_SRC = Path(__file__).resolve().parents[2] / "packages" / "aiapps-cdk" / "src"
if str(_CDK_SRC) not in sys.path:
    sys.path.insert(0, str(_CDK_SRC))

from onech.aiapps_cdk.hardened import ByoaDataPlaneLink, HardenedOverlay  # noqa: E402

from onech.aiapps.errors import ExitCode, PolicyViolationError  # noqa: E402


def _new_stack(region: str = "ap-southeast-1") -> tuple[cdk.App, cdk.Stack]:
    app = cdk.App()
    stack = cdk.Stack(
        app,
        "TestHardenedStack",
        env=cdk.Environment(account="123456789012", region=region),
    )
    return app, stack


def test_hardened_overlay_and_byoa_link_synth_cdk_nag_clean() -> None:
    """HardenedOverlay and ByoaDataPlaneLink synthesize with 0 unsuppressed cdk-nag errors."""
    app, stack = _new_stack()
    vpc = ec2.Vpc(
        stack,
        "Vpc",
        max_azs=2,
        nat_gateways=0,
        subnet_configuration=[
            ec2.SubnetConfiguration(
                name="Isolated",
                subnet_type=ec2.SubnetType.PRIVATE_ISOLATED,
                cidr_mask=24,
            )
        ],
    )
    vpc.add_flow_log("FlowLog")

    overlay = HardenedOverlay(
        stack,
        "Hardened",
        customer="acme",
        env_name="prod",
        profile="strict",
        vpc=vpc,
        audit_retention_days=365,
    )

    policy_doc = overlay.build_vpc_endpoint_policy(
        service_actions=["bedrock:InvokeModel"],
        resource_arns=[
            "arn:aws:bedrock:ap-southeast-1::foundation-model/anthropic.claude-sonnet-5"
        ],
    )
    assert policy_doc is not None
    assert overlay.vpc_endpoint_security_group is not None

    data_bucket = s3.Bucket.from_bucket_arn(
        stack,
        "ImportedDataBucket",
        "arn:aws:s3:::onech-acme-prod-byoa-data",
    )
    byoa = ByoaDataPlaneLink(
        stack,
        "ByoaLink",
        customer="acme",
        env_name="prod",
        tenant_id="tenant-alpha",
        control_plane_account_id="999988887777",
        external_id="ext-acme-tenant-alpha-2026",
        data_bucket=data_bucket,
        kms_key=overlay.kms_key,
    )
    assert byoa.tenant_prefix == "tenants/tenant-alpha/*"

    cdk.Aspects.of(app).add(AwsSolutionsChecks(verbose=True))
    template = Template.from_stack(stack)

    # 1. Zero unsuppressed AwsSolutions errors
    errors = Annotations.from_stack(stack).find_error(
        "*", Match.string_like_regexp("AwsSolutions-")
    )
    assert errors == [], f"Unsuppressed cdk-nag errors: {errors}"

    # 2. CMK with rotation enabled
    template.has_resource_properties(
        "AWS::KMS::Key",
        {
            "EnableKeyRotation": True,
        },
    )

    # 3. Strict audit bucket with KMS encryption, SSL policy, and public access blocked
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "BucketName": "onech-acme-prod-hardened-audit-logs",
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

    # 4. Multi-region CloudTrail with log file validation
    template.has_resource_properties(
        "AWS::CloudTrail::Trail",
        {
            "IsMultiRegionTrail": True,
            "IncludeGlobalServiceEvents": True,
            "EnableLogFileValidation": True,
        },
    )

    # 5. BYOA cross-account IAM role with mandatory ExternalId
    template.has_resource_properties(
        "AWS::IAM::Role",
        {
            "RoleName": "onech-acme-prod-byoa-tenant-alpha",
            "AssumeRolePolicyDocument": Match.object_like(
                {
                    "Statement": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "Action": "sts:AssumeRole",
                                    "Condition": {
                                        "StringEquals": {
                                            "sts:ExternalId": "ext-acme-tenant-alpha-2026"
                                        }
                                    },
                                }
                            )
                        ]
                    )
                }
            ),
        },
    )

    # 6. BYOA IAM policy enforces tenant S3 prefix + kms:EncryptionContext:tenant_id
    template.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": Match.object_like(
                {
                    "Statement": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "Sid": "TenantScopedS3Objects",
                                    "Resource": "arn:aws:s3:::onech-acme-prod-byoa-data/tenants/tenant-alpha/*",
                                }
                            ),
                            Match.object_like(
                                {
                                    "Sid": "TenantScopedKmsEncryptionContext",
                                    "Condition": {
                                        "StringEquals": {
                                            "kms:EncryptionContext:tenant_id": "tenant-alpha"
                                        }
                                    },
                                }
                            ),
                        ]
                    )
                }
            )
        },
    )


@pytest.mark.parametrize("bad_profile", ["standard", "budget", "dev"])
def test_hardened_overlay_rejects_non_strict_profile(bad_profile: str) -> None:
    """HardenedOverlay rejects any profile other than 'strict' with PolicyViolationError (exit 10)."""
    _app, stack = _new_stack()
    with pytest.raises(PolicyViolationError) as exc_info:
        HardenedOverlay(
            stack,
            "BadHardened",
            customer="acme",
            env_name="prod",
            profile=bad_profile,
        )
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_HARDENED_PROFILE_REQUIRED"


@pytest.mark.parametrize("bad_external_id", ["", "   "])
def test_byoa_data_plane_link_rejects_empty_external_id(bad_external_id: str) -> None:
    """ByoaDataPlaneLink rejects empty external_id with PolicyViolationError (exit 10)."""
    _app, stack = _new_stack()
    overlay = HardenedOverlay(
        stack,
        "Hardened",
        customer="acme",
        env_name="prod",
        profile="strict",
    )
    data_bucket = s3.Bucket.from_bucket_arn(
        stack,
        "ImportedDataBucket",
        "arn:aws:s3:::onech-acme-prod-byoa-data",
    )
    with pytest.raises(PolicyViolationError) as exc_info:
        ByoaDataPlaneLink(
            stack,
            "BadByoa",
            customer="acme",
            env_name="prod",
            tenant_id="tenant-alpha",
            control_plane_account_id="999988887777",
            external_id=bad_external_id,
            data_bucket=data_bucket,
            kms_key=overlay.kms_key,
        )
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_BYOA_EXTERNAL_ID_REQUIRED"


def test_hardened_constructs_are_jsii_safe() -> None:
    """HardenedOverlay and ByoaDataPlaneLink __init__ signatures are flat typed props (jsii-safe)."""
    for cls in (HardenedOverlay, ByoaDataPlaneLink):
        sig = inspect.signature(cls.__init__)
        for param_name, param in sig.parameters.items():
            assert param.kind not in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            ), f"{cls.__name__}.__init__ uses *args/**kwargs ({param_name})"
            if isinstance(param.annotation, type):
                assert not issubclass(param.annotation, BaseModel), (
                    f"{cls.__name__}.__init__ accepts Pydantic model ({param_name})"
                )
