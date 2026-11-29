"""Phase 1 jsii-safe CDK constructs for `onech-aiapps-cdk`.

Every construct `__init__` accepts flat typed primitive or CDK-interface parameters
only (no Pydantic models, no `*args`/`**kwargs`) so the Phase 3 TypeScript + jsii
port remains mechanically 1:1.
"""

from __future__ import annotations

import re

import aws_cdk as cdk
from aws_cdk import aws_apigatewayv2 as apigwv2
from aws_cdk import aws_apigatewayv2_authorizers as apigwv2_auth
from aws_cdk import aws_apigatewayv2_integrations as apigwv2_int
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_rds as rds
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as sfn_tasks
from cdk_nag import NagPackSuppression, NagSuppressions
from constructs import Construct

from onech.aiapps.errors import ConfigError, ResidencyError

__all__ = [
    "IDP_ACCELERATOR_PACKAGE",
    "RESTRICTED_RESIDENCY_MODES",
    "Api",
    "Auth",
    "ControlPlane",
    "Database",
    "ErpConnector",
    "IngestBucket",
    "Workflow",
    "resource_name",
]

IDP_ACCELERATOR_PACKAGE: str = "cdklabs.genai-idp==0.3.1"
RESTRICTED_RESIDENCY_MODES: frozenset[str] = frozenset({"region_only", "sg_only"})

_DEFAULT_INLINE_HANDLER = (
    "def handler(event, context):\n    return {'statusCode': 200, 'body': 'ok'}\n"
)


def resource_name(customer: str, env_name: str, purpose: str) -> str:
    """Return a deterministic lowercase hyphenated AWS resource name."""
    raw = f"onech-{customer}-{env_name}-{purpose}".lower()
    sanitized = re.sub(r"[^a-z0-9-]+", "-", raw).strip("-")
    return re.sub(r"-{2,}", "-", sanitized)


def _create_lambda_execution_role(
    scope: Construct,
    construct_id: str,
    *,
    log_group: logs.ILogGroup,
) -> iam.Role:
    """Create a least-privilege Lambda execution role without AWS managed policies."""
    role = iam.Role(
        scope,
        construct_id,
        assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
    )
    role.add_to_policy(
        iam.PolicyStatement(
            sid="WriteOwnLogGroup",
            actions=[
                "logs:CreateLogStream",
                "logs:PutLogEvents",
            ],
            resources=[f"{log_group.log_group_arn}:*"],
        )
    )
    NagSuppressions.add_resource_suppressions(
        role,
        [
            NagPackSuppression(
                id="AwsSolutions-IAM5",
                reason=(
                    "CloudWatch Logs log stream ARN requires trailing ':*' scoped to "
                    "this function's dedicated LogGroup."
                ),
            )
        ],
        apply_to_children=True,
    )
    return role


def _create_kms_key(
    scope: Construct,
    construct_id: str,
    *,
    customer: str,
    env_name: str,
    purpose: str,
    removal_policy: cdk.RemovalPolicy,
) -> kms.Key:
    """Create a customer-managed KMS key with automatic annual rotation enabled."""
    key = kms.Key(
        scope,
        construct_id,
        alias=f"alias/{resource_name(customer, env_name, purpose)}",
        description=f"1CloudHub AI apps CMK for {customer} ({env_name}, {purpose})",
        enable_key_rotation=True,
        removal_policy=removal_policy,
    )
    # Allow CloudWatch Logs in the stack's region/account to encrypt log groups with this CMK.
    stack = cdk.Stack.of(scope)
    key.add_to_resource_policy(
        iam.PolicyStatement(
            sid="AllowCloudWatchLogsUseOfKey",
            principals=[iam.ServicePrincipal(f"logs.{stack.region}.amazonaws.com")],
            actions=[
                "kms:Encrypt*",
                "kms:Decrypt*",
                "kms:ReEncrypt*",
                "kms:GenerateDataKey*",
                "kms:Describe*",
            ],
            resources=["*"],
            conditions={
                "ArnLike": {
                    "kms:EncryptionContext:aws:logs:arn": (
                        f"arn:{stack.partition}:logs:{stack.region}:{stack.account}:log-group:*"
                    )
                }
            },
        )
    )
    return key


