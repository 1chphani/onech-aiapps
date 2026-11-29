"""Phase 2A jsii-safe CDK constructs for Knowledge, Agents, and Streaming ChatEdge (`C2-CDK-AGENTS`).

Every construct `__init__` accepts flat typed primitive or CDK-interface parameters
only (no Pydantic models, no `*args`/`**kwargs`) so the Phase 3 TypeScript + jsii
port remains mechanically 1:1.
"""

from __future__ import annotations

from collections.abc import Sequence

import aws_cdk as cdk
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from cdk_nag import NagPackSuppression, NagSuppressions
from constructs import Construct
from onech.aiapps_cdk.constructs import (
    RESTRICTED_RESIDENCY_MODES,
    _create_kms_key,
    _create_lambda_execution_role,
    resource_name,
)

from onech.aiapps.errors import ConfigError, ExitCode, PolicyViolationError, ResidencyError

__all__ = [
    "VALID_TOOL_EFFECTS",
    "VALID_VECTOR_BACKENDS",
    "AgentConstruct",
    "ChatEdge",
    "Knowledge",
]

VALID_VECTOR_BACKENDS: frozenset[str] = frozenset({"s3_vectors", "pgvector"})
VALID_TOOL_EFFECTS: frozenset[str] = frozenset({"read", "write", "outbound"})
_RESTRICTED_EMBED_PREFIXES: tuple[str, ...] = ("global.", "us.", "eu.", "apac.", "jp.", "au.")
_BEDROCK_PROVIDER_PREFIXES: tuple[str, ...] = (
    "amazon.",
    "cohere.",
    "anthropic.",
    "meta.",
    "mistral.",
    "ai21.",
    "stability.",
    "twelvelabs.",
    "deepseek.",
    "moonshotai.",
    "qwen.",
    "writer.",
    "luma.",
)

_DEFAULT_AGENT_HANDLER = (
    "def handler(event, context):\n    return {'statusCode': 200, 'body': 'agent-ok'}\n"
)
_DEFAULT_CHAT_HANDLER = (
    "def handler(event, context):\n    return {'statusCode': 200, 'body': 'chat-ok'}\n"
)


