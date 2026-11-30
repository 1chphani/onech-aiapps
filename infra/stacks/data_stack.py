"""Data stack: VPC + Graviton Amazon RDS PostgreSQL 18.3-R2 (pgvector + graph tables)."""

from __future__ import annotations

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_rds as rds
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct


class DataStack(cdk.Stack):
    """Provisions a cost-conscious VPC and Graviton RDS PostgreSQL 18.3-R2 instance."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        deploy_env: str,
        **kwargs: object,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)  # type: ignore[arg-type]

        is_prod = deploy_env == "prod"

        # Avoid NAT Gateways in dev (0 NAT GWs -> $0 NAT tax); use 1 NAT GW in small prod.
        self.vpc = ec2.Vpc(
            self,
            "AppVpc",
            max_azs=2,
            nat_gateways=1 if is_prod else 0,
            subnet_configuration=[
                ec2.SubnetConfiguration(
                    name="public",
                    subnet_type=ec2.SubnetType.PUBLIC,
                    cidr_mask=24,
                ),
                ec2.SubnetConfiguration(
                    name="private",
                    subnet_type=(
                        ec2.SubnetType.PRIVATE_WITH_EGRESS
                        if is_prod
                        else ec2.SubnetType.PRIVATE_ISOLATED
                    ),
                    cidr_mask=24,
                ),
            ],
        )

        # Free Gateway VPC Endpoints for S3 (zero hourly cost)
        self.vpc.add_gateway_endpoint(
            "S3Endpoint",
            service=ec2.GatewayVpcEndpointAwsService.S3,
        )

        # Private Interface Endpoint for Secrets Manager so isolated-subnet Lambdas
        # can fetch RDS credentials without requiring a NAT Gateway.
        self.vpc.add_interface_endpoint(
            "SecretsManagerEndpoint",
            service=ec2.InterfaceVpcEndpointAwsService.SECRETS_MANAGER,
            subnets=ec2.SubnetSelection(
                subnet_type=(
                    ec2.SubnetType.PRIVATE_WITH_EGRESS
                    if is_prod
                    else ec2.SubnetType.PRIVATE_ISOLATED
                )
            ),
            private_dns_enabled=True,
        )

        self.db_security_group = ec2.SecurityGroup(
            self,
            "PostgresSg",
            vpc=self.vpc,
            description="Security group for Graviton RDS PostgreSQL 18.3-R2",
            allow_all_outbound=False,
        )

        instance_type = ec2.InstanceType.of(
            ec2.InstanceClass.BURSTABLE4_GRAVITON,
            ec2.InstanceSize.SMALL if is_prod else ec2.InstanceSize.MICRO,
        )

        self.db_instance = rds.DatabaseInstance(
            self,
            "PostgresDb",
            engine=rds.DatabaseInstanceEngine.postgres(
                version=rds.PostgresEngineVersion.of("18.3", "18"),
            ),
            instance_type=instance_type,
            vpc=self.vpc,
            vpc_subnets=ec2.SubnetSelection(
                subnet_type=(
                    ec2.SubnetType.PRIVATE_WITH_EGRESS
                    if is_prod
                    else ec2.SubnetType.PRIVATE_ISOLATED
                )
            ),
            security_groups=[self.db_security_group],
            database_name="appdb",
            credentials=rds.Credentials.from_generated_secret("appadmin"),
            allocated_storage=20,
            max_allocated_storage=100,
            storage_type=rds.StorageType.GP3,
            storage_encrypted=True,
            multi_az=is_prod,
            publicly_accessible=False,
            deletion_protection=is_prod,
            backup_retention=cdk.Duration.days(7 if is_prod else 1),
            removal_policy=(
                cdk.RemovalPolicy.RETAIN if is_prod else cdk.RemovalPolicy.DESTROY
            ),
        )

        assert self.db_instance.secret is not None
        self.db_secret: secretsmanager.ISecret = self.db_instance.secret

        cdk.CfnOutput(self, "DbEndpoint", value=self.db_instance.db_instance_endpoint_address)
        cdk.CfnOutput(self, "DbSecretArn", value=self.db_secret.secret_arn)
