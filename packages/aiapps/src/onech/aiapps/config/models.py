"""Strict frozen Pydantic v2 models (`extra="forbid"`) mirroring `contracts/v1/`."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

__all__ = [
    "ZERO_DECIMAL_CURRENCIES",
    "AiAppsConfig",
    "AppEntry",
    "AuthConfig",
    "CustomerConfig",
    "DbConfig",
    "DocAiConfig",
    "EscapeHatch",
    "EvalsConfig",
    "GuardrailsConfig",
    "HitlConfig",
    "IdpConfig",
    "JobsConfig",
    "KnowledgeConfig",
    "LlmBudgets",
    "LlmConfig",
    "LlmModelSpec",
    "LlmQuota",
    "Money",
    "NetworkConfig",
    "ObservabilityConfig",
    "OnechConfig",
    "PolicyConfig",
    "SapConfig",
    "StorageConfig",
    "TenancyConfig",
]

ZERO_DECIMAL_CURRENCIES: frozenset[str] = frozenset({"IDR", "VND", "JPY", "KRW"})


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Money(_StrictModel):
    """Integer minor-unit money representation with ISO-4217 currency code."""

    minor: int
    currency: str = Field(pattern=r"^[A-Z]{3}$")

    @property
    def decimals(self) -> int:
        return 0 if self.currency in ZERO_DECIMAL_CURRENCIES else 2

    def to_major(self) -> Decimal:
        scale = Decimal(10) ** self.decimals
        return Decimal(self.minor) / scale

    @classmethod
    def from_major(cls, amount: Decimal | str | int, currency: str) -> Money:
        code = currency.upper()
        decimals = 0 if code in ZERO_DECIMAL_CURRENCIES else 2
        scale = Decimal(10) ** decimals
        minor = int((Decimal(str(amount)) * scale).to_integral_exact())
        return cls(minor=minor, currency=code)


class TenancyConfig(_StrictModel):
    """Pooled ControlPlane is the default tenancy mode (ADR 0001)."""

    mode: Literal["pooled", "multi_company", "single"] = "pooled"
    tenants: Literal["registry", "static"] | None = None
    group_map: Literal["entra", "cognito", "none"] | None = None
    roles: tuple[str, ...] = ()
    byoa: bool = False


class LlmModelSpec(_StrictModel):
    id: str = Field(min_length=1)
    budget_usd_per_unit: float | None = Field(default=None, ge=0)


class LlmBudgets(_StrictModel):
    per_tenant_usd_month: float | None = Field(default=None, ge=0)
    max_usd_per_run: float | None = Field(default=None, ge=0)
    max_usd_per_session: float | None = Field(default=None, ge=0)


class LlmQuota(_StrictModel):
    enforce: Literal["server", "none"] = "server"
    tag: str = "tenant_id"


class LlmConfig(_StrictModel):
    inference: Literal["global", "geo", "in_region"] = "in_region"
    sensitive: Literal["in_region", "geo", "global"] = "in_region"
    models: dict[str, LlmModelSpec] = Field(min_length=1)
    budgets: LlmBudgets | None = None
    quota: LlmQuota | None = None


class IdpConfig(_StrictModel):
    type: Literal["oidc", "saml"]
    issuer: str = Field(min_length=1)


class AuthConfig(_StrictModel):
    mode: Literal["cognito_native", "cognito_federated", "oidc_direct_api", "m2m"] = (
        "cognito_native"
    )
    idp: IdpConfig | None = None
    role_claim: str = "roles"
    group_claim: str = "groups"
    role_map: dict[str, str] = Field(default_factory=dict)
    mfa: Literal["optional", "required"] = "optional"


class DbConfig(_StrictModel):
    engine: Literal["rds_pg_18", "aurora_pg_serverless_v2"] = "rds_pg_18"
    instance_class: str | None = None
    min_acu: float | None = Field(default=None, ge=0)
    max_acu: float | None = Field(default=None, ge=0.5)
    proxy: bool = False
    multi_az: bool = False


class StorageConfig(_StrictModel):
    kms_key_arn: str | None = Field(default=None, pattern=r"^arn:aws:kms:")
    bucket_prefix: str | None = None


class KnowledgeConfig(_StrictModel):
    vectors: Literal["pgvector", "s3_vectors"] = "pgvector"
    embed: str = "cohere.embed-multilingual-v3"
    sources: tuple[Literal["s3", "web_crawler"], ...] = ()


class GuardrailsConfig(_StrictModel):
    tier: Literal["classic", "standard"] = "classic"
    profile_id: str | None = None


class DocAiConfig(_StrictModel):
    engine: Literal["textract", "vision_llm"] = "textract"
    preprocess: tuple[Literal["rotate", "tiff", "zip"], ...] = ()
    field_threshold: float = Field(default=0.9, ge=0.0, le=1.0)


class HitlConfig(_StrictModel):
    review: Literal["required", "exceptions_only", "none"] = "required"
    quorum: int = Field(default=1, ge=1)


class JobsConfig(_StrictModel):
    timeout_minutes: int = Field(default=60, ge=1, le=1440)
    max_steps: int = Field(default=10, ge=1, le=20)
    max_hops: int = Field(default=10, ge=1, le=20)
    max_retries: int = Field(default=2, ge=0, le=5)


class SapConfig(_StrictModel):
    kind: Literal["ecc_btp_proxy", "s4_odata", "b1"]
    write_mode: Literal["prefill", "post"]
    base_url_secret: str | None = None
    idempotency: Literal["document_id", "set_id", "run_id"] = "document_id"


class EvalsConfig(_StrictModel):
    golden: str | None = None
    tier: Literal["poc", "production"] = "production"
    owner: str | None = None
    cadence: Literal["weekly", "monthly"] | None = None
    chat_items_per_language: int | None = Field(default=None, ge=1)
    docai_documents: int | None = Field(default=None, ge=1)
    gates: dict[str, Any] | None = None


class NetworkConfig(_StrictModel):
    egress: Literal["customer_inspection_vpc", "network_firewall", "nat"] | None = None
    vpc_id: str | None = Field(default=None, pattern=r"^vpc-[0-9a-f]+$")
    subnet_ids: tuple[str, ...] = ()

    @field_validator("subnet_ids")
    @classmethod
    def _validate_subnet_ids(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        import re

        for sid in v:
            if not re.match(r"^subnet-[0-9a-f]+$", sid):
                raise ValueError(f"Invalid subnet ID {sid!r}; expected '^subnet-[0-9a-f]+$'")
        return v


class ObservabilityConfig(_StrictModel):
    log_retention_days: int = Field(default=90, ge=1)
    pii: Literal["redact", "none"] = "redact"


class EscapeHatch(_StrictModel):
    id: str = Field(min_length=1)
    requirement_id: str = Field(min_length=1)
    resource_type: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class AppEntry(_StrictModel):
    recipe: str = Field(min_length=1)
    target: str | None = None
    review: Literal["required", "exceptions_only", "none"] | None = None


class AiAppsConfig(_StrictModel):
    profile: Literal["standard", "budget", "strict"] = "standard"
    hardened: bool = False
    region: str = Field(default="ap-southeast-1", pattern=r"^[a-z]{2}-[a-z]+-[0-9]+$")
    tenancy: TenancyConfig = Field(default_factory=TenancyConfig)
    llm: LlmConfig
    auth: AuthConfig = Field(default_factory=AuthConfig)
    db: DbConfig = Field(default_factory=DbConfig)
    storage: StorageConfig | None = None
    knowledge: KnowledgeConfig | None = None
    guardrails: GuardrailsConfig | None = None
    docai: DocAiConfig | None = None
    hitl: HitlConfig | None = None
    jobs: JobsConfig | None = None
    sap: SapConfig | None = None
    evals: EvalsConfig | None = None
    network: NetworkConfig | None = None
    observability: ObservabilityConfig | None = None
    escape_hatches: tuple[EscapeHatch, ...] = ()
    apps: tuple[AppEntry, ...] = Field(min_length=1)
    environments: dict[str, dict[str, Any]] = Field(default_factory=dict)


class OnechConfig(_StrictModel):
    version: Literal[1] = 1
    sdk_version: str | None = None
    customer: str = Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")
    account_id: str | None = Field(default=None, pattern=r"^[0-9]{12}$")
    aiapps: AiAppsConfig

    @classmethod
    def export_json_schema(cls) -> dict[str, Any]:
        """Export Pydantic JSON Schema for contract verification."""
        return cls.model_json_schema()


class PolicyConfig(_StrictModel):
    data_residency: Literal["region_only", "sg_only", "apac", "global"] = "region_only"
    sector: Literal["general", "bfsi", "public_sector"] = "general"
    geo_allowed: tuple[Literal["judge", "guardrails"], ...] = ()
    judge_models_allowed: tuple[str, ...] = ()
    models_signed_opt_in: tuple[str, ...] = ()
    models_with_transfer_assessment: tuple[str, ...] = ()


class CustomerConfig(_StrictModel):
    customer_id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")
    name: str = Field(min_length=1)
    aws_account_id: str = Field(pattern=r"^[0-9]{12}$")
    region: str = Field(pattern=r"^[a-z]{2}-[a-z]+-[0-9]+$")
    sector: Literal["general", "bfsi", "public_sector"] | None = None

    @field_validator("region")
    @classmethod
    def _non_empty_region(cls, v: str) -> str:
        return v.strip()
