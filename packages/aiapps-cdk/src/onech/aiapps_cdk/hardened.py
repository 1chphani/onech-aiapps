"""Phase 3A jsii-safe CDK constructs for Hardened Overlay (`P3-HARDENED`) and BYOA Data Plane (`P3-POOLED`).

Every construct `__init__` accepts flat typed primitive or CDK-interface parameters
only (no Pydantic models, no `*args`/`**kwargs`) so the TypeScript + jsii port
remains mechanically 1:1.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import cast

import aws_cdk as cdk
from aws_cdk import aws_cloudtrail as cloudtrail
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_s3 as s3
from cdk_nag import NagPackSuppression, NagSuppressions
from constructs import Construct
from onech.aiapps_cdk.constructs import resource_name

from onech.aiapps.errors import ConfigError, ExitCode, PolicyViolationError

__all__ = [
    "ByoaDataPlaneLink",
    "HardenedOverlay",
]

_AWS_ACCOUNT_RE = re.compile(r"^[0-9]{12}$")


class HardenedOverlay(Construct):
    """Strict-profile security overlay: rotating CMK, encrypted S3/CloudTrail audit log bucket, and VPC endpoint helpers."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        profile: str = "strict",
        vpc: ec2.IVpc | None = None,
        audit_retention_days: int = 365,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        if profile != "strict":
            raise PolicyViolationError(
                f"HardenedOverlay requires profile='strict'; got {profile!r}.",
                code="ONECH_HARDENED_PROFILE_REQUIRED",
                exit_code=ExitCode.POLICY_CONFLICT,
                valid_values=["strict"],
                remediation="Set aiapps.profile: strict before enabling HardenedOverlay.",
                doc_path="docs/deployment-architecture.md",
            )

        if audit_retention_days < 365:
            raise PolicyViolationError(
                f"HardenedOverlay requires audit_retention_days >= 365; got {audit_retention_days}.",
                code="ONECH_HARDENED_RETENTION_TOO_SHORT",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Set audit_retention_days to at least 365 days for strict compliance.",
                doc_path="docs/deployment-architecture.md",
            )

        self._customer = customer
        self._env_name = env_name
        self._profile = profile
        self._audit_retention_days = audit_retention_days

        stack = cdk.Stack.of(self)

        # 1. Customer-managed KMS key with annual rotation + CloudTrail encrypt permissions
        self._kms_key: kms.Key = kms.Key(
            self,
            "AuditKey",
            alias=f"alias/{resource_name(customer, env_name, 'hardened-audit')}",
            description=f"1CloudHub AI apps hardened audit CMK for {customer} ({env_name})",
            enable_key_rotation=True,
            removal_policy=removal_policy,
        )
        self._kms_key.add_to_resource_policy(
            iam.PolicyStatement(
                sid="AllowCloudTrailEncryptLogs",
                principals=[cast(iam.IPrincipal, iam.ServicePrincipal("cloudtrail.amazonaws.com"))],
                actions=["kms:GenerateDataKey*", "kms:DescribeKey"],
                resources=["*"],
                conditions={
                    "StringEquals": {"aws:SourceAccount": stack.account},
                },
            )
        )

        # 2. Dedicated S3 access-logs bucket for the audit bucket
        self._access_logs_bucket = s3.Bucket(
            self,
            "AuditAccessLogsBucket",
            bucket_name=resource_name(customer, env_name, "audit-access-logs"),
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            versioned=True,
            removal_policy=removal_policy,
        )
        NagSuppressions.add_resource_suppressions(
            self._access_logs_bucket,
            [
                NagPackSuppression(
                    id="AwsSolutions-S1",
                    reason="Dedicated S3 server access logs target bucket does not log to itself.",
                )
            ],
        )

        # 3. Strict KMS-encrypted S3 audit log bucket with SSL enforcement and public access blocked
        kms_ikey = cast(kms.IKey, self._kms_key)
        self._audit_bucket = s3.Bucket(
            self,
            "AuditLogsBucket",
            bucket_name=resource_name(customer, env_name, "hardened-audit-logs"),
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.KMS,
            encryption_key=kms_ikey,
            bucket_key_enabled=True,
            enforce_ssl=True,
            versioned=True,
            server_access_logs_bucket=self._access_logs_bucket,
            server_access_logs_prefix="audit-logs/",
            lifecycle_rules=[
                s3.LifecycleRule(
                    id="AuditLogRetention",
                    enabled=True,
                    expiration=cdk.Duration.days(audit_retention_days),
                )
            ],
            removal_policy=removal_policy,
        )

        # 4. Multi-region CloudTrail writing encrypted audit logs to the strict S3 bucket
        self._trail = cloudtrail.Trail(
            self,
            "AuditTrail",
            trail_name=resource_name(customer, env_name, "hardened-trail"),
            bucket=self._audit_bucket,
            encryption_key=kms_ikey,
            is_multi_region_trail=True,
            include_global_service_events=True,
            enable_file_validation=True,
        )

        # 5. Optional locked-down VPC endpoint security group
        self._vpc_endpoint_security_group: ec2.SecurityGroup | None = None
        if vpc is not None:
            sg = ec2.SecurityGroup(
                self,
                "VpcEndpointSecurityGroup",
                vpc=vpc,
                security_group_name=resource_name(customer, env_name, "vpce-sg"),
                description="Private HTTPS (443) ingress for hardened AWS interface VPC endpoints.",
                allow_all_outbound=False,
            )
            sg.add_ingress_rule(
                peer=ec2.Peer.ipv4(vpc.vpc_cidr_block),
                connection=ec2.Port.tcp(443),
                description="Allow HTTPS 443 strictly from private VPC CIDR.",
            )
            self._vpc_endpoint_security_group = sg

    @property
    def profile(self) -> str:
        """Return the enforced security profile (`strict`)."""
        return self._profile

    @property
    def kms_key(self) -> kms.IKey:
        """Return the rotating CMK used for audit encryption."""
        return cast(kms.IKey, self._kms_key)

    @property
    def audit_bucket(self) -> s3.IBucket:
        """Return the strict CMK-encrypted S3/CloudTrail audit log bucket."""
        return self._audit_bucket

    @property
    def trail(self) -> cloudtrail.Trail:
        """Return the multi-region CloudTrail instance."""
        return self._trail

    @property
    def vpc_endpoint_security_group(self) -> ec2.ISecurityGroup | None:
        """Return the private VPC endpoint security group if a VPC was supplied."""
        return self._vpc_endpoint_security_group

    def build_vpc_endpoint_policy(
        self,
        *,
        service_actions: Sequence[str],
        resource_arns: Sequence[str],
    ) -> iam.PolicyDocument:
        """Build a least-privilege VPC endpoint `iam.PolicyDocument` scoped to this AWS account."""
        actions = [a.strip() for a in service_actions if a.strip()]
        resources = [r.strip() for r in resource_arns if r.strip()]
        if not actions:
            raise ConfigError(
                "build_vpc_endpoint_policy requires at least one IAM action.",
                code="ONECH_VPCE_POLICY_INVALID",
                remediation="Provide explicit service_actions (e.g. ['bedrock:InvokeModel']).",
            )
        if not resources:
            raise ConfigError(
                "build_vpc_endpoint_policy requires at least one resource ARN.",
                code="ONECH_VPCE_POLICY_INVALID",
                remediation="Provide explicit resource_arns for the VPC endpoint policy.",
            )

        stack = cdk.Stack.of(self)
        return iam.PolicyDocument(
            statements=[
                iam.PolicyStatement(
                    sid="AllowAccountScopedVpcEndpointAccess",
                    principals=[cast(iam.IPrincipal, iam.AccountPrincipal(stack.account))],
                    actions=actions,
                    resources=resources,
                    conditions={
                        "StringEquals": {"aws:PrincipalAccount": stack.account},
                    },
                )
            ]
        )


