"""CDK synthesis, cdk-nag, authority, and residency tests for `C2-CDK-AGENTS`."""

from __future__ import annotations

import inspect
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

from onech.aiapps_cdk.agents_constructs import (  # noqa: E402
    AgentConstruct,
    ChatEdge,
    Knowledge,
)

from onech.aiapps.errors import ExitCode, PolicyViolationError, ResidencyError  # noqa: E402


def _new_stack(region: str = "ap-southeast-1") -> tuple[cdk.App, cdk.Stack]:
    app = cdk.App()
    stack = cdk.Stack(
        app,
        "TestAgentsStack",
        env=cdk.Environment(account="123456789012", region=region),
    )
    return app, stack


def test_knowledge_agent_and_chat_edge_synth_and_cdk_nag_clean() -> None:
    """Knowledge, AgentConstruct, and ChatEdge synthesize cleanly with 0 unsuppressed cdk-nag errors."""
    app, stack = _new_stack()

    knowledge = Knowledge(
        stack,
        "Knowledge",
        customer="acme",
        env_name="prod",
        vectors="s3_vectors",
        embed_model="cohere.embed-multilingual-v3",
        data_residency="region_only",
    )
    agent = AgentConstruct(
        stack,
        "Agent",
        customer="acme",
        env_name="prod",
        max_turns=5,
        max_tool_calls_per_turn=3,
        admits_untrusted_content=True,
        tool_effects=("read",),
    )
    knowledge.grant_read(agent.function)

    chat_edge = ChatEdge(
        stack,
        "ChatEdge",
        customer="acme",
        env_name="prod",
        streaming=True,
    )

    cdk.Aspects.of(app).add(AwsSolutionsChecks(verbose=True))
    template = Template.from_stack(stack)

    # 1. Zero unsuppressed AwsSolutions errors
    errors = Annotations.from_stack(stack).find_error(
        "*", Match.string_like_regexp("AwsSolutions-")
    )
    assert errors == [], f"Unsuppressed cdk-nag errors: {errors}"

    # 2. CMK-encrypted S3 Vectors bucket
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "BucketName": "onech-acme-prod-vectors",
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

    # 3. Every Lambda is ARM64 Python 3.14 and ChatEdge Lambda is outside VPC
    lambdas = template.find_resources("AWS::Lambda::Function")
    assert len(lambdas) == 2
    for props in (res["Properties"] for res in lambdas.values()):
        assert props["Architectures"] == ["arm64"]
        assert props["Runtime"] == "python3.14"
        assert "VpcConfig" not in props

    # 4. ChatEdge Function URL uses AWS_IAM + RESPONSE_STREAM behind CloudFront OAC
    template.has_resource_properties(
        "AWS::Lambda::Url",
        {
            "AuthType": "AWS_IAM",
            "InvokeMode": "RESPONSE_STREAM",
        },
    )
    template.resource_count_is("AWS::CloudFront::OriginAccessControl", 1)
    template.resource_count_is("AWS::CloudFront::Distribution", 1)
    assert chat_edge.streaming is True
    assert agent.max_turns == 5


def test_knowledge_rejects_global_and_apac_embed_model_under_region_only() -> None:
    """Knowledge rejects global.* and apac.* embedding models under data_residency='region_only'."""
    for bad_model in ("global.cohere.embed-v4", "apac.amazon.titan-embed-text-v2:0"):
        _app, stack = _new_stack()
        with pytest.raises(ResidencyError) as exc_info:
            Knowledge(
                stack,
                "BadKnowledge",
                customer="acme",
                env_name="prod",
                embed_model=bad_model,
                data_residency="region_only",
            )
        assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT


def test_knowledge_rejects_non_bedrock_embed_model() -> None:
    """Knowledge rejects non-Bedrock embedding identifiers (e.g., OpenAI)."""
    _app, stack = _new_stack()
    with pytest.raises(PolicyViolationError) as exc_info:
        Knowledge(
            stack,
            "NonBedrockKnowledge",
            customer="acme",
            env_name="prod",
            embed_model="openai/text-embedding-3-large",
            data_residency="region_only",
        )
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_NON_BEDROCK_MODEL_FORBIDDEN"


@pytest.mark.parametrize("bad_effects", [("write",), ("read", "outbound")])
def test_agent_construct_rejects_untrusted_write_or_outbound_at_synth(
    bad_effects: tuple[str, ...],
) -> None:
    """AgentConstruct enforces untrusted-content authority check at synth time (exit 10)."""
    _app, stack = _new_stack()
    with pytest.raises(PolicyViolationError) as exc_info:
        AgentConstruct(
            stack,
            "BadAgent",
            customer="acme",
            env_name="prod",
            admits_untrusted_content=True,
            tool_effects=bad_effects,
        )
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_AGENT_UNTRUSTED_TOOL_FORBIDDEN"


def test_agent_construct_rejects_outbound_without_hitl_at_synth() -> None:
    """AgentConstruct rejects outbound tool effect without has_hitl_gate=True at synth time."""
    _app, stack = _new_stack()
    with pytest.raises(PolicyViolationError) as exc_info:
        AgentConstruct(
            stack,
            "NoHitlOutboundAgent",
            customer="acme",
            env_name="prod",
            admits_untrusted_content=False,
            tool_effects=("outbound",),
            has_hitl_gate=False,
        )
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_AGENT_OUTBOUND_REQUIRES_HITL"


def test_agent_constructs_are_jsii_safe() -> None:
    """All C2-CDK-AGENTS construct __init__ signatures are flat typed props (no *args/**kwargs/Pydantic)."""
    for cls in (Knowledge, AgentConstruct, ChatEdge):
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