class ControlPlane(Construct):
    """Pooled 1CloudHub Control Plane (tenant registry + CMK, ADR 0001 default)."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        kms_key: kms.IKey | None = None,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        self._kms_key: kms.IKey = (
            kms_key
            if kms_key is not None
            else _create_kms_key(
                self,
                "ControlPlaneKey",
                customer=customer,
                env_name=env_name,
                purpose="control-plane",
                removal_policy=removal_policy,
            )
        )

        self._tenant_registry_table = dynamodb.Table(
            self,
            "TenantRegistryTable",
            table_name=resource_name(customer, env_name, "tenant-registry"),
            partition_key=dynamodb.Attribute(
                name="tenant_id",
                type=dynamodb.AttributeType.STRING,
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            encryption=dynamodb.TableEncryption.CUSTOMER_MANAGED,
            encryption_key=self._kms_key,
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True
            ),
            removal_policy=removal_policy,
        )

    @property
    def kms_key(self) -> kms.IKey:
        return self._kms_key

    @property
    def tenant_registry_table(self) -> dynamodb.Table:
        return self._tenant_registry_table

    def grant_read_tenants(self, grantee: iam.IGrantable) -> iam.Grant:
        """Grant read-only access to the tenant registry table."""
        return self._tenant_registry_table.grant_read_data(grantee)

    def grant_write_tenants(self, grantee: iam.IGrantable) -> iam.Grant:
        """Grant read/write access to the tenant registry table."""
        return self._tenant_registry_table.grant_read_write_data(grantee)


class IngestBucket(Construct):
    """KMS-encrypted, SSL-only, versioned S3 bucket with server access logging."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        kms_key: kms.IKey | None = None,
        access_logs_bucket: s3.IBucket | None = None,
        bucket_name: str | None = None,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        self._kms_key: kms.IKey = (
            kms_key
            if kms_key is not None
            else _create_kms_key(
                self,
                "IngestKey",
                customer=customer,
                env_name=env_name,
                purpose="ingest",
                removal_policy=removal_policy,
            )
        )

        if access_logs_bucket is not None:
            self._access_logs_bucket: s3.IBucket = access_logs_bucket
        else:
            logs_bucket = s3.Bucket(
                self,
                "AccessLogsBucket",
                bucket_name=resource_name(customer, env_name, "ingest-access-logs"),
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
                        reason="Dedicated S3 server access logs bucket cannot log to itself.",
                    )
                ],
            )
            self._access_logs_bucket = logs_bucket

        self._bucket = s3.Bucket(
            self,
            "Bucket",
            bucket_name=bucket_name or resource_name(customer, env_name, "ingest"),
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.KMS,
            encryption_key=self._kms_key,
            bucket_key_enabled=True,
            enforce_ssl=True,
            versioned=True,
            server_access_logs_bucket=self._access_logs_bucket,
            server_access_logs_prefix="ingest/",
            removal_policy=removal_policy,
        )

    @property
    def kms_key(self) -> kms.IKey:
        return self._kms_key

    @property
    def bucket(self) -> s3.Bucket:
        return self._bucket

    @property
    def access_logs_bucket(self) -> s3.IBucket:
        return self._access_logs_bucket

    def grant_read(self, grantee: iam.IGrantable) -> iam.Grant:
        """Grant read access to the ingest bucket."""
        return self._bucket.grant_read(grantee)

    def grant_read_write(self, grantee: iam.IGrantable) -> iam.Grant:
        """Grant read/write access to the ingest bucket."""
        return self._bucket.grant_read_write(grantee)


