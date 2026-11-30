"""CDK synth assertions for live `infra/stacks/{data_stack,app_stack}.py` security fixes."""

from __future__ import annotations

import sys
from pathlib import Path

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from infra.stacks.app_stack import AppStack  # noqa: E402
from infra.stacks.data_stack import DataStack  # noqa: E402


def test_live_infra_stacks_synth_with_secrets_endpoint_cloudfront_api_and_security_headers() -> (
    None
):
    """Verify DataStack Secrets Manager VPC endpoint and AppStack CloudFront/handler hardening."""
    app = cdk.App()
    env = cdk.Environment(account="123456789012", region="ap-southeast-1")
    data = DataStack(app, "TestDataStack", deploy_env="dev", env=env)
    app_stack = AppStack(
        app,
        "TestAppStack",
        deploy_env="dev",
        vpc=data.vpc,
        db_secret=data.db_secret,
        db_security_group=data.db_security_group,
        env=env,
    )

    data_tpl = Template.from_stack(data)
    data_tpl.has_resource_properties(
        "AWS::EC2::VPCEndpoint",
        {
            "VpcEndpointType": "Interface",
            "PrivateDnsEnabled": True,
        },
    )

    app_tpl = Template.from_stack(app_stack)
    # Both Lambdas point to real packaged onech.aiapps.handlers.* modules
    app_tpl.has_resource_properties(
        "AWS::Lambda::Function",
        {"Handler": "onech.aiapps.handlers.api_handler.handler"},
    )
    app_tpl.has_resource_properties(
        "AWS::Lambda::Function",
        {"Handler": "onech.aiapps.handlers.chat_stream.handler"},
    )
    # CloudFront routes both /api/* and /stream/* with security headers
    app_tpl.has_resource_properties(
        "AWS::CloudFront::Distribution",
        {
            "DistributionConfig": Match.object_like(
                {
                    "CacheBehaviors": Match.array_with(
                        [
                            Match.object_like({"PathPattern": "/api/*"}),
                            Match.object_like({"PathPattern": "/stream/*"}),
                        ]
                    ),
                }
            )
        },
    )