class ByoaDataPlaneLink(Construct):
    """Cross-account BYOA data-plane IAM role with mandatory `external_id`, tenant S3 prefix, and KMS EncryptionContext."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        tenant_id: str,
        control_plane_account_id: str,
        external_id: str,
        data_bucket: s3.IBucket,
        kms_key: kms.IKey,
    ) -> None:
        super().__init__(scope, construct_id)

        cleaned_external_id = external_id.strip()
        if not cleaned_external_id:
            raise PolicyViolationError(
                "ByoaDataPlaneLink requires a non-empty external_id to prevent confused-deputy attacks.",
                code="ONECH_BYOA_EXTERNAL_ID_REQUIRED",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Provide a unique, non-empty external_id agreed with the ControlPlane.",
                doc_path="docs/deployment-architecture.md",
            )

        cleaned_tenant_id = tenant_id.strip()
        if not cleaned_tenant_id:
            raise PolicyViolationError(
                "ByoaDataPlaneLink requires a non-empty tenant_id.",
                code="ONECH_BYOA_TENANT_ID_REQUIRED",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Provide the customer tenant_id for S3 prefix and KMS EncryptionContext scoping.",
                doc_path="docs/deployment-architecture.md",
            )

        if not _AWS_ACCOUNT_RE.match(control_plane_account_id):
            raise ConfigError(
                f"control_plane_account_id must be a 12-digit AWS account ID; got {control_plane_account_id!r}.",
                code="ONECH_BYOA_ACCOUNT_ID_INVALID",
                remediation="Provide a valid 12-digit AWS account ID for control_plane_account_id.",
            )

        self._tenant_id = cleaned_tenant_id
        self._external_id = cleaned_external_id
        self._tenant_prefix = f"tenants/{cleaned_tenant_id}/*"

        self._role = iam.Role(
            self,
            "ByoaRole",
            role_name=resource_name(customer, env_name, f"byoa-{cleaned_tenant_id}"),
            assumed_by=cast(iam.IPrincipal, iam.AccountPrincipal(control_plane_account_id)),
            external_ids=[cleaned_external_id],
            description=(
                f"BYOA cross-account data plane role for {customer} ({env_name}, tenant={cleaned_tenant_id})"
            ),
        )

        # Tenant-scoped S3 object access under tenants/<tenant_id>/*
        self._role.add_to_policy(
            iam.PolicyStatement(
                sid="TenantScopedS3Objects",
                actions=[
                    "s3:GetObject",
                    "s3:PutObject",
                    "s3:DeleteObject",
                ],
                resources=[f"{data_bucket.bucket_arn}/{self._tenant_prefix}"],
            )
        )
        self._role.add_to_policy(
            iam.PolicyStatement(
                sid="TenantScopedS3List",
                actions=["s3:ListBucket"],
                resources=[data_bucket.bucket_arn],
                conditions={
                    "StringLike": {"s3:prefix": [self._tenant_prefix]},
                },
            )
        )

        # KMS access strictly conditioned on kms:EncryptionContext:tenant_id
        self._role.add_to_policy(
            iam.PolicyStatement(
                sid="TenantScopedKmsEncryptionContext",
                actions=[
                    "kms:Decrypt",
                    "kms:Encrypt",
                    "kms:ReEncryptFrom",
                    "kms:ReEncryptTo",
                    "kms:GenerateDataKey",
                    "kms:GenerateDataKeyWithoutPlaintext",
                    "kms:DescribeKey",
                ],
                resources=[kms_key.key_arn],
                conditions={
                    "StringEquals": {
                        "kms:EncryptionContext:tenant_id": cleaned_tenant_id,
                    }
                },
            )
        )

        NagSuppressions.add_resource_suppressions(
            self._role,
            [
                NagPackSuppression(
                    id="AwsSolutions-IAM5",
                    reason=(
                        "S3 object wildcard is strictly constrained to the single tenant prefix "
                        f"'tenants/{cleaned_tenant_id}/*' within the designated BYOA data bucket."
                    ),
                )
            ],
            apply_to_children=True,
        )

    @property
    def role(self) -> iam.IRole:
        """Return the cross-account BYOA data-plane IAM role."""
        return cast(iam.IRole, self._role)

    @property
    def tenant_id(self) -> str:
        """Return the tenant identifier enforced on S3 prefix and KMS EncryptionContext."""
        return self._tenant_id

    @property
    def tenant_prefix(self) -> str:
        """Return the tenant-scoped S3 key prefix (`tenants/<tenant_id>/*`)."""
        return self._tenant_prefix
