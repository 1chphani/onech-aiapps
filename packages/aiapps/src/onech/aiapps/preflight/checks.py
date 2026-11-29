"""Stage 3 preflight checks (10 read-only checks) with injectable offline probes."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal, Protocol, cast, runtime_checkable

import yaml
from pydantic import ValidationError

from onech.aiapps.compose.pricing import MAX_SNAPSHOT_AGE_DAYS, PricingClient, resolve_pricing
from onech.aiapps.config.loader import deep_merge
from onech.aiapps.config.models import OnechConfig, PolicyConfig
from onech.aiapps.config.region import (
    RegionSnapshot,
    load_region_snapshot,
    validate_model_policy,
)
from onech.aiapps.errors import ConfigError, ExitCode, OnechError

__all__ = [
    "PREFLIGHT_SCHEMA",
    "CheckResult",
    "CheckStatus",
    "PreflightMode",
    "PreflightProbe",
    "PreflightReport",
    "StaticPreflightProbe",
    "run_preflight",
]

PREFLIGHT_SCHEMA = "onech.preflight/1"

CheckStatus = Literal["pass", "warn", "fail", "skip"]
PreflightMode = Literal["deploy", "strict"]


@dataclass(frozen=True)
class CheckResult:
    """Result of a single preflight check."""

    check_id: str
    name: str
    status: CheckStatus
    leaf_ids: tuple[str, ...]
    detail: str
    remediation: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "name": self.name,
            "status": self.status,
            "leaf_ids": list(self.leaf_ids),
            "detail": self.detail,
            "remediation": self.remediation,
        }


@dataclass(frozen=True)
class PreflightReport:
    """Deterministic `onech.preflight/1` report returned by `run_preflight`."""

    schema: str
    customer: str
    region: str
    mode: PreflightMode
    checks: tuple[CheckResult, ...]
    passed: bool
    exit_code: int
    content_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "customer": self.customer,
            "region": self.region,
            "mode": self.mode,
            "checks": [c.to_dict() for c in self.checks],
            "passed": self.passed,
            "exit_code": self.exit_code,
            "content_hash": self.content_hash,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, indent=2)


@runtime_checkable
class PreflightProbe(Protocol):
    """Injectable AWS and environment probe protocol for 100% offline-testable preflight."""

    def get_caller_identity(self) -> dict[str, Any]:
        """Return STS caller identity mapping containing at least `account_id`."""
        ...

    def list_accessible_bedrock_models(self, region: str) -> set[str]:
        """Return Bedrock model IDs accessible in the target AWS account and region."""
        ...

    def describe_kms_key(self, key_arn: str) -> dict[str, Any]:
        """Return KMS key status mapping (`exists: bool`, `enabled: bool`)."""
        ...

    def secret_exists(self, secret_id: str) -> bool:
        """Return True if the Secrets Manager secret exists (DescribeSecret only; never reads value)."""
        ...

    def check_service_quotas(
        self, region: str, services: tuple[str, ...]
    ) -> dict[str, dict[str, Any]]:
        """Return per-service quota status (`ok: bool`, optional `headroom_pct: float`, `detail: str`)."""
        ...

    def check_vpc_network(
        self, region: str, vpc_id: str, subnet_ids: tuple[str, ...]
    ) -> dict[str, Any]:
        """Verify existing VPC and private subnets (`ok: bool`, `detail: str`)."""
        ...

    def check_idp_issuer(self, issuer: str, idp_type: str) -> bool:
        """Verify OIDC discovery / JWKS or SAML metadata URL reachability."""
        ...

    def check_external_connector(self, name: str, target: str) -> bool:
        """Verify reachability of an activated external connector (e.g. SAP, Databricks)."""
        ...


@dataclass(frozen=True)
class StaticPreflightProbe:
    """In-memory deterministic `PreflightProbe` implementation for offline tests and dry runs."""

    caller_account_id: str = "123456789012"
    accessible_bedrock_models: frozenset[str] = frozenset(
        {
            "anthropic.claude-sonnet-5",
            "anthropic.claude-sonnet-5-5",
            "cohere.embed-multilingual-v3",
        }
    )
    kms_keys: dict[str, bool] | None = None
    existing_secrets: frozenset[str] = frozenset()
    service_quotas: dict[str, dict[str, Any]] | None = None
    vpc_ok: bool = True
    vpc_detail: str = "VPC and private subnets verified."
    reachable_idp_issuers: frozenset[str] = frozenset()
    reachable_connectors: frozenset[str] = frozenset()

    def get_caller_identity(self) -> dict[str, Any]:
        return {"account_id": self.caller_account_id}

    def list_accessible_bedrock_models(self, region: str) -> set[str]:
        _ = region
        return set(self.accessible_bedrock_models)

    def describe_kms_key(self, key_arn: str) -> dict[str, Any]:
        if self.kms_keys is None or key_arn not in self.kms_keys:
            return {"exists": False, "enabled": False}
        return {"exists": True, "enabled": bool(self.kms_keys[key_arn])}

    def secret_exists(self, secret_id: str) -> bool:
        return secret_id in self.existing_secrets

    def check_service_quotas(
        self, region: str, services: tuple[str, ...]
    ) -> dict[str, dict[str, Any]]:
        _ = region
        if self.service_quotas is not None:
            return dict(self.service_quotas)
        return {svc: {"ok": True, "headroom_pct": 80.0} for svc in services}

    def check_vpc_network(
        self, region: str, vpc_id: str, subnet_ids: tuple[str, ...]
    ) -> dict[str, Any]:
        _ = (region, vpc_id, subnet_ids)
        return {"ok": self.vpc_ok, "detail": self.vpc_detail}

    def check_idp_issuer(self, issuer: str, idp_type: str) -> bool:
        _ = idp_type
        return issuer in self.reachable_idp_issuers

    def check_external_connector(self, name: str, target: str) -> bool:
        return name in self.reachable_connectors or target in self.reachable_connectors


def _canonical_hash(payload: dict[str, Any]) -> str:
    canonical = {k: v for k, v in payload.items() if k != "content_hash"}
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def _load_onech_config_lenient(
    config: OnechConfig | str | Path,
    *,
    env: str | None = None,
) -> OnechConfig:
    """Parse `onech.yaml` into `OnechConfig` without failing early on region/model policy."""
    if isinstance(config, OnechConfig):
        return config
    cfg_path = Path(config)
    if not cfg_path.is_file():
        raise OnechError(
            f"Configuration file not found: {cfg_path}",
            code="ONECH_CONFIG_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation="Pass an existing onech.yaml path.",
        )
    try:
        parsed: Any = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(
            f"Malformed YAML in {cfg_path}: {exc}",
            code="ONECH_YAML_PARSE_ERROR",
            remediation="Fix YAML syntax errors in onech.yaml.",
        ) from exc
    if not isinstance(parsed, dict):
        raise ConfigError(f"Expected top-level YAML mapping in {cfg_path}.")

    data = dict(cast(dict[str, Any], parsed))
    data.pop("_provenance", None)
    if env is not None:
        aiapps_raw = data.get("aiapps")
        if not isinstance(aiapps_raw, dict):
            raise ConfigError("Missing 'aiapps' section in onech.yaml.")
        aiapps_map = cast(dict[str, Any], aiapps_raw)
        envs_raw = aiapps_map.get("environments")
        if not isinstance(envs_raw, dict) or env not in envs_raw:
            raise ConfigError(
                f"Environment overlay {env!r} not found in aiapps.environments.",
                code="ONECH_ENV_NOT_FOUND",
            )
        overlay = cast(dict[str, Any], envs_raw)[env]
        if not isinstance(overlay, dict):
            raise ConfigError(f"Environment overlay environments.{env} must be a mapping.")
        data["aiapps"] = deep_merge(aiapps_map, cast(dict[str, Any], overlay))

    try:
        return OnechConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(
            f"onech.yaml validation failed: {exc.error_count()} error(s) — {exc.errors()[0]['msg']}",
            code="ONECH_CONFIG_INVALID",
            remediation="Fix invalid fields in onech.yaml.",
        ) from exc


def _load_environment_dict(
    environment: dict[str, Any] | str | Path | None,
) -> dict[str, Any]:
    if environment is None:
        return {}
    if isinstance(environment, dict):
        return environment
    env_path = Path(environment)
    if not env_path.is_file():
        raise OnechError(
            f"Environment file not found: {env_path}",
            code="ONECH_ENVIRONMENT_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation="Pass an existing environment.yaml path or omit it for greenfield accounts.",
        )
    try:
        parsed: Any = yaml.safe_load(env_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(
            f"Malformed YAML in {env_path}: {exc}",
            code="ONECH_ENVIRONMENT_PARSE_ERROR",
        ) from exc
    if parsed is None:
        return {}
    if not isinstance(parsed, dict):
        raise ConfigError(f"Expected YAML mapping in {env_path}.")
    return cast(dict[str, Any], parsed)


def _check_sts_account(cfg: OnechConfig, probe: PreflightProbe) -> CheckResult:
    try:
        identity = probe.get_caller_identity()
        caller_account = str(identity.get("account_id", "")).strip()
    except Exception as exc:
        return CheckResult(
            check_id="preflight.sts_account",
            name="STS Caller Account",
            status="fail",
            leaf_ids=(),
            detail=f"STS GetCallerIdentity failed: {exc}",
            remediation="Assume the target customer deploy role with valid AWS credentials.",
        )

    expected = cfg.account_id
    if expected is None:
        return CheckResult(
            check_id="preflight.sts_account",
            name="STS Caller Account",
            status="warn",
            leaf_ids=(),
            detail=f"Caller account is {caller_account}, but onech.yaml#account_id is not set.",
            remediation="Set top-level account_id in onech.yaml to lock target AWS account verification.",
        )

    if caller_account != expected:
        return CheckResult(
            check_id="preflight.sts_account",
            name="STS Caller Account",
            status="fail",
            leaf_ids=(),
            detail=f"STS caller account {caller_account!r} does not match onech.yaml#account_id {expected!r}.",
            remediation=f"Switch AWS credentials to account {expected} before running synth or deploy.",
        )

    return CheckResult(
        check_id="preflight.sts_account",
        name="STS Caller Account",
        status="pass",
        leaf_ids=(),
        detail=f"STS caller account {caller_account} matches onech.yaml#account_id.",
        remediation="",
    )


def _check_region_snapshot(
    cfg: OnechConfig,
    *,
    region_dir: Path | None,
) -> tuple[CheckResult, RegionSnapshot | None]:
    region = cfg.aiapps.region
    try:
        snapshot = load_region_snapshot(region, region_dir=region_dir)
    except OnechError as exc:
        return (
            CheckResult(
                check_id="preflight.region_snapshot",
                name="Region Snapshot",
                status="fail",
                leaf_ids=(),
                detail=exc.cause,
                remediation=exc.remediation,
            ),
            None,
        )

    if snapshot.region != region:
        return (
            CheckResult(
                check_id="preflight.region_snapshot",
                name="Region Snapshot",
                status="fail",
                leaf_ids=(),
                detail=f"Snapshot region {snapshot.region!r} does not match configured region {region!r}.",
                remediation=f"Ensure regions/{region}.json declares region={region!r}.",
            ),
            None,
        )

    return (
        CheckResult(
            check_id="preflight.region_snapshot",
            name="Region Snapshot",
            status="pass",
            leaf_ids=(),
            detail=f"Verified regions/{region}.json (verified_at={snapshot.verified_at}).",
            remediation="",
        ),
        snapshot,
    )


def _check_bedrock_models(
    cfg: OnechConfig,
    probe: PreflightProbe,
    *,
    snapshot: RegionSnapshot | None,
    policy: PolicyConfig,
    today: date | None,
) -> CheckResult:
    leaf_ids = ("leaf.aws.bedrock_model_access",)
    if snapshot is None:
        return CheckResult(
            check_id="preflight.bedrock_models",
            name="Bedrock Models & Residency",
            status="fail",
            leaf_ids=leaf_ids,
            detail="Cannot validate Bedrock models because region snapshot failed to load.",
            remediation="Resolve preflight.region_snapshot first.",
        )

    configured: list[tuple[str, str]] = [
        (task, spec.id) for task, spec in sorted(cfg.aiapps.llm.models.items())
    ]
    if cfg.aiapps.knowledge is not None:
        configured.append(("embed", cfg.aiapps.knowledge.embed))

    policy_failures: list[str] = []
    for task, model_id in configured:
        try:
            validate_model_policy(
                task,
                model_id,
                region=cfg.aiapps.region,
                data_residency=policy.data_residency,
                sector=policy.sector,
                geo_allowed=policy.geo_allowed,
                judge_models_allowed=policy.judge_models_allowed,
                models_signed_opt_in=policy.models_signed_opt_in,
                models_with_transfer_assessment=policy.models_with_transfer_assessment,
                snapshot=snapshot,
                today=today,
            )
        except OnechError as exc:
            policy_failures.append(f"{task}={model_id}: {exc.cause}")

    if policy_failures:
        return CheckResult(
            check_id="preflight.bedrock_models",
            name="Bedrock Models & Residency",
            status="fail",
            leaf_ids=leaf_ids,
            detail="; ".join(policy_failures),
            remediation="Replace blocked/EOL models with verified Bedrock models allowed by policy.yaml.",
        )

    try:
        accessible = probe.list_accessible_bedrock_models(cfg.aiapps.region)
    except Exception as exc:
        return CheckResult(
            check_id="preflight.bedrock_models",
            name="Bedrock Models & Residency",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"Failed to query Bedrock model access in {cfg.aiapps.region}: {exc}",
            remediation="Verify bedrock:ListFoundationModels permission and model access in AWS Console.",
        )

    missing = sorted({mid for _, mid in configured if mid not in accessible})
    if missing:
        return CheckResult(
            check_id="preflight.bedrock_models",
            name="Bedrock Models & Residency",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"Configured Bedrock model(s) not accessible in account: {', '.join(missing)}.",
            remediation=f"Enable Bedrock model access in {cfg.aiapps.region} for: {', '.join(missing)}.",
        )

    checked_ids = sorted({mid for _, mid in configured})
    return CheckResult(
        check_id="preflight.bedrock_models",
        name="Bedrock Models & Residency",
        status="pass",
        leaf_ids=leaf_ids,
        detail=f"All {len(checked_ids)} configured Bedrock model(s) pass residency/EOL and are accessible.",
        remediation="",
    )


def _check_kms_key(cfg: OnechConfig, probe: PreflightProbe) -> CheckResult:
    leaf_ids = ("leaf.aws.kms_key",)
    kms_arn = cfg.aiapps.storage.kms_key_arn if cfg.aiapps.storage is not None else None
    if not kms_arn:
        return CheckResult(
            check_id="preflight.kms_key",
            name="KMS Encryption Key",
            status="skip",
            leaf_ids=leaf_ids,
            detail="No custom KMS key ARN configured in aiapps.storage.kms_key_arn.",
            remediation="",
        )

    try:
        info = probe.describe_kms_key(kms_arn)
    except Exception as exc:
        return CheckResult(
            check_id="preflight.kms_key",
            name="KMS Encryption Key",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"DescribeKey failed for {kms_arn}: {exc}",
            remediation="Grant kms:DescribeKey to the deploy role and verify the KMS key ARN.",
        )

    if not info.get("exists", False):
        return CheckResult(
            check_id="preflight.kms_key",
            name="KMS Encryption Key",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"KMS key not found: {kms_arn}.",
            remediation="Create the KMS key or update aiapps.storage.kms_key_arn in onech.yaml.",
        )
    if not info.get("enabled", False):
        return CheckResult(
            check_id="preflight.kms_key",
            name="KMS Encryption Key",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"KMS key is disabled: {kms_arn}.",
            remediation="Enable the KMS key in AWS KMS before deployment.",
        )

    return CheckResult(
        check_id="preflight.kms_key",
        name="KMS Encryption Key",
        status="pass",
        leaf_ids=leaf_ids,
        detail=f"KMS key {kms_arn} exists and is enabled.",
        remediation="",
    )


def _check_secrets(cfg: OnechConfig, probe: PreflightProbe) -> CheckResult:
    secrets: list[tuple[str, str]] = []
    leaf_ids: list[str] = []
    if cfg.aiapps.sap is not None and cfg.aiapps.sap.base_url_secret:
        secrets.append(("sap.base_url_secret", cfg.aiapps.sap.base_url_secret))
        leaf_ids.append("leaf.sap.endpoint_secret")

    if not secrets:
        return CheckResult(
            check_id="preflight.secrets",
            name="Secrets Manager References",
            status="skip",
            leaf_ids=(),
            detail="No Secrets Manager references activated in onech.yaml.",
            remediation="",
        )

    missing: list[str] = []
    for label, secret_id in secrets:
        try:
            exists = probe.secret_exists(secret_id)
        except Exception as exc:
            return CheckResult(
                check_id="preflight.secrets",
                name="Secrets Manager References",
                status="fail",
                leaf_ids=tuple(leaf_ids),
                detail=f"DescribeSecret failed for {label} ({secret_id}): {exc}",
                remediation="Grant secretsmanager:DescribeSecret to the deploy role.",
            )
        if not exists:
            missing.append(f"{label}={secret_id}")

    if missing:
        return CheckResult(
            check_id="preflight.secrets",
            name="Secrets Manager References",
            status="fail",
            leaf_ids=tuple(leaf_ids),
            detail=f"Missing Secrets Manager secret(s): {', '.join(missing)}.",
            remediation="Create the referenced secret(s) in AWS Secrets Manager without committing secret values to Git.",
        )

    return CheckResult(
        check_id="preflight.secrets",
        name="Secrets Manager References",
        status="pass",
        leaf_ids=tuple(leaf_ids),
        detail=f"Verified {len(secrets)} Secrets Manager reference(s) exist (metadata only).",
        remediation="",
    )


def _check_service_quotas(cfg: OnechConfig, probe: PreflightProbe) -> CheckResult:
    leaf_ids = ("leaf.aws.lambda_execution", "leaf.aws.db_subnet_group")
    services: list[str] = ["lambda", cfg.aiapps.db.engine, "bedrock"]
    if cfg.aiapps.docai is not None and cfg.aiapps.docai.engine == "textract":
        services.append("textract")
    service_tuple = tuple(sorted(set(services)))

    try:
        quotas = probe.check_service_quotas(cfg.aiapps.region, service_tuple)
    except Exception as exc:
        return CheckResult(
            check_id="preflight.service_quotas",
            name="AWS Service Quotas",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"Service quota probe failed: {exc}",
            remediation="Verify servicequotas:GetServiceQuota permissions for the deploy role.",
        )

    failed: list[str] = []
    warned: list[str] = []
    for svc in service_tuple:
        q = quotas.get(svc)
        if q is None:
            failed.append(f"{svc}: quota unavailable")
            continue
        if not q.get("ok", False):
            failed.append(f"{svc}: {q.get('detail', 'quota exceeded or insufficient')}")
        else:
            headroom = q.get("headroom_pct")
            if isinstance(headroom, (int, float)) and headroom < 30.0:
                warned.append(f"{svc} ({headroom:.0f}% headroom)")

    if failed:
        return CheckResult(
            check_id="preflight.service_quotas",
            name="AWS Service Quotas",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"Insufficient service quota(s): {'; '.join(failed)}.",
            remediation="Request a quota increase in AWS Service Quotas before deployment.",
        )

    if warned:
        return CheckResult(
            check_id="preflight.service_quotas",
            name="AWS Service Quotas",
            status="warn",
            leaf_ids=leaf_ids,
            detail=f"Low quota headroom (< 30%): {', '.join(warned)}.",
            remediation="Consider requesting a proactive AWS Service Quota increase.",
        )

    return CheckResult(
        check_id="preflight.service_quotas",
        name="AWS Service Quotas",
        status="pass",
        leaf_ids=leaf_ids,
        detail=f"Sufficient quota headroom across {', '.join(service_tuple)}.",
        remediation="",
    )


def _check_vpc_network(
    cfg: OnechConfig,
    environment: dict[str, Any],
    probe: PreflightProbe,
) -> CheckResult:
    """Greenfield-safe invariant: run ONLY when environment.yaml supplies an existing vpc_id."""
    leaf_ids = ("leaf.network.vpc", "leaf.network.subnets", "leaf.network.egress")
    net_raw = environment.get("network")
    net_map = cast(dict[str, Any], net_raw) if isinstance(net_raw, dict) else {}
    vpc_id_raw = net_map.get("vpc_id")
    vpc_id = str(vpc_id_raw).strip() if isinstance(vpc_id_raw, str) and vpc_id_raw.strip() else None

    if vpc_id is None:
        return CheckResult(
            check_id="preflight.vpc_network",
            name="VPC & Private Subnets",
            status="skip",
            leaf_ids=leaf_ids,
            detail="Greenfield account (no existing vpc_id in environment.yaml); VPC check deferred to post-deploy doctor.",
            remediation="Run `onech aiapps doctor` after initial VPC deployment.",
        )

    raw_subnets = net_map.get("private_subnet_ids")
    subnets: tuple[str, ...] = (
        tuple(sorted(str(s) for s in cast(list[Any], raw_subnets)))
        if isinstance(raw_subnets, list)
        else ()
    )

    try:
        res = probe.check_vpc_network(cfg.aiapps.region, vpc_id, subnets)
    except Exception as exc:
        return CheckResult(
            check_id="preflight.vpc_network",
            name="VPC & Private Subnets",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"VPC probe failed for {vpc_id}: {exc}",
            remediation="Verify ec2:DescribeVpcs / ec2:DescribeSubnets permissions and VPC ID.",
        )

    if not res.get("ok", False):
        return CheckResult(
            check_id="preflight.vpc_network",
            name="VPC & Private Subnets",
            status="fail",
            leaf_ids=leaf_ids,
            detail=str(res.get("detail") or f"VPC {vpc_id} verification failed."),
            remediation="Confirm VPC ID, private subnet IDs, and egress routing in environment.yaml.",
        )

    return CheckResult(
        check_id="preflight.vpc_network",
        name="VPC & Private Subnets",
        status="pass",
        leaf_ids=leaf_ids,
        detail=str(res.get("detail") or f"Verified existing VPC {vpc_id}."),
        remediation="",
    )


def _check_auth_idp(cfg: OnechConfig, probe: PreflightProbe) -> CheckResult:
    leaf_ids = ("leaf.auth.cognito_pool",)
    if cfg.aiapps.auth.mode == "cognito_native":
        return CheckResult(
            check_id="preflight.auth_idp",
            name="Identity Provider (OIDC/SAML)",
            status="skip",
            leaf_ids=leaf_ids,
            detail="Auth mode is cognito_native; external IdP issuer check skipped.",
            remediation="",
        )

    idp = cfg.aiapps.auth.idp
    if idp is None:
        return CheckResult(
            check_id="preflight.auth_idp",
            name="Identity Provider (OIDC/SAML)",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"Auth mode {cfg.aiapps.auth.mode!r} requires aiapps.auth.idp configuration.",
            remediation="Configure aiapps.auth.idp (type and issuer) in onech.yaml.",
        )

    try:
        reachable = probe.check_idp_issuer(idp.issuer, idp.type)
    except Exception as exc:
        return CheckResult(
            check_id="preflight.auth_idp",
            name="Identity Provider (OIDC/SAML)",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"IdP issuer probe failed for {idp.issuer}: {exc}",
            remediation="Ensure OIDC discovery / JWKS or SAML metadata URL is reachable.",
        )

    if not reachable:
        return CheckResult(
            check_id="preflight.auth_idp",
            name="Identity Provider (OIDC/SAML)",
            status="fail",
            leaf_ids=leaf_ids,
            detail=f"IdP {idp.type} issuer {idp.issuer!r} is unreachable.",
            remediation="Verify issuer URL and network egress rules for the IdP endpoint.",
        )

    return CheckResult(
        check_id="preflight.auth_idp",
        name="Identity Provider (OIDC/SAML)",
        status="pass",
        leaf_ids=leaf_ids,
        detail=f"IdP {idp.type} issuer {idp.issuer} is reachable.",
        remediation="",
    )


def _check_external_connectors(
    cfg: OnechConfig,
    probe: PreflightProbe,
    *,
    extra_connectors: dict[str, str] | None = None,
) -> CheckResult:
    connectors: list[tuple[str, str]] = []
    leaf_ids: list[str] = []

    if cfg.aiapps.sap is not None:
        target = cfg.aiapps.sap.base_url_secret or cfg.aiapps.sap.kind
        connectors.append(("sap", target))
        leaf_ids.append("leaf.sap.connectivity")

    if extra_connectors:
        for name, target in sorted(extra_connectors.items()):
            connectors.append((name, target))

    if not connectors:
        return CheckResult(
            check_id="preflight.external_connectors",
            name="External Connectors",
            status="skip",
            leaf_ids=(),
            detail="No external connectors (SAP/Databricks) activated in onech.yaml.",
            remediation="",
        )

    unreachable: list[str] = []
    for name, target in connectors:
        try:
            ok = probe.check_external_connector(name, target)
        except Exception as exc:
            unreachable.append(f"{name} ({exc})")
            continue
        if not ok:
            unreachable.append(f"{name} ({target})")

    if unreachable:
        return CheckResult(
            check_id="preflight.external_connectors",
            name="External Connectors",
            status="fail",
            leaf_ids=tuple(leaf_ids),
            detail=f"Unreachable external connector(s): {', '.join(unreachable)}.",
            remediation="Verify PrivateLink, VPN, or firewall egress rules to the activated connector(s).",
        )

    names = ", ".join(name for name, _ in connectors)
    return CheckResult(
        check_id="preflight.external_connectors",
        name="External Connectors",
        status="pass",
        leaf_ids=tuple(leaf_ids),
        detail=f"All activated external connector(s) reachable: {names}.",
        remediation="",
    )


def _check_pricing_freshness(
    cfg: OnechConfig,
    *,
    mode: PreflightMode,
    allow_stale_pricing: bool,
    live_pricing_client: PricingClient | None,
    pricing_dir: Path | None,
    today: date | None,
) -> CheckResult:
    """Non-deadlocking deploy invariant: stale (>30d) fails in strict mode, warns in deploy or allow_stale_pricing."""
    region = cfg.aiapps.region
    try:
        pricing = resolve_pricing(
            region,
            live_client=live_pricing_client,
            pricing_dir=pricing_dir,
            today=today,
            strict=False,
            allow_stale_pricing=True,
        )
    except OnechError as exc:
        return CheckResult(
            check_id="preflight.pricing_freshness",
            name="Pricing Snapshot Freshness",
            status="fail",
            leaf_ids=(),
            detail=exc.cause,
            remediation=exc.remediation,
        )

    if pricing.age_days > MAX_SNAPSHOT_AGE_DAYS:
        msg = (
            f"Pricing snapshot for {region} is {pricing.age_days} days old "
            f"(> {MAX_SNAPSHOT_AGE_DAYS}-day limit; captured_at={pricing.captured_at})."
        )
        if mode == "strict" and not allow_stale_pricing:
            return CheckResult(
                check_id="preflight.pricing_freshness",
                name="Pricing Snapshot Freshness",
                status="fail",
                leaf_ids=(),
                detail=msg,
                remediation=f"Run `onech aiapps pricing sync --region {region}` or pass --allow-stale-pricing for emergency deploy.",
            )
        return CheckResult(
            check_id="preflight.pricing_freshness",
            name="Pricing Snapshot Freshness",
            status="warn",
            leaf_ids=(),
            detail=f"{msg} Proceeding under non-deadlocking mode (mode={mode}, allow_stale_pricing={allow_stale_pricing}).",
            remediation=f"Refresh pricing/{region}.json via `onech aiapps pricing sync --region {region}` when Price List API is reachable.",
        )

    return CheckResult(
        check_id="preflight.pricing_freshness",
        name="Pricing Snapshot Freshness",
        status="pass",
        leaf_ids=(),
        detail=f"Pricing snapshot for {region} is fresh ({pricing.age_days}d <= {MAX_SNAPSHOT_AGE_DAYS}d; source={pricing.pricing_source}).",
        remediation="",
    )


def run_preflight(
    config: OnechConfig | str | Path,
    probe: PreflightProbe,
    *,
    environment: dict[str, Any] | str | Path | None = None,
    policy: PolicyConfig | None = None,
    mode: PreflightMode = "deploy",
    allow_stale_pricing: bool = False,
    region_dir: Path | None = None,
    pricing_dir: Path | None = None,
    live_pricing_client: PricingClient | None = None,
    today: date | None = None,
    env: str | None = None,
    extra_connectors: dict[str, str] | None = None,
) -> PreflightReport:
    """Run all 10 numbered read-only preflight checks and return a deterministic `PreflightReport`."""
    cfg = _load_onech_config_lenient(config, env=env)
    env_map = _load_environment_dict(environment)
    pol = policy if policy is not None else PolicyConfig()

    c1 = _check_sts_account(cfg, probe)
    c2, snapshot = _check_region_snapshot(cfg, region_dir=region_dir)
    c3 = _check_bedrock_models(cfg, probe, snapshot=snapshot, policy=pol, today=today)
    c4 = _check_kms_key(cfg, probe)
    c5 = _check_secrets(cfg, probe)
    c6 = _check_service_quotas(cfg, probe)
    c7 = _check_vpc_network(cfg, env_map, probe)
    c8 = _check_auth_idp(cfg, probe)
    c9 = _check_external_connectors(cfg, probe, extra_connectors=extra_connectors)
    c10 = _check_pricing_freshness(
        cfg,
        mode=mode,
        allow_stale_pricing=allow_stale_pricing,
        live_pricing_client=live_pricing_client,
        pricing_dir=pricing_dir,
        today=today,
    )

    checks = (c1, c2, c3, c4, c5, c6, c7, c8, c9, c10)
    passed = all(c.status != "fail" for c in checks)
    exit_code = int(ExitCode.OK if passed else ExitCode.UNHEALTHY)

    payload: dict[str, Any] = {
        "schema": PREFLIGHT_SCHEMA,
        "customer": cfg.customer,
        "region": cfg.aiapps.region,
        "mode": mode,
        "checks": [c.to_dict() for c in checks],
        "passed": passed,
        "exit_code": exit_code,
    }
    content_hash = _canonical_hash(payload)

    return PreflightReport(
        schema=PREFLIGHT_SCHEMA,
        customer=cfg.customer,
        region=cfg.aiapps.region,
        mode=mode,
        checks=checks,
        passed=passed,
        exit_code=exit_code,
        content_hash=content_hash,
    )
