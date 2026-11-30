"""App stack: ARM64 Lambdas (Python 3.14), HTTP API + Cognito, CloudFront + SSE Function URL."""

from __future__ import annotations

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_apigatewayv2 as apigwv2
from aws_cdk import aws_apigatewayv2_authorizers as apigwv2_auth
from aws_cdk import aws_apigatewayv2_integrations as apigwv2_int
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3_deployment as s3deploy
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

LAMBDA_ZIP = Path("dist/lambda.zip")
BLUEPRINT_DIST = Path("apps/blueprint/dist")


class AppStack(cdk.Stack):
    """ARM64-first serverless application stack (zero Docker bundling in cdk synth)."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        deploy_env: str,
        vpc: ec2.IVpc,
        db_secret: secretsmanager.ISecret,
        db_security_group: ec2.ISecurityGroup,
        **kwargs: object,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)  # type: ignore[arg-type]

        is_prod = deploy_env == "prod"
        removal = cdk.RemovalPolicy.RETAIN if is_prod else cdk.RemovalPolicy.DESTROY

        # Cognito User Pool (<10,000 MAUs free tier)
        user_pool = cognito.UserPool(
            self,
            "UserPool",
            self_sign_up_enabled=False,
            sign_in_aliases=cognito.SignInAliases(email=True),
            mfa=cognito.Mfa.REQUIRED if is_prod else cognito.Mfa.OPTIONAL,
            password_policy=cognito.PasswordPolicy(
                min_length=12,
                require_lowercase=True,
                require_uppercase=True,
                require_digits=True,
                require_symbols=True,
            ),
            removal_policy=removal,
        )
        user_pool_client = user_pool.add_client(
            "SpaClient",
            auth_flows=cognito.AuthFlow(user_srp=True),
            generate_secret=False,
        )

        # Pre-packaged ARM64 Lambda zip built by `uv` in buildspec.yml (zero Docker bundling)
        lambda_code = (
            lambda_.Code.from_asset(str(LAMBDA_ZIP))
            if LAMBDA_ZIP.exists()
            else lambda_.Code.from_inline(
                "import json\n"
                "def handler(event, context):\n"
                "    return {'statusCode': 401, 'headers': {'content-type': 'application/problem+json'}, "
                "'body': json.dumps({'type': 'about:blank', 'title': 'Unauthorized', 'status': 401})}\n"
            )
        )

        # 1. DB/CRUD Lambda (VPC-attached for private RDS PostgreSQL 18.3-R2 access)
        api_fn = lambda_.Function(
            self,
            "ApiFunction",
            runtime=lambda_.Runtime.PYTHON_3_14,
            architecture=lambda_.Architecture.ARM_64,
            handler="onech.aiapps.handlers.api_handler.handler",
            code=lambda_code,
            memory_size=512,
            timeout=cdk.Duration.seconds(25),
            vpc=vpc,
            log_retention=logs.RetentionDays.ONE_MONTH,
            environment={
                "DEPLOY_ENV": deploy_env,
                "DB_SECRET_ARN": db_secret.secret_arn,
                "POWERTOOLS_SERVICE_NAME": "onech-api",
            },
        )
        db_secret.grant_read(api_fn)
        ec2.CfnSecurityGroupIngress(
            self,
            "ApiToDbIngress",
            group_id=db_security_group.security_group_id,
            ip_protocol="tcp",
            from_port=5432,
            to_port=5432,
            source_security_group_id=api_fn.connections.security_groups[0].security_group_id,
            description="Allow ARM64 API Lambda to reach RDS PostgreSQL 18.3-R2",
        )

        # HTTP API (~70% cheaper than REST API) with native Cognito JWT authorizer + CORS preflight
        jwt_authorizer = apigwv2_auth.HttpUserPoolAuthorizer(
            "CognitoAuthorizer",
            user_pool,
            user_pool_clients=[user_pool_client],
        )
        http_api = apigwv2.HttpApi(
            self,
            "HttpApi",
            cors_preflight=apigwv2.CorsPreflightOptions(
                allow_headers=["authorization", "content-type"],
                allow_methods=[
                    apigwv2.CorsHttpMethod.GET,
                    apigwv2.CorsHttpMethod.POST,
                    apigwv2.CorsHttpMethod.PUT,
                    apigwv2.CorsHttpMethod.DELETE,
                    apigwv2.CorsHttpMethod.OPTIONS,
                ],
                allow_origins=["*"],
                max_age=cdk.Duration.hours(1),
            ),
        )
        http_api.add_routes(
            path="/api/{proxy+}",
            methods=[apigwv2.HttpMethod.ANY],
            integration=apigwv2_int.HttpLambdaIntegration("ApiIntegration", api_fn),
            authorizer=jwt_authorizer,
        )

        # 2. Streaming LLM Lambda (outside VPC -> $0 NAT tax, SSE up to 15 min via Function URL)
        # Authenticates end-user Cognito JWT in-handler before invoking Bedrock (fail-closed 401).
        chat_fn = lambda_.Function(
            self,
            "ChatStreamFunction",
            runtime=lambda_.Runtime.PYTHON_3_14,
            architecture=lambda_.Architecture.ARM_64,
            handler="onech.aiapps.handlers.chat_stream.handler",
            code=lambda_code,
            memory_size=512,
            timeout=cdk.Duration.minutes(5),
            log_retention=logs.RetentionDays.ONE_MONTH,
            environment={
                "DEPLOY_ENV": deploy_env,
                "COGNITO_USER_POOL_ID": user_pool.user_pool_id,
                "COGNITO_CLIENT_ID": user_pool_client.user_pool_client_id,
                "POWERTOOLS_SERVICE_NAME": "onech-chat",
            },
        )
        # Enforce in-region Bedrock foundation models only (data_residency: region_only)
        chat_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "bedrock:InvokeModel",
                    "bedrock:InvokeModelWithResponseStream",
                ],
                resources=[f"arn:aws:bedrock:{self.region}::foundation-model/*"],
            )
        )
        chat_url = chat_fn.add_function_url(
            auth_type=lambda_.FunctionUrlAuthType.AWS_IAM,
            invoke_mode=lambda_.InvokeMode.RESPONSE_STREAM,
        )

        # 3. Static SPA Bucket (React 19 + Vite 8 + Tailwind CSS v4) behind CloudFront OAC
        spa_bucket = s3.Bucket(
            self,
            "SpaBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=removal,
            auto_delete_objects=not is_prod,
        )

        http_api_domain = cdk.Fn.select(2, cdk.Fn.split("/", http_api.api_endpoint))

        security_headers_policy = cloudfront.ResponseHeadersPolicy(
            self,
            "SpaSecurityHeadersPolicy",
            comment="HSTS + strict CSP + clickjacking/MIME protection for onech-aiapps",
            security_headers_behavior=cloudfront.ResponseSecurityHeadersBehavior(
                strict_transport_security=cloudfront.ResponseHeadersStrictTransportSecurity(
                    access_control_max_age=cdk.Duration.days(365),
                    include_subdomains=True,
                    preload=True,
                    override=True,
                ),
                content_security_policy=cloudfront.ResponseHeadersContentSecurityPolicy(
                    content_security_policy=(
                        "default-src 'self'; "
                        "script-src 'self'; "
                        "style-src 'self' 'unsafe-inline'; "
                        "img-src 'self' data: blob:; "
                        "font-src 'self' data:; "
                        "connect-src 'self' https://*.amazonaws.com; "
                        "frame-ancestors 'none'; "
                        "base-uri 'self'; "
                        "object-src 'none'"
                    ),
                    override=True,
                ),
                content_type_options=cloudfront.ResponseHeadersContentTypeOptions(override=True),
                frame_options=cloudfront.ResponseHeadersFrameOptions(
                    frame_option=cloudfront.HeadersFrameOption.DENY,
                    override=True,
                ),
                referrer_policy=cloudfront.ResponseHeadersReferrerPolicy(
                    referrer_policy=cloudfront.HeadersReferrerPolicy.STRICT_ORIGIN_WHEN_CROSS_ORIGIN,
                    override=True,
                ),
                xss_protection=cloudfront.ResponseHeadersXSSProtection(
                    protection=True,
                    mode_block=True,
                    override=True,
                ),
            ),
        )

        # SPA client-side routing on default_behavior ONLY (so /api/* and /stream/* 403/404
        # responses are NEVER masked as 200 /index.html).
        spa_rewrite_fn = cloudfront.Function(
            self,
            "SpaRewriteFn",
            code=cloudfront.FunctionCode.from_inline(
                "function handler(event) {\n"
                "  var req = event.request;\n"
                "  var uri = req.uri;\n"
                "  if (!uri.includes('.')) {\n"
                "    req.uri = '/index.html';\n"
                "  }\n"
                "  return req;\n"
                "}\n"
            ),
        )

        # Note: CloudFront enforces TLSv1 on the default *.cloudfront.net certificate;
        # TLSv1.2_2021 activates once a custom ACM certificate + domain_names are attached.
        distribution = cloudfront.Distribution(
            self,
            "SpaDistribution",
            default_root_object="index.html",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(spa_bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                response_headers_policy=security_headers_policy,
                function_associations=[
                    cloudfront.FunctionAssociation(
                        function=spa_rewrite_fn,
                        event_type=cloudfront.FunctionEventType.VIEWER_REQUEST,
                    )
                ],
            ),
            additional_behaviors={
                "/api/*": cloudfront.BehaviorOptions(
                    origin=origins.HttpOrigin(http_api_domain),
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                    cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                    response_headers_policy=security_headers_policy,
                ),
                "/stream/*": cloudfront.BehaviorOptions(
                    origin=origins.FunctionUrlOrigin.with_origin_access_control(chat_url),
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                    cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                    response_headers_policy=security_headers_policy,
                ),
            },
        )

        if BLUEPRINT_DIST.is_dir():
            s3deploy.BucketDeployment(
                self,
                "BlueprintSiteDeployment",
                sources=[s3deploy.Source.asset(str(BLUEPRINT_DIST))],
                destination_bucket=spa_bucket,
                distribution=distribution,
                distribution_paths=["/*"],
            )

        cdk.CfnOutput(self, "CloudFrontUrl", value=f"https://{distribution.distribution_domain_name}")
        cdk.CfnOutput(self, "HttpApiUrl", value=http_api.api_endpoint)
        cdk.CfnOutput(self, "UserPoolId", value=user_pool.user_pool_id)
        cdk.CfnOutput(self, "UserPoolClientId", value=user_pool_client.user_pool_client_id)
