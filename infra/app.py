"""CDK application entrypoint (ARM64-first, ap-southeast-1, cdk-nag gated)."""

from __future__ import annotations

import os

import aws_cdk as cdk
import cdk_nag
from stacks.app_stack import AppStack
from stacks.data_stack import DataStack

app = cdk.App()

deploy_env = str(app.node.try_get_context("env") or os.environ.get("DEPLOY_ENV", "dev"))
region = str(
    app.node.try_get_context("region")
    or os.environ.get("CDK_DEFAULT_REGION", "ap-southeast-1")
)
account = os.environ.get("CDK_DEFAULT_ACCOUNT")
aws_env = cdk.Environment(account=account, region=region)

data_stack = DataStack(
    app,
    f"OnechAiApps-Data-{deploy_env}",
    deploy_env=deploy_env,
    env=aws_env,
)

app_stack = AppStack(
    app,
    f"OnechAiApps-App-{deploy_env}",
    deploy_env=deploy_env,
    vpc=data_stack.vpc,
    db_secret=data_stack.db_secret,
    db_security_group=data_stack.db_security_group,
    env=aws_env,
)
app_stack.add_dependency(data_stack)

cdk.Aspects.of(app).add(cdk_nag.AwsSolutionsChecks(verbose=True))

if deploy_env != "prod":
    # Audited Dev suppression profile to avoid prod-only fixed costs (WAF, Multi-AZ, CMKs)
    cdk_nag.NagSuppressions.add_stack_suppressions(
        data_stack,
        [
            {"id": "AwsSolutions-RDS3", "reason": "Single-AZ Graviton RDS in dev for cost control."},
            {"id": "AwsSolutions-RDS10", "reason": "Deletion protection disabled in ephemeral dev."},
            {"id": "AwsSolutions-RDS11", "reason": "Default PostgreSQL port 5432 inside isolated private VPC in dev."},
            {"id": "AwsSolutions-SMG4", "reason": "Secret rotation disabled in dev; enabled in prod."},
            {"id": "AwsSolutions-VPC7", "reason": "VPC Flow Logs omitted in dev for cost control."},
        ],
    )
    cdk_nag.NagSuppressions.add_stack_suppressions(
        app_stack,
        [
            {"id": "AwsSolutions-APIG1", "reason": "HTTP API access logging omitted in ephemeral dev for cost control."},
            {"id": "AwsSolutions-CFR1", "reason": "Geo restriction not required in dev."},
            {"id": "AwsSolutions-CFR2", "reason": "WAFv2 omitted in dev to avoid fixed monthly cost."},
            {"id": "AwsSolutions-CFR3", "reason": "CloudFront access logging omitted in dev."},
            {"id": "AwsSolutions-CFR4", "reason": "Default CloudFront certificate used in ephemeral dev without custom domain."},
            {"id": "AwsSolutions-COG8", "reason": "Cognito Essentials tier used in dev; Plus tier enabled in prod."},
            {"id": "AwsSolutions-S1", "reason": "S3 access logs bucket omitted in dev."},
            {
                "id": "AwsSolutions-IAM4",
                "reason": "CDK-managed BucketDeployment custom resource uses AWSLambdaBasicExecutionRole in dev.",
            },
            {
                "id": "AwsSolutions-IAM5",
                "reason": "CDK-managed BucketDeployment requires wildcard S3/CloudFront invalidation permissions.",
            },
            {
                "id": "AwsSolutions-L1",
                "reason": "CDK-managed BucketDeployment custom resource pins its own internal Lambda runtime.",
            },
        ],
    )

app.synth()