class Knowledge(Construct):
    """CMK-encrypted S3 Vectors / pgvector knowledge store with residency enforcement."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        vectors: str = "s3_vectors",
        embed_model: str = "cohere.embed-multilingual-v3",
        data_residency: str = "region_only",
        kms_key: kms.IKey | None = None,
        access_logs_bucket: s3.IBucket | None = None,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        if vectors not in VALID_VECTOR_BACKENDS:
            raise ConfigError(
                f"Unsupported vectors backend {vectors!r}; expected one of "
                f"{sorted(VALID_VECTOR_BACKENDS)}.",
                code="ONECH_KNOWLEDGE_VECTORS_INVALID",
                valid_values=sorted(VALID_VECTOR_BACKENDS),
            )

        embed_lower = embed_model.strip().lower()
        if not embed_lower:
            raise ConfigError(
                "Knowledge.embed_model must be a non-empty Bedrock model identifier.",
                code="ONECH_KNOWLEDGE_EMBED_INVALID",
            )

        if data_residency in RESTRICTED_RESIDENCY_MODES and any(
            embed_lower.startswith(prefix) for prefix in _RESTRICTED_EMBED_PREFIXES
        ):
            raise ResidencyError(
                f"Embedding model {embed_model!r} violates data_residency={data_residency!r}. "
                "Cross-region (global.*/apac.*/us.*/eu.*) embedding profiles are forbidden under region_only.",
                code="ONECH_RESIDENCY_VIOLATION",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation=(
                    "Select an in-region AWS Bedrock embedding model such as "
                    "'cohere.embed-multilingual-v3' or 'amazon.titan-embed-text-v2:0'."
                ),
            )

        unprefixed = embed_lower
        for geo_prefix in _RESTRICTED_EMBED_PREFIXES:
            if unprefixed.startswith(geo_prefix):
                unprefixed = unprefixed[len(geo_prefix) :]
                break
        if not any(unprefixed.startswith(p) for p in _BEDROCK_PROVIDER_PREFIXES):
            raise PolicyViolationError(
                f"Embedding model {embed_model!r} is not a recognized AWS Bedrock model identifier.",
                code="ONECH_NON_BEDROCK_MODEL_FORBIDDEN",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation=(
                    "Use an AWS Bedrock embedding model ID such as "
                    "'cohere.embed-multilingual-v3' or 'amazon.titan-embed-text-v2:0'."
                ),
            )

        self._vectors = vectors
        self._embed_model = embed_model
        self._data_residency = data_residency

        self._kms_key: kms.IKey = (
            kms_key
            if kms_key is not None
            else _create_kms_key(
                self,
                "KnowledgeKey",
                customer=customer,
                env_name=env_name,
                purpose="knowledge",
                removal_policy=removal_policy,
            )
        )

        if access_logs_bucket is not None:
            self._access_logs_bucket: s3.IBucket = access_logs_bucket
        else:
            logs_bucket = s3.Bucket(
                self,
                "VectorsAccessLogsBucket",
                bucket_name=resource_name(customer, env_name, "vectors-access-logs"),
                block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
                encryption=s3.BucketEncryption.S3_MANAGED,
                enforce_ssl=True,
                versioned=True,
                removal_policy=removal_policy,
            )
            NagSuppressions.add_resource_suppressions(
                logs_bucket,
                [
                    NagPackSuppression(
                        id="AwsSolutions-S1",
                        reason=(
                            "This bucket is the S3 server access logs target for the "
                            "S3 Vectors bucket and cannot log to itself."
                        ),
                    )
                ],
            )
            self._access_logs_bucket = logs_bucket

        self._vectors_bucket = s3.Bucket(
            self,
            "VectorsBucket",
            bucket_name=resource_name(customer, env_name, "vectors"),
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.KMS,
            encryption_key=self._kms_key,
            bucket_key_enabled=True,
            enforce_ssl=True,
            versioned=True,
            server_access_logs_bucket=self._access_logs_bucket,
            server_access_logs_prefix="vectors-access-logs/",
            removal_policy=removal_policy,
        )

    @property
    def kms_key(self) -> kms.IKey:
        return self._kms_key

    @property
    def vectors_bucket(self) -> s3.Bucket:
        return self._vectors_bucket

    @property
    def vectors(self) -> str:
        return self._vectors

    @property
    def embed_model(self) -> str:
        return self._embed_model

    @property
    def data_residency(self) -> str:
        return self._data_residency

    def grant_read(self, grantee: iam.IGrantable) -> iam.Grant:
        """Grant read-only access to the S3 Vectors bucket and its CMK."""
        self._kms_key.grant_decrypt(grantee)
        return self._vectors_bucket.grant_read(grantee)

    def grant_read_write(self, grantee: iam.IGrantable) -> iam.Grant:
        """Grant read/write access to the S3 Vectors bucket and its CMK."""
        self._kms_key.grant_encrypt_decrypt(grantee)
        return self._vectors_bucket.grant_read_write(grantee)


class AgentConstruct(Construct):
    """ARM64 Python 3.14 bounded agent Lambda enforcing agent authority checks at synth time."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        max_turns: int = 5,
        max_tool_calls_per_turn: int = 3,
        admits_untrusted_content: bool = True,
        tool_effects: Sequence[str] = ("read",),
        has_hitl_gate: bool = False,
        kms_key: kms.IKey | None = None,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        if max_turns < 1 or max_tool_calls_per_turn < 1:
            raise PolicyViolationError(
                "AgentConstruct requires max_turns >= 1 and max_tool_calls_per_turn >= 1.",
                code="ONECH_AGENT_LIMITS_INVALID",
                exit_code=ExitCode.POLICY_CONFLICT,
            )

        effects_tuple = tuple(tool_effects)
        for effect in effects_tuple:
            if effect not in VALID_TOOL_EFFECTS:
                raise PolicyViolationError(
                    f"Invalid tool effect {effect!r} in AgentConstruct; expected one of "
                    f"{sorted(VALID_TOOL_EFFECTS)}.",
                    code="ONECH_AGENT_TOOL_EFFECT_REQUIRED",
                    exit_code=ExitCode.POLICY_CONFLICT,
                    valid_values=sorted(VALID_TOOL_EFFECTS),
                )

        if admits_untrusted_content and any(e in {"write", "outbound"} for e in effects_tuple):
            raise PolicyViolationError(
                "AgentConstruct with admits_untrusted_content=True cannot hold "
                f"write or outbound tools (got {list(effects_tuple)}).",
                code="ONECH_AGENT_UNTRUSTED_TOOL_FORBIDDEN",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation=(
                    "Restrict untrusted-content agents to read-only tools or isolate "
                    "untrusted content before invoking write/outbound tools."
                ),
            )

        if "outbound" in effects_tuple and not has_hitl_gate:
            raise PolicyViolationError(
                "AgentConstruct with outbound tool effect requires has_hitl_gate=True.",
                code="ONECH_AGENT_OUTBOUND_REQUIRES_HITL",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Enable a HITL gate (proposer != approver) for outbound tools.",
            )

        self._max_turns = max_turns
        self._max_tool_calls_per_turn = max_tool_calls_per_turn
        self._admits_untrusted_content = admits_untrusted_content
        self._tool_effects = effects_tuple

        self._kms_key: kms.IKey = (
            kms_key
            if kms_key is not None
            else _create_kms_key(
                self,
                "AgentKey",
                customer=customer,
                env_name=env_name,
                purpose="agent",
                removal_policy=removal_policy,
            )
        )

        self._log_group = logs.LogGroup(
            self,
            "AgentLogGroup",
            log_group_name=f"/onech/{customer}/{env_name}/agent",
            encryption_key=self._kms_key,
            retention=logs.RetentionDays.THREE_MONTHS,
            removal_policy=removal_policy,
        )

        self._role = _create_lambda_execution_role(
            self,
            "AgentExecutionRole",
            log_group=self._log_group,
        )

        self._function = lambda_.Function(
            self,
            "AgentFunction",
            function_name=resource_name(customer, env_name, "agent"),
            runtime=lambda_.Runtime.PYTHON_3_14,
            architecture=lambda_.Architecture.ARM_64,
            handler="index.handler",
            code=lambda_.Code.from_inline(_DEFAULT_AGENT_HANDLER),
            role=self._role,
            log_group=self._log_group,
            timeout=cdk.Duration.seconds(60),
            memory_size=512,
            environment={
                "ONECH_AGENT_MAX_TURNS": str(max_turns),
                "ONECH_AGENT_MAX_TOOL_CALLS_PER_TURN": str(max_tool_calls_per_turn),
                "ONECH_AGENT_ADMITS_UNTRUSTED": str(admits_untrusted_content).lower(),
                "ONECH_AGENT_TOOL_EFFECTS": ",".join(effects_tuple),
            },
        )
        NagSuppressions.add_resource_suppressions(
            self._function,
            [
                NagPackSuppression(
                    id="AwsSolutions-L1",
                    reason=(
                        "Lambda runtime is pinned to python3.14 (latest GA; python3.15 is "
                        "preview-only per docs/versions.md)."
                    ),
                )
            ],
        )

    @property
    def function(self) -> lambda_.Function:
        return self._function

    @property
    def role(self) -> iam.Role:
        return self._role

    @property
    def log_group(self) -> logs.LogGroup:
        return self._log_group

    @property
    def max_turns(self) -> int:
        return self._max_turns

    @property
    def max_tool_calls_per_turn(self) -> int:
        return self._max_tool_calls_per_turn


