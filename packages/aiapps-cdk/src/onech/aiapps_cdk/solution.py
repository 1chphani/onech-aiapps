"""Top-level `Solution` CDK construct for `onech-aiapps-cdk`."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_kms as kms
from constructs import Construct
from onech.aiapps_cdk.constructs import (
    RESTRICTED_RESIDENCY_MODES,
    Api,
    Auth,
    ControlPlane,
    Database,
    ErpConnector,
    IngestBucket,
    Workflow,
)

from onech.aiapps import __version__ as SDK_VERSION
from onech.aiapps.config.loader import load as load_onech_config
from onech.aiapps.config.models import OnechConfig, PolicyConfig
from onech.aiapps.errors import ConfigError, ExitCode, OnechError, ResidencyError

__all__ = [
    "DEFAULT_PHASE1_CAPABILITIES",
    "Solution",
]

DEFAULT_PHASE1_CAPABILITIES: tuple[str, ...] = (
    "core.storage",
    "core.db",
    "core.auth",
    "core.api",
    "core.jobs",
)

_VALID_PROFILES: frozenset[str] = frozenset({"standard", "budget", "strict"})
_VALID_TENANCY_MODES: frozenset[str] = frozenset({"pooled", "multi_company", "single"})


def _capabilities_from_deps_file(deps_path: str | Path) -> tuple[str, ...]:
    """Read activated capability IDs from a `onech.deps/1` JSON file."""
    path = Path(deps_path)
    if not path.is_file():
        raise OnechError(
            f"Dependency graph file not found: {path}",
            code="ONECH_DEPS_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation="Run `onech aiapps compose` to generate deps.json or pass a valid deps_path.",
        )
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"Malformed JSON in {path}: {exc}",
            code="ONECH_DEPS_PARSE_ERROR",
        ) from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"Expected JSON object in {path}.")
    nodes = cast(dict[str, Any], raw).get("nodes", [])
    if not isinstance(nodes, list):
        raise ConfigError(f"Expected 'nodes' list in {path}.")
    caps: list[str] = []
    for node in cast(list[Any], nodes):
        if isinstance(node, dict):
            node_map = cast(dict[str, Any], node)
            if node_map.get("kind") == "capability" and isinstance(node_map.get("id"), str):
                caps.append(cast(str, node_map["id"]))
    return tuple(sorted(set(caps)))


def _capabilities_from_config(cfg: OnechConfig) -> tuple[str, ...]:
    """Derive activated capability IDs from a validated `OnechConfig` when `deps.json` is omitted."""
    aiapps = cfg.aiapps
    caps: set[str] = {"core.api", "core.auth", "core.db", "core.llm"}
    if aiapps.storage is not None or aiapps.docai is not None:
        caps.add("core.storage")
    if aiapps.docai is not None:
        caps.add("core.docai")
    if aiapps.jobs is not None or aiapps.docai is not None:
        caps.add("core.jobs")
    if aiapps.sap is not None:
        caps.add("core.sap")
    return tuple(sorted(caps))


class Solution(Construct):
    """Single top-level CDK construct wired strictly from activated capabilities.

    `Solution.__init__` accepts flat jsii-safe primitives and CDK interfaces only
    (no Pydantic models, no `*args`/`**kwargs`, and no hidden filesystem I/O).
    Use `Solution.from_config_file(...)` to load and validate `onech.yaml` and
    optional `deps.json` from disk.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        customer: str,
        region: str = "ap-southeast-1",
        profile: str = "standard",
        tenancy_mode: str = "pooled",
        env_name: str = "prod",
        data_residency: str = "region_only",
        activated_capabilities: Sequence[str] = DEFAULT_PHASE1_CAPABILITIES,
        enable_bda: bool = False,
        auth_mode: str = "cognito_native",
        mfa_required: bool = True,
        db_instance_class: str = "t4g.medium",
        db_multi_az: bool = False,
        db_port: int = 5433,
        workflow_timeout_minutes: int = 60,
        workflow_max_steps: int = 10,
        workflow_max_hops: int = 10,
        workflow_max_retries: int = 2,
        sap_kind: str = "s4_odata",
        sap_write_mode: str = "prefill",
        sap_base_url_secret_arn: str | None = None,
        kms_key: kms.IKey | None = None,
        vpc: ec2.IVpc | None = None,
        sdk_version: str = SDK_VERSION,
        removal_policy: cdk.RemovalPolicy = cdk.RemovalPolicy.RETAIN,
    ) -> None:
        super().__init__(scope, construct_id)

        if profile not in _VALID_PROFILES:
            raise ConfigError(
                f"Invalid profile {profile!r}.",
                code="ONECH_CONFIG_INVALID",
                valid_values=sorted(_VALID_PROFILES),
            )
        if tenancy_mode not in _VALID_TENANCY_MODES:
            raise ConfigError(
                f"Invalid tenancy_mode {tenancy_mode!r}.",
                code="ONECH_CONFIG_INVALID",
                valid_values=sorted(_VALID_TENANCY_MODES),
            )
        if enable_bda and data_residency in RESTRICTED_RESIDENCY_MODES:
            raise ResidencyError(
                f"Bedrock Data Automation (enable_bda=True) is rejected under "
                f"data_residency={data_residency!r} in region {region!r}.",
                code="ONECH_RESIDENCY_BDA_REJECTED",
                valid_values=["enable_bda=False"],
                remediation=(
                    "Set enable_bda=False (the default) when data_residency is "
                    "'region_only' or 'sg_only'."
                ),
                doc_path="docs/spec.md",
            )

        self._customer = customer
        self._region = region
        self._profile = profile
        self._tenancy_mode = tenancy_mode
        self._env_name = env_name
        self._data_residency = data_residency
        self._enable_bda = enable_bda
        self._activated_capabilities: tuple[str, ...] = tuple(sorted(set(activated_capabilities)))
        cap_set = frozenset(self._activated_capabilities)

        # Standard tags applied across every synthesized resource in this Solution.
        tags = cdk.Tags.of(self)
        tags.add("onech:customer", customer)
        tags.add("onech:env", env_name)
        tags.add("onech:sdk-version", sdk_version)
        tags.add("onech:tenancy-mode", tenancy_mode)

        # 1. Pooled ControlPlane (default per ADR 0001; omitted for single / multi_company)
        self._control_plane: ControlPlane | None = None
        if tenancy_mode == "pooled":
            self._control_plane = ControlPlane(
                self,
                "ControlPlane",
                customer=customer,
                env_name=env_name,
                kms_key=kms_key,
                removal_policy=removal_policy,
            )

        shared_kms_key = (
            kms_key
            if kms_key is not None
            else (self._control_plane.kms_key if self._control_plane is not None else None)
        )

        # 2. Encrypted IngestBucket (`core.storage`)
        self._ingest_bucket: IngestBucket | None = None
        if "core.storage" in cap_set:
            self._ingest_bucket = IngestBucket(
                self,
                "IngestBucket",
                customer=customer,
                env_name=env_name,
                kms_key=shared_kms_key,
                removal_policy=removal_policy,
            )

        # 3. Graviton RDS PostgreSQL 18.3-R2 (`core.db`)
        self._database: Database | None = None
        if "core.db" in cap_set:
            normalized_db_instance_class = db_instance_class.removeprefix("db.")
            self._database = Database(
                self,
                "Database",
                customer=customer,
                env_name=env_name,
                vpc=vpc,
                kms_key=shared_kms_key,
                instance_class=normalized_db_instance_class,
                multi_az=db_multi_az,
                port=db_port,
                removal_policy=removal_policy,
            )

        # 4. Cognito Auth (`core.auth`)
        self._auth: Auth | None = None
        if "core.auth" in cap_set:
            self._auth = Auth(
                self,
                "Auth",
                customer=customer,
                env_name=env_name,
                auth_mode=auth_mode,
                mfa_required=mfa_required,
                removal_policy=removal_policy,
            )

        # 5. ARM64 API Lambda + HTTP API (`core.api`)
        self._api: Api | None = None
        if "core.api" in cap_set:
            self._api = Api(
                self,
                "Api",
                customer=customer,
                env_name=env_name,
                region=region,
                tenancy_mode=tenancy_mode,
                data_residency=data_residency,
                user_pool=self._auth.user_pool if self._auth is not None else None,
                user_pool_client=self._auth.user_pool_client if self._auth is not None else None,
                kms_key=shared_kms_key,
                removal_policy=removal_policy,
            )

        # 6. Bounded Step Functions Workflow (`core.jobs` or `core.docai`)
        self._workflow: Workflow | None = None
        if "core.jobs" in cap_set or "core.docai" in cap_set:
            self._workflow = Workflow(
                self,
                "Workflow",
                customer=customer,
                env_name=env_name,
                region=region,
                data_residency=data_residency,
                timeout_minutes=workflow_timeout_minutes,
                max_steps=workflow_max_steps,
                max_hops=workflow_max_hops,
                max_retries=workflow_max_retries,
                enable_bda=enable_bda,
                kms_key=shared_kms_key,
                removal_policy=removal_policy,
            )

        # 7. SAP ERP Connector (`core.sap` ONLY — zero SAP resources when absent)
        self._erp_connector: ErpConnector | None = None
        if "core.sap" in cap_set:
            self._erp_connector = ErpConnector(
                self,
                "ErpConnector",
                customer=customer,
                env_name=env_name,
                sap_kind=sap_kind,
                write_mode=sap_write_mode,
                base_url_secret_arn=sap_base_url_secret_arn,
                kms_key=shared_kms_key,
                removal_policy=removal_policy,
            )

    @classmethod
    def from_config_file(
        cls,
        scope: Construct,
        construct_id: str,
        *,
        path: str = "onech.yaml",
        deps_path: str | None = None,
        env: str | None = None,
        data_residency: str = "region_only",
        enable_bda: bool = False,
        removal_policy: cdk.RemovalPolicy | None = None,
    ) -> Solution:
        """Load & validate `onech.yaml` (and optional `deps.json`), then instantiate `Solution`."""
        effective_removal_policy = (
            removal_policy
            if removal_policy is not None
            else (
                cdk.RemovalPolicy.DESTROY
                if os.getenv("ONECH_EPHEMERAL_DESTROY") == "1"
                else cdk.RemovalPolicy.RETAIN
            )
        )
        policy = PolicyConfig(
            data_residency=cast(Any, data_residency),
        )
        cfg = load_onech_config(path, env=env, policy=policy)
        aiapps = cfg.aiapps

        activated_capabilities = (
            _capabilities_from_deps_file(deps_path)
            if deps_path is not None
            else _capabilities_from_config(cfg)
        )

        kms_key_ref: kms.IKey | None = None
        if aiapps.storage is not None and aiapps.storage.kms_key_arn is not None:
            kms_key_ref = kms.Key.from_key_arn(
                scope,
                f"{construct_id}ImportedKey",
                aiapps.storage.kms_key_arn,
            )

        return cls(
            scope,
            construct_id,
            customer=cfg.customer,
            region=aiapps.region,
            profile=aiapps.profile,
            tenancy_mode=aiapps.tenancy.mode,
            env_name=env or "prod",
            data_residency=data_residency,
            activated_capabilities=activated_capabilities,
            enable_bda=enable_bda,
            auth_mode=aiapps.auth.mode,
            mfa_required=(aiapps.auth.mfa == "required"),
            db_instance_class=(aiapps.db.instance_class or "t4g.medium").removeprefix("db."),
            db_multi_az=aiapps.db.multi_az,
            workflow_timeout_minutes=(
                aiapps.jobs.timeout_minutes if aiapps.jobs is not None else 60
            ),
            workflow_max_steps=aiapps.jobs.max_steps if aiapps.jobs is not None else 10,
            workflow_max_hops=aiapps.jobs.max_hops if aiapps.jobs is not None else 10,
            workflow_max_retries=aiapps.jobs.max_retries if aiapps.jobs is not None else 2,
            sap_kind=aiapps.sap.kind if aiapps.sap is not None else "s4_odata",
            sap_write_mode=aiapps.sap.write_mode if aiapps.sap is not None else "prefill",
            sap_base_url_secret_arn=(
                aiapps.sap.base_url_secret if aiapps.sap is not None else None
            ),
            kms_key=kms_key_ref,
            sdk_version=cfg.sdk_version or SDK_VERSION,
            removal_policy=effective_removal_policy,
        )

    @property
    def customer(self) -> str:
        return self._customer

    @property
    def region(self) -> str:
        return self._region

    @property
    def profile(self) -> str:
        return self._profile

    @property
    def tenancy_mode(self) -> str:
        return self._tenancy_mode

    @property
    def env_name(self) -> str:
        return self._env_name

    @property
    def data_residency(self) -> str:
        return self._data_residency

    @property
    def enable_bda(self) -> bool:
        return self._enable_bda

    @property
    def activated_capabilities(self) -> tuple[str, ...]:
        return self._activated_capabilities

    @property
    def control_plane(self) -> ControlPlane | None:
        return self._control_plane

    @property
    def ingest_bucket(self) -> IngestBucket | None:
        return self._ingest_bucket

    @property
    def database(self) -> Database | None:
        return self._database

    @property
    def auth(self) -> Auth | None:
        return self._auth

    @property
    def api(self) -> Api | None:
        return self._api

    @property
    def workflow(self) -> Workflow | None:
        return self._workflow

    @property
    def erp_connector(self) -> ErpConnector | None:
        return self._erp_connector