class Auth(Construct):
    """Cognito User Pool (native or federated) with strong password policy and MFA."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        auth_mode: str = "cognito_native",
        mfa_required: bool = True,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        if auth_mode not in {"cognito_native", "cognito_federated", "oidc_direct_api", "m2m"}:
            raise ConfigError(
                f"Unsupported auth_mode {auth_mode!r}.",
                code="ONECH_CONFIG_INVALID",
                valid_values=["cognito_native", "cognito_federated", "oidc_direct_api", "m2m"],
            )

        self._auth_mode = auth_mode
        self._user_pool = cognito.UserPool(
            self,
            "UserPool",
            user_pool_name=resource_name(customer, env_name, "users"),
            self_sign_up_enabled=False,
            sign_in_aliases=cognito.SignInAliases(email=True),
            mfa=cognito.Mfa.REQUIRED if mfa_required else cognito.Mfa.OPTIONAL,
            mfa_second_factor=cognito.MfaSecondFactor(sms=False, otp=True),
            password_policy=cognito.PasswordPolicy(
                min_length=12,
                require_lowercase=True,
                require_uppercase=True,
                require_digits=True,
                require_symbols=True,
            ),
            feature_plan=cognito.FeaturePlan.PLUS,
            standard_threat_protection_mode=cognito.StandardThreatProtectionMode.FULL_FUNCTION,
            removal_policy=removal_policy,
        )
        if not mfa_required:
            NagSuppressions.add_resource_suppressions(
                self._user_pool,
                [
                    NagPackSuppression(
                        id="AwsSolutions-COG2",
                        reason="MFA explicitly configured as optional for non-production environment.",
                    )
                ],
            )

        self._user_pool_client = self._user_pool.add_client(
            "AppClient",
            user_pool_client_name=resource_name(customer, env_name, "app"),
            auth_flows=cognito.AuthFlow(user_srp=True),
            generate_secret=False,
        )

    @property
    def auth_mode(self) -> str:
        return self._auth_mode

    @property
    def user_pool(self) -> cognito.UserPool:
        return self._user_pool

    @property
    def user_pool_client(self) -> cognito.UserPoolClient:
        return self._user_pool_client


class Database(Construct):
    """Graviton RDS PostgreSQL 18.3-R2 (`db.t4g.*`) with KMS encryption and deterministic naming."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        vpc: ec2.IVpc | None = None,
        kms_key: kms.IKey | None = None,
        instance_class: str = "t4g.medium",
        multi_az: bool = False,
        enable_iam_auth: bool = True,
        port: int = 5433,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        self._kms_key: kms.IKey = (
            kms_key
            if kms_key is not None
            else _create_kms_key(
                self,
                "DatabaseKey",
                customer=customer,
                env_name=env_name,
                purpose="database",
                removal_policy=removal_policy,
            )
        )

        if vpc is not None:
            self._vpc: ec2.IVpc = vpc
        else:
            flow_log_group = logs.LogGroup(
                self,
                "VpcFlowLogs",
                log_group_name=f"/onech/{customer}/{env_name}/vpc-flow-logs",
                retention=logs.RetentionDays.THREE_MONTHS,
                encryption_key=self._kms_key,
                removal_policy=removal_policy,
            )
            isolated_vpc = ec2.Vpc(
                self,
                "DatabaseVpc",
                vpc_name=resource_name(customer, env_name, "db-vpc"),
                max_azs=2,
                nat_gateways=0,
                subnet_configuration=[
                    ec2.SubnetConfiguration(
                        name="isolated",
                        subnet_type=ec2.SubnetType.PRIVATE_ISOLATED,
                        cidr_mask=24,
                    )
                ],
            )
            isolated_vpc.add_flow_log(
                "FlowLog",
                destination=ec2.FlowLogDestination.to_cloud_watch_logs(flow_log_group),
            )
            self._vpc = isolated_vpc

        db_name = f"onech_{re.sub(r'[^a-z0-9]+', '_', customer.lower()).strip('_')}"
        self._credentials_secret = secretsmanager.Secret(
            self,
            "CredentialsSecret",
            secret_name=f"onech/{customer}/{env_name}/db-credentials",
            encryption_key=self._kms_key,
            generate_secret_string=secretsmanager.SecretStringGenerator(
                secret_string_template='{"username":"onech_migrator"}',
                generate_string_key="password",
                exclude_punctuation=True,
                password_length=32,
            ),
            removal_policy=removal_policy,
        )
        NagSuppressions.add_resource_suppressions(
            self._credentials_secret,
            [
                NagPackSuppression(
                    id="AwsSolutions-SMG4",
                    reason=(
                        "Database migrator secret rotation is scheduled out-of-band via "
                        "RDS IAM auth for runtime connections and controlled rotation windows."
                    ),
                )
            ],
        )

        self._instance = rds.DatabaseInstance(
            self,
            "PostgresInstance",
            instance_identifier=resource_name(customer, env_name, "pg"),
            database_name=db_name,
            engine=rds.DatabaseInstanceEngine.postgres(
                version=rds.PostgresEngineVersion.VER_18_3,
            ),
            instance_type=ec2.InstanceType(instance_class),
            vpc=self._vpc,
            vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_ISOLATED),
            credentials=rds.Credentials.from_secret(self._credentials_secret),
            multi_az=multi_az,
            publicly_accessible=False,
            storage_encrypted=True,
            storage_encryption_key=self._kms_key,
            iam_authentication=enable_iam_auth,
            port=port,
            backup_retention=cdk.Duration.days(7),
            deletion_protection=(removal_policy == cdk.RemovalPolicy.RETAIN),
            cloudwatch_logs_exports=["postgresql"],
            removal_policy=removal_policy,
        )
        if not multi_az:
            NagSuppressions.add_resource_suppressions(
                self._instance,
                [
                    NagPackSuppression(
                        id="AwsSolutions-RDS3",
                        reason=(
                            "Single-AZ Graviton RDS PostgreSQL 18.3-R2 explicitly configured; "
                            "multi_az=True enables Multi-AZ for production HA."
                        ),
                    )
                ],
            )
        if removal_policy != cdk.RemovalPolicy.RETAIN:
            NagSuppressions.add_resource_suppressions(
                self._instance,
                [
                    NagPackSuppression(
                        id="AwsSolutions-RDS10",
                        reason="Deletion protection disabled only for non-RETAIN dev/test stacks.",
                    )
                ],
            )

    @property
    def kms_key(self) -> kms.IKey:
        return self._kms_key

    @property
    def vpc(self) -> ec2.IVpc:
        return self._vpc

    @property
    def credentials_secret(self) -> secretsmanager.Secret:
        return self._credentials_secret

    @property
    def instance(self) -> rds.DatabaseInstance:
        return self._instance

    def grant_connect(self, grantee: iam.IGrantable, db_user: str = "onech_app") -> iam.Grant:
        """Grant IAM database authentication for the least-privilege app role."""
        return self._instance.grant_connect(grantee, db_user)