class ChatEdge(Construct):
    """CloudFront OAC -> ARM64 Python 3.14 Lambda Function URL (outside VPC) for streaming chat."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        streaming: bool = True,
        kms_key: kms.IKey | None = None,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        self._streaming = streaming

        self._kms_key: kms.IKey = (
            kms_key
            if kms_key is not None
            else _create_kms_key(
                self,
                "ChatEdgeKey",
                customer=customer,
                env_name=env_name,
                purpose="chat-edge",
                removal_policy=removal_policy,
            )
        )

        self._log_group = logs.LogGroup(
            self,
            "ChatEdgeLogGroup",
            log_group_name=f"/onech/{customer}/{env_name}/chat-edge",
            encryption_key=self._kms_key,
            retention=logs.RetentionDays.THREE_MONTHS,
            removal_policy=removal_policy,
        )

        self._role = _create_lambda_execution_role(
            self,
            "ChatEdgeExecutionRole",
            log_group=self._log_group,
        )

        # Intentionally outside VPC for low-latency streaming Lambda Function URL + CloudFront OAC.
        self._function = lambda_.Function(
            self,
            "ChatStreamFunction",
            function_name=resource_name(customer, env_name, "chat-stream"),
            runtime=lambda_.Runtime.PYTHON_3_14,
            architecture=lambda_.Architecture.ARM_64,
            handler="index.handler",
            code=lambda_.Code.from_inline(_DEFAULT_CHAT_HANDLER),
            role=self._role,
            log_group=self._log_group,
            timeout=cdk.Duration.seconds(120),
            memory_size=512,
            environment={
                "ONECH_CHAT_STREAMING": str(streaming).lower(),
            },
        )
        NagSuppressions.add_resource_suppressions(
            self._function,
            [
                NagPackSuppression(
                    id="AwsSolutions-L1",
                    reason=(
                        "Lambda runtime is pinned to python3.14 (latest GA; python3.15 is "
                        "preview-only per docs/versions.md)."
                    ),
                )
            ],
        )

        invoke_mode = (
            lambda_.InvokeMode.RESPONSE_STREAM if streaming else lambda_.InvokeMode.BUFFERED
        )
        self._function_url = self._function.add_function_url(
            auth_type=lambda_.FunctionUrlAuthType.AWS_IAM,
            invoke_mode=invoke_mode,
        )

        origin = origins.FunctionUrlOrigin.with_origin_access_control(self._function_url)

        self._distribution = cloudfront.Distribution(
            self,
            "ChatDistribution",
            comment=f"1CloudHub streaming chat edge for {customer} ({env_name})",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origin,
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
            ),
            minimum_protocol_version=cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
        )

        NagSuppressions.add_resource_suppressions(
            self._distribution,
            [
                NagPackSuppression(
                    id="AwsSolutions-CFR1",
                    reason=(
                        "Geo-restriction is configured per customer residency requirements "
                        "at the Solution/WAF layer rather than hardcoded in ChatEdge."
                    ),
                ),
                NagPackSuppression(
                    id="AwsSolutions-CFR2",
                    reason=(
                        "AWS WAFv2 WebACL is attached at the Solution edge layer when "
                        "customer requirements enable edge WAF."
                    ),
                ),
                NagPackSuppression(
                    id="AwsSolutions-CFR3",
                    reason=(
                        "CloudFront standard access logging requires a US-East-1 ACL-enabled "
                        "bucket; request telemetry is captured in CMK-encrypted Lambda logs."
                    ),
                ),
                NagPackSuppression(
                    id="AwsSolutions-CFR4",
                    reason=(
                        "Minimum protocol version TLSv1.2_2021 is set; custom ACM certificate "
                        "is bound when a customer domain is configured."
                    ),
                ),
            ],
        )

    @property
    def function(self) -> lambda_.Function:
        return self._function

    @property
    def function_url(self) -> lambda_.FunctionUrl:
        return self._function_url

    @property
    def distribution(self) -> cloudfront.Distribution:
        return self._distribution

    @property
    def streaming(self) -> bool:
        return self._streaming
