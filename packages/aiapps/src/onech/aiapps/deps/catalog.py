"""Declarative Phase 1 capability catalog for requirement-driven dependency expansion."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

__all__ = [
    "CAPABILITY_CATALOG",
    "RECIPES_REQUIRING_DOCAI",
    "RECIPES_REQUIRING_JOBS",
    "RECIPES_REQUIRING_KNOWLEDGE",
    "RECIPES_REQUIRING_SAP",
    "SECTION_TO_CAPABILITY",
    "CapabilitySpec",
    "LeafTemplate",
]

LeafKind = Literal["aws", "external", "data", "human"]
LeafPhase = Literal["pre_generate", "pre_deploy"]
LeafOwner = Literal["customer", "1cloudhub"]


@dataclass(frozen=True)
class LeafTemplate:
    """Declarative specification for a dependency leaf."""

    id: str
    label: str
    kind: LeafKind
    phase: LeafPhase
    owner: LeafOwner
    role: str
    tags: tuple[str, ...]
    default_blocking: bool
    reason: str
    remediation: str


@dataclass(frozen=True)
class CapabilitySpec:
    """Declarative Phase 1 capability node and its required leaves."""

    id: str
    label: str
    aws_services: tuple[str, ...]
    optional_extra: str | None
    leaves: tuple[LeafTemplate, ...]


RECIPES_REQUIRING_DOCAI: frozenset[str] = frozenset({"doc-ai-erp", "kyc", "reconcile"})
RECIPES_REQUIRING_JOBS: frozenset[str] = frozenset({"doc-ai-erp", "kyc", "reconcile", "sap-agent"})
RECIPES_REQUIRING_SAP: frozenset[str] = frozenset({"sap-agent"})
RECIPES_REQUIRING_KNOWLEDGE: frozenset[str] = frozenset(
    {"website-chatbot", "rag-helpdesk", "data-chat"}
)

# Maps `onech.yaml` `aiapps.<section>` keys to their activating capability IDs.
SECTION_TO_CAPABILITY: dict[str, str] = {
    "db": "core.db",
    "auth": "core.auth",
    "storage": "core.storage",
    "llm": "core.llm",
    "docai": "core.docai",
    "hitl": "core.hitl",
    "jobs": "core.jobs",
    "sap": "core.sap",
    "evals": "core.evals",
    "network": "core.network",
}

CAPABILITY_CATALOG: dict[str, CapabilitySpec] = {
    "core.db": CapabilitySpec(
        id="core.db",
        label="PostgreSQL Database (RDS PG 18 / Aurora Serverless v2)",
        aws_services=("rds_pg_18",),
        optional_extra="db",
        leaves=(
            LeafTemplate(
                id="leaf.aws.db_subnet_group",
                label="Database Subnet Group & Parameter Group",
                kind="aws",
                phase="pre_deploy",
                owner="1cloudhub",
                role="cloud_engineer",
                tags=("db", "aws"),
                default_blocking=False,
                reason="RDS/Aurora subnet group will be provisioned during deploy.",
                remediation="Verify private subnets are supplied for DB placement.",
            ),
        ),
    ),
    "core.api": CapabilitySpec(
        id="core.api",
        label="Serverless API Runtime (ARM64 Lambda + API Gateway)",
        aws_services=("lambda",),
        optional_extra=None,
        leaves=(
            LeafTemplate(
                id="leaf.aws.lambda_execution",
                label="ARM64 Lambda Execution Role",
                kind="aws",
                phase="pre_deploy",
                owner="1cloudhub",
                role="cloud_engineer",
                tags=("api", "aws"),
                default_blocking=False,
                reason="Lambda execution role is synthesized by CDK.",
                remediation="Run CDK deploy in the target AWS account.",
            ),
        ),
    ),
    "core.auth": CapabilitySpec(
        id="core.auth",
        label="Authentication & RBAC (Cognito / OIDC / SAML)",
        aws_services=("cognito",),
        optional_extra=None,
        leaves=(
            LeafTemplate(
                id="leaf.auth.cognito_pool",
                label="Cognito User Pool & Role Mapping",
                kind="aws",
                phase="pre_deploy",
                owner="1cloudhub",
                role="security_engineer",
                tags=("auth", "security"),
                default_blocking=False,
                reason="Cognito User Pool is provisioned by CDK unless external IdP is required.",
                remediation="Confirm auth mode and role_map in onech.yaml.",
            ),
        ),
    ),
    "core.storage": CapabilitySpec(
        id="core.storage",
        label="Encrypted Object Storage (S3 + KMS)",
        aws_services=("s3", "kms"),
        optional_extra=None,
        leaves=(
            LeafTemplate(
                id="leaf.aws.kms_key",
                label="Customer-Managed KMS Key",
                kind="aws",
                phase="pre_deploy",
                owner="customer",
                role="security_admin",
                tags=("storage", "security"),
                default_blocking=False,
                reason="KMS key ARN for S3 encryption (or CDK-managed CMK).",
                remediation="Provide kms_keys in environment.yaml or allow CDK to create a CMK.",
            ),
        ),
    ),
    "core.llm": CapabilitySpec(
        id="core.llm",
        label="AWS Bedrock Model Runtime & Guardrails",
        aws_services=("bedrock",),
        optional_extra=None,
        leaves=(
            LeafTemplate(
                id="leaf.aws.bedrock_model_access",
                label="AWS Bedrock Model Access in Target Region",
                kind="aws",
                phase="pre_deploy",
                owner="customer",
                role="cloud_admin",
                tags=("llm", "residency"),
                default_blocking=False,
                reason="Target Bedrock models must be enabled in the customer AWS account.",
                remediation="Enable required Bedrock models in AWS Console for the target region.",
            ),
        ),
    ),
    "core.docai": CapabilitySpec(
        id="core.docai",
        label="Document AI Extraction (Textract / Vision LLM)",
        aws_services=("textract",),
        optional_extra="docai",
        leaves=(
            LeafTemplate(
                id="leaf.data.docai_samples",
                label="Representative Document Samples for Extraction",
                kind="data",
                phase="pre_deploy",
                owner="customer",
                role="business_analyst",
                tags=("docai", "data"),
                default_blocking=False,
                reason="Representative anonymized documents are needed for extraction calibration.",
                remediation="Upload anonymized sample documents to the evaluation dataset.",
            ),
        ),
    ),
    "core.hitl": CapabilitySpec(
        id="core.hitl",
        label="Human-in-the-Loop Review Queue",
        aws_services=(),
        optional_extra=None,
        leaves=(
            LeafTemplate(
                id="leaf.human.reviewers",
                label="Designated HITL Approver Group",
                kind="human",
                phase="pre_deploy",
                owner="customer",
                role="operations_lead",
                tags=("hitl", "governance"),
                default_blocking=False,
                reason="Proposer != approver review group must be assigned before production cutover.",
                remediation="Assign reviewer group members in Cognito/IdP.",
            ),
        ),
    ),
    "core.jobs": CapabilitySpec(
        id="core.jobs",
        label="Bounded Step Functions Workflows",
        aws_services=("stepfunctions",),
        optional_extra=None,
        leaves=(
            LeafTemplate(
                id="leaf.aws.stepfunctions_role",
                label="Step Functions Bounded Workflow Execution Role",
                kind="aws",
                phase="pre_deploy",
                owner="1cloudhub",
                role="cloud_engineer",
                tags=("jobs", "aws"),
                default_blocking=False,
                reason="Step Functions state machine and execution role are synthesized by CDK.",
                remediation="Run CDK synth and deploy.",
            ),
        ),
    ),
    "core.sap": CapabilitySpec(
        id="core.sap",
        label="SAP ERP Integration (OData / BTP Proxy / B1)",
        aws_services=("secretsmanager",),
        optional_extra="sap",
        leaves=(
            LeafTemplate(
                id="leaf.sap.endpoint_secret",
                label="SAP API Base URL & Credentials Secret",
                kind="external",
                phase="pre_deploy",
                owner="customer",
                role="sap_basis",
                tags=("sap", "security"),
                default_blocking=True,
                reason="SAP endpoint secret ARN/name is required before SAP integration deployment.",
                remediation="Store SAP credentials in AWS Secrets Manager and set integrations.sap.base_url_secret.",
            ),
            LeafTemplate(
                id="leaf.sap.connectivity",
                label="Network Reachability to SAP Endpoint",
                kind="external",
                phase="pre_deploy",
                owner="customer",
                role="network_admin",
                tags=("sap", "network"),
                default_blocking=False,
                reason="PrivateLink/VPN/BTP proxy reachability to SAP must be verified during preflight.",
                remediation="Confirm firewall/PrivateLink route from private subnets to SAP.",
            ),
        ),
    ),
    "core.evals": CapabilitySpec(
        id="core.evals",
        label="Offline & Production Evaluation Harness",
        aws_services=(),
        optional_extra=None,
        leaves=(
            LeafTemplate(
                id="leaf.data.golden_set",
                label="Golden Evaluation Dataset",
                kind="data",
                phase="pre_deploy",
                owner="customer",
                role="product_owner",
                tags=("evals", "data"),
                default_blocking=False,
                reason="Customer-validated golden set is required for release gate evaluations.",
                remediation="Provide golden evaluation cases under evals/golden/.",
            ),
        ),
    ),
    "core.repo": CapabilitySpec(
        id="core.repo",
        label="Customer Git Repository & CI Pipeline",
        aws_services=(),
        optional_extra=None,
        leaves=(
            LeafTemplate(
                id="leaf.repo.target",
                label="Private Target Git Repository",
                kind="external",
                phase="pre_generate",
                owner="customer",
                role="devops",
                tags=("repo",),
                default_blocking=True,
                reason="Target private Git repository is not configured in requirements.yaml.",
                remediation="Add a private repo: block (provider, url, owner, visibility: private, default_branch) to requirements.yaml.",
            ),
        ),
    ),
    "core.network": CapabilitySpec(
        id="core.network",
        label="Customer VPC, Private Subnets & Egress Control",
        aws_services=(),
        optional_extra=None,
        leaves=(
            LeafTemplate(
                id="leaf.network.vpc",
                label="Target AWS VPC ID",
                kind="aws",
                phase="pre_deploy",
                owner="customer",
                role="network_admin",
                tags=("network", "security"),
                default_blocking=True,
                reason="VPC ID was not discovered in environment.yaml (network facts are never defaulted).",
                remediation="Provide network.vpc_id via Stage 0 discovery or questionnaire.",
            ),
            LeafTemplate(
                id="leaf.network.subnets",
                label="Private Subnet IDs",
                kind="aws",
                phase="pre_deploy",
                owner="customer",
                role="network_admin",
                tags=("network", "security"),
                default_blocking=True,
                reason="Private subnet IDs were not discovered in environment.yaml.",
                remediation="Provide network.private_subnet_ids via Stage 0 discovery or questionnaire.",
            ),
            LeafTemplate(
                id="leaf.network.egress",
                label="Approved Outbound Egress Path",
                kind="aws",
                phase="pre_deploy",
                owner="customer",
                role="network_admin",
                tags=("network", "residency"),
                default_blocking=True,
                reason="Outbound egress mode (customer_inspection_vpc, network_firewall, or nat) was not discovered.",
                remediation="Provide network.egress via Stage 0 discovery or questionnaire.",
            ),
        ),
    ),
}