class Api(Construct):
    """ARM64 Python 3.14 API Lambda + HTTP API Gateway with optional Cognito JWT authorizer."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        region: str,
        tenancy_mode: str = "pooled",
        data_residency: str = "region_only",
        user_pool: cognito.IUserPool | None = None,
        user_pool_client: cognito.IUserPoolClient | None = None,
        kms_key: kms.IKey | None = None,
        code_asset_path: str | None = None,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        self._kms_key: kms.IKey = (
            kms_key
            if kms_key is not None
            else _create_kms_key(
                self,
                "ApiKey",
                customer=customer,
                env_name=env_name,
                purpose="api",
                removal_policy=removal_policy,
            )
        )

        fn_log_group = logs.LogGroup(
            self,
            "ApiFunctionLogs",
            log_group_name=f"/onech/{customer}/{env_name}/api",
            retention=logs.RetentionDays.THREE_MONTHS,
            encryption_key=self._kms_key,
            removal_policy=removal_policy,
        )
        exec_role = _create_lambda_execution_role(
            self,
            "ApiExecutionRole",
            log_group=fn_log_group,
        )

        lambda_code = (
            lambda_.Code.from_asset(code_asset_path)
            if code_asset_path is not None
            else lambda_.Code.from_inline(_DEFAULT_INLINE_HANDLER)
        )
        handler_name = "app.handler.handler" if code_asset_path is not None else "index.handler"

        self._function = lambda_.Function(
            self,
            "ApiFunction",
            function_name=resource_name(customer, env_name, "api"),
            runtime=lambda_.Runtime.PYTHON_3_14,
            architecture=lambda_.Architecture.ARM_64,
            handler=handler_name,
            code=lambda_code,
            role=exec_role,
            log_group=fn_log_group,
            memory_size=512,
            timeout=cdk.Duration.seconds(25),
            environment={
                "ONECH_CUSTOMER": customer,
                "ONECH_ENV": env_name,
                "ONECH_REGION": region,
                "ONECH_TENANCY_MODE": tenancy_mode,
                "ONECH_DATA_RESIDENCY": data_residency,
                "POWERTOOLS_SERVICE_NAME": f"onech-{customer}-api",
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

        api_access_logs = logs.LogGroup(
            self,
            "HttpApiAccessLogs",
            log_group_name=f"/onech/{customer}/{env_name}/http-api-access",
            retention=logs.RetentionDays.THREE_MONTHS,
            encryption_key=self._kms_key,
            removal_policy=removal_policy,
        )

        self._http_api = apigwv2.HttpApi(
            self,
            "HttpApi",
            api_name=resource_name(customer, env_name, "http-api"),
        )
        default_stage = self._http_api.default_stage
        if default_stage is not None:
            cfn_stage = default_stage.node.default_child
            if isinstance(cfn_stage, apigwv2.CfnStage):
                cfn_stage.access_log_settings = apigwv2.CfnStage.AccessLogSettingsProperty(
                    destination_arn=api_access_logs.log_group_arn,
                    format=(
                        '{"requestId":"$context.requestId","ip":"$context.identity.sourceIp",'
                        '"method":"$context.httpMethod","route":"$context.routeKey",'
                        '"status":"$context.status"}'
                    ),
                )

        authorizer: apigwv2.IHttpRouteAuthorizer | None = None
        if user_pool is not None and user_pool_client is not None:
            authorizer = apigwv2_auth.HttpUserPoolAuthorizer(
                "CognitoAuthorizer",
                user_pool,
                user_pool_clients=[user_pool_client],
            )

        routes = self._http_api.add_routes(
            path="/api/{proxy+}",
            methods=[apigwv2.HttpMethod.ANY],
            integration=apigwv2_int.HttpLambdaIntegration("ApiIntegration", self._function),
            authorizer=authorizer,
        )
        if authorizer is None:
            for route in routes:
                NagSuppressions.add_resource_suppressions(
                    route,
                    [
                        NagPackSuppression(
                            id="AwsSolutions-APIG4",
                            reason=(
                                "Auth capability not activated in this Solution; "
                                "authorizer is attached whenever core.auth is enabled."
                            ),
                        )
                    ],
                )

    @property
    def function(self) -> lambda_.Function:
        return self._function

    @property
    def http_api(self) -> apigwv2.HttpApi:
        return self._http_api

    def grant_invoke(self, grantee: iam.IGrantable) -> iam.Grant:
        """Grant permission to invoke the API Lambda function."""
        return self._function.grant_invoke(grantee)


class Workflow(Construct):
    """Bounded Step Functions DAG over `StepEnvelope[T]` (BDA off by default)."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        region: str,
        data_residency: str = "region_only",
        timeout_minutes: int = 60,
        max_steps: int = 10,
        max_hops: int = 10,
        max_retries: int = 2,
        enable_bda: bool = False,
        kms_key: kms.IKey | None = None,
        code_asset_path: str | None = None,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        if enable_bda and data_residency in RESTRICTED_RESIDENCY_MODES:
            raise ResidencyError(
                f"Bedrock Data Automation (enable_bda=True) is not permitted under "
                f"data_residency={data_residency!r} in region {region!r}.",
                code="ONECH_RESIDENCY_BDA_REJECTED",
                valid_values=["enable_bda=False"],
                remediation=(
                    "Keep enable_bda=False (default) under region_only/sg_only residency "
                    "and use in-region Textract or Vision LLM extraction."
                ),
                doc_path="docs/spec.md",
            )

        self._enable_bda = enable_bda
        self._idp_accelerator_package = IDP_ACCELERATOR_PACKAGE
        self._kms_key: kms.IKey = (
            kms_key
            if kms_key is not None
            else _create_kms_key(
                self,
                "WorkflowKey",
                customer=customer,
                env_name=env_name,
                purpose="workflow",
                removal_policy=removal_policy,
            )
        )

        worker_log_group = logs.LogGroup(
            self,
            "WorkerFunctionLogs",
            log_group_name=f"/onech/{customer}/{env_name}/workflow-worker",
            retention=logs.RetentionDays.THREE_MONTHS,
            encryption_key=self._kms_key,
            removal_policy=removal_policy,
        )
        worker_role = _create_lambda_execution_role(
            self,
            "WorkerExecutionRole",
            log_group=worker_log_group,
        )

        lambda_code = (
            lambda_.Code.from_asset(code_asset_path)
            if code_asset_path is not None
            else lambda_.Code.from_inline(_DEFAULT_INLINE_HANDLER)
        )
        handler_name = "app.worker.handler" if code_asset_path is not None else "index.handler"

        self._worker_function = lambda_.Function(
            self,
            "WorkerFunction",
            function_name=resource_name(customer, env_name, "workflow-worker"),
            runtime=lambda_.Runtime.PYTHON_3_14,
            architecture=lambda_.Architecture.ARM_64,
            handler=handler_name,
            code=lambda_code,
            role=worker_role,
            log_group=worker_log_group,
            memory_size=512,
            timeout=cdk.Duration.minutes(5),
            environment={
                "ONECH_CUSTOMER": customer,
                "ONECH_ENV": env_name,
                "ONECH_REGION": region,
                "ONECH_DATA_RESIDENCY": data_residency,
                "ONECH_MAX_STEPS": str(max_steps),
                "ONECH_MAX_HOPS": str(max_hops),
                "ONECH_ENABLE_BDA": "true" if enable_bda else "false",
            },
        )
        NagSuppressions.add_resource_suppressions(
            self._worker_function,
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

        sfn_log_group = logs.LogGroup(
            self,
            "StateMachineLogs",
            log_group_name=f"/onech/{customer}/{env_name}/workflow-sfn",
            retention=logs.RetentionDays.THREE_MONTHS,
            encryption_key=self._kms_key,
            removal_policy=removal_policy,
        )

        step_task = sfn_tasks.LambdaInvoke(
            self,
            "ExecuteBoundedStep",
            lambda_function=self._worker_function,
            output_path="$.Payload",
            retry_on_service_exceptions=False,
        )
        if max_retries > 0:
            step_task.add_retry(
                max_attempts=max_retries,
                interval=cdk.Duration.seconds(2),
                backoff_rate=2.0,
            )

        self._state_machine = sfn.StateMachine(
            self,
            "StateMachine",
            state_machine_name=resource_name(customer, env_name, "workflow"),
            definition_body=sfn.DefinitionBody.from_chainable(step_task),
            timeout=cdk.Duration.minutes(timeout_minutes),
            tracing_enabled=True,
            logs=sfn.LogOptions(
                destination=sfn_log_group,
                level=sfn.LogLevel.ALL,
            ),
        )
        # Step Functions log delivery and X-Ray tracing generate narrow service-required wildcards.
        NagSuppressions.add_resource_suppressions(
            self._state_machine,
            [
                NagPackSuppression(
                    id="AwsSolutions-IAM5",
                    reason=(
                        "Step Functions CloudWatch Logs delivery, X-Ray tracing, and versioned "
                        "Lambda invoke ARN require service-mandated wildcard suffixes."
                    ),
                )
            ],
            apply_to_children=True,
        )

    @property
    def enable_bda(self) -> bool:
        return self._enable_bda

    @property
    def idp_accelerator_package(self) -> str:
        return self._idp_accelerator_package

    @property
    def worker_function(self) -> lambda_.Function:
        return self._worker_function

    @property
    def state_machine(self) -> sfn.StateMachine:
        return self._state_machine

    def grant_start_execution(self, grantee: iam.IGrantable) -> iam.Grant:
        """Grant permission to start bounded workflow executions."""
        return self._state_machine.grant_start_execution(grantee)


class ErpConnector(Construct):
    """SAP ERP connector construct (synthesized ONLY when `core.sap` is activated)."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        env_name: str,
        sap_kind: str = "s4_odata",
        write_mode: str = "prefill",
        base_url_secret_arn: str | None = None,
        kms_key: kms.IKey | None = None,
        code_asset_path: str | None = None,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        if sap_kind not in {"ecc_btp_proxy", "s4_odata", "b1"}:
            raise ConfigError(
                f"Unsupported sap_kind {sap_kind!r}.",
                code="ONECH_CONFIG_INVALID",
                valid_values=["ecc_btp_proxy", "s4_odata", "b1"],
            )
        if write_mode not in {"prefill", "post"}:
            raise ConfigError(
                f"Unsupported write_mode {write_mode!r}.",
                code="ONECH_CONFIG_INVALID",
                valid_values=["prefill", "post"],
            )

        self._sap_kind = sap_kind
        self._write_mode = write_mode
        self._kms_key: kms.IKey = (
            kms_key
            if kms_key is not None
            else _create_kms_key(
                self,
                "ErpKey",
                customer=customer,
                env_name=env_name,
                purpose="sap",
                removal_policy=removal_policy,
            )
        )

        if base_url_secret_arn is not None:
            self._secret: secretsmanager.ISecret = secretsmanager.Secret.from_secret_complete_arn(
                self,
                "SapBaseUrlSecret",
                base_url_secret_arn,
            )
        else:
            managed_secret = secretsmanager.Secret(
                self,
                "SapBaseUrlSecret",
                secret_name=f"onech/{customer}/{env_name}/sap-credentials",
                encryption_key=self._kms_key,
                removal_policy=removal_policy,
            )
            NagSuppressions.add_resource_suppressions(
                managed_secret,
                [
                    NagPackSuppression(
                        id="AwsSolutions-SMG4",
                        reason="SAP Basis owns external ERP credential rotation schedule.",
                    )
                ],
            )
            self._secret = managed_secret

        erp_log_group = logs.LogGroup(
            self,
            "ErpConnectorLogs",
            log_group_name=f"/onech/{customer}/{env_name}/sap-connector",
            retention=logs.RetentionDays.THREE_MONTHS,
            encryption_key=self._kms_key,
            removal_policy=removal_policy,
        )
        erp_role = _create_lambda_execution_role(
            self,
            "ErpExecutionRole",
            log_group=erp_log_group,
        )

        lambda_code = (
            lambda_.Code.from_asset(code_asset_path)
            if code_asset_path is not None
            else lambda_.Code.from_inline(_DEFAULT_INLINE_HANDLER)
        )
        handler_name = "app.sap.handler" if code_asset_path is not None else "index.handler"

        self._connector_function = lambda_.Function(
            self,
            "SapConnectorFunction",
            function_name=resource_name(customer, env_name, "sap-connector"),
            runtime=lambda_.Runtime.PYTHON_3_14,
            architecture=lambda_.Architecture.ARM_64,
            handler=handler_name,
            code=lambda_code,
            role=erp_role,
            log_group=erp_log_group,
            memory_size=512,
            timeout=cdk.Duration.seconds(30),
            environment={
                "ONECH_CUSTOMER": customer,
                "ONECH_ENV": env_name,
                "ONECH_SAP_KIND": sap_kind,
                "ONECH_SAP_WRITE_MODE": write_mode,
                "ONECH_SAP_SECRET_ARN": self._secret.secret_arn,
            },
        )
        NagSuppressions.add_resource_suppressions(
            self._connector_function,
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
        self._secret.grant_read(self._connector_function)

    @property
    def sap_kind(self) -> str:
        return self._sap_kind

    @property
    def write_mode(self) -> str:
        return self._write_mode

    @property
    def secret(self) -> secretsmanager.ISecret:
        return self._secret

    @property
    def connector_function(self) -> lambda_.Function:
        return self._connector_function

    def grant_read_secret(self, grantee: iam.IGrantable) -> iam.Grant:
        """Grant read access to the SAP endpoint/credentials secret."""
        return self._secret.grant_read(grantee)
