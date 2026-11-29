"""Stage 1 deterministic composition engine (`onech.yaml`, `deps.json`, `bom.json`, `gaps.yaml`, `composition.md`)."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import jsonschema
import yaml
from jsonschema import Draft202012Validator

from onech.aiapps.compose.pricing import (
    PricingClient,
    estimate_monthly_cost,
    resolve_pricing,
)
from onech.aiapps.config.loader import validate_config
from onech.aiapps.config.models import CustomerConfig, PolicyConfig
from onech.aiapps.config.profiles import profile_defaults, validate_profile_rules
from onech.aiapps.config.region import (
    RegionSnapshot,
    load_region_snapshot,
    normalize_data_residency,
    validate_guardrail_policy,
    validate_model_policy,
)
from onech.aiapps.deps.catalog import (
    CAPABILITY_CATALOG,
    RECIPES_REQUIRING_DOCAI,
    RECIPES_REQUIRING_JOBS,
    RECIPES_REQUIRING_KNOWLEDGE,
    RECIPES_REQUIRING_SAP,
)
from onech.aiapps.deps.graph import build_deps_graph, build_gaps_report
from onech.aiapps.errors import (
    ConfigError,
    ExitCode,
    OnechError,
    PolicyViolationError,
)

__all__ = [
    "UNBOUNDED_EXECUTION_MODELS",
    "ComposeResult",
    "compose_from_dir",
    "compose_solution",
]

UNBOUNDED_EXECUTION_MODELS: frozenset[str] = frozenset(
    {"open_ended", "autonomous_loop", "dynamic_plan"}
)
_NON_ENGLISH_SEA_LANGS: frozenset[str] = frozenset({"th", "vi", "ms", "id", "tl", "zh", "ja", "ko"})
_SDK_VERSION = "0.0.0"


@dataclass(frozen=True)
class ComposeResult:
    """Deterministic output of Stage 1 `compose_solution`."""

    exit_code: ExitCode
    content_hash: str
    composition_md: str
    onech_config: dict[str, Any] | None = None
    deps_graph: dict[str, Any] | None = None
    bom: dict[str, Any] | None = None
    gaps: dict[str, Any] | None = None
    written_files: tuple[str, ...] = ()
    conflict_error: OnechError | None = None


def _default_contracts_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "contracts" / "v1"
        if candidate.is_dir():
            return candidate
    return Path.cwd() / "contracts" / "v1"


def _canonical_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def _validate_input_schema(payload: dict[str, Any], schema_name: str) -> None:
    schema_path = _default_contracts_dir() / schema_name
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator: Any = Draft202012Validator(schema)
    try:
        validator.validate(payload)
    except jsonschema.ValidationError as exc:
        raise ConfigError(
            f"Input failed {schema_name} validation: {exc.message}",
            code="ONECH_INPUT_SCHEMA_INVALID",
            remediation=f"Fix the input file to conform to contracts/v1/{schema_name}.",
            doc_path="docs/spec.md",
        ) from exc


def _load_structured_file(path: Path, *, required: bool = True) -> dict[str, Any]:
    if not path.is_file():
        if not required:
            return {}
        raise OnechError(
            f"Required compose input file not found: {path}",
            code="ONECH_INPUT_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation=f"Create {path.name} in the --inputs directory before running compose.",
        )
    try:
        parsed: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(
            f"Malformed YAML/JSON in {path}: {exc}",
            code="ONECH_INPUT_PARSE_ERROR",
            remediation=f"Fix syntax errors in {path.name}.",
        ) from exc
    if not isinstance(parsed, dict):
        raise ConfigError(
            f"Expected mapping in {path}.",
            code="ONECH_INPUT_INVALID",
        )
    return cast(dict[str, Any], parsed)


def _render_conflict_md(
    *,
    customer_id: str,
    region: str,
    error: OnechError,
    composed_at: str,
) -> str:
    lines = [
        f"# Composition Refused — {customer_id}",
        "",
        f"- **Status:** `POLICY_CONFLICT` (exit `{int(error.exit_code)}`)",
        f"- **Region:** `{region}`",
        f"- **Composed at:** `{composed_at}`",
        f"- **Error code:** `{error.code}`",
        "",
        "## Conflict Cause",
        "",
        error.cause,
        "",
        "## Remediation",
        "",
        error.remediation,
        "",
        "No `onech.yaml`, `deps.json`, `bom.json`, or `gaps.yaml` was written.",
        "",
    ]
    return "\n".join(lines)


def _render_composition_md(
    *,
    customer: CustomerConfig,
    onech_raw: dict[str, Any],
    bom: dict[str, Any],
    gaps: dict[str, Any],
    deps_graph: dict[str, Any],
    composed_at: str,
) -> str:
    aiapps = cast(dict[str, Any], onech_raw["aiapps"])
    tenancy = cast(dict[str, Any], aiapps["tenancy"])
    auth = cast(dict[str, Any], aiapps["auth"])
    cost = cast(dict[str, Any], bom["monthly_cost_estimate_usd"])
    blocking_count = int(gaps["blocking_count"])
    status_label = (
        "COMPLETE (exit 0)"
        if blocking_count == 0
        else f"GAPS_FOUND ({blocking_count} blocking, exit 11)"
    )

    lines = [
        f"# Stage 1 Composition — {customer.name} (`{customer.customer_id}`)",
        "",
        f"- **Status:** {status_label}",
        f"- **Region:** `{aiapps['region']}`",
        f"- **Profile:** `{aiapps['profile']}` (hardened: `{str(aiapps['hardened']).lower()}`)",
        f"- **Tenancy:** `{tenancy['mode']}` (BYOA: `{str(tenancy.get('byoa', False)).lower()}`)",
        f"- **Auth mode:** `{auth['mode']}`",
        f"- **Estimated monthly AWS cost (USD):** ${cost['low']:.2f} - ${cost['high']:.2f} (`{cost['basis']}`)",
        f"- **Deps graph hash:** `{deps_graph['content_hash']}`",
        f"- **Composed at:** `{composed_at}`",
        "",
        "## Activated Models",
        "",
    ]
    for model in cast(list[dict[str, Any]], bom["models"]):
        lines.append(f"- `{model['task']}`: `{model['model_id']}` (`{model['route']}`)")

    lines.extend(["", "## Blocking Gaps", ""])
    gap_items = cast(list[dict[str, Any]], gaps["gaps"])
    if not gap_items:
        lines.append("None — all required pre-generate and pre-deploy inputs are satisfied.")
    else:
        for gap in gap_items:
            lines.append(
                f"- `{gap['leaf_id']}` ({gap['phase']}, owner: `{gap['owner']}` / `{gap['role']}`): {gap['reason']}"
            )
    lines.append("")
    return "\n".join(lines)


def _check_policy_conflicts_early(
    requirements: dict[str, Any],
    customer: CustomerConfig,
    environment: dict[str, Any],
    policy: PolicyConfig,
    *,
    target_env: str,
) -> None:
    """Enforce Stage 1 policy/scope gates before synthesizing `onech.yaml`."""
    if requirements.get("ai_enabled", True) is False:
        raise PolicyViolationError(
            "ai_enabled=false is out of scope for onech-aiapps; standard non-AI stacks should not use this SDK.",
            code="ONECH_AI_DISABLED",
            remediation="Set ai_enabled: true or use a non-AI infrastructure template.",
        )

    cloud = str(requirements.get("cloud", "aws")).lower()
    if cloud != "aws":
        raise PolicyViolationError(
            f"Unsupported cloud target {cloud!r}; onech-aiapps targets AWS Bedrock only.",
            code="ONECH_CLOUD_UNSUPPORTED",
            valid_values=["aws"],
            remediation="Set cloud: aws in requirements.yaml.",
        )

    exec_model = str(requirements.get("execution_model", "bounded_dag"))
    if exec_model in UNBOUNDED_EXECUTION_MODELS:
        raise PolicyViolationError(
            f"Unbounded/cyclic/ill-defined execution_model {exec_model!r} is forbidden; workflows must be bounded DAGs.",
            code="ONECH_UNBOUNDED_WORKFLOW",
            valid_values=["bounded_dag", "fixed_cap_agent"],
            remediation="Use execution_model: bounded_dag or fixed_cap_agent.",
        )

    repo = requirements.get("repo")
    if isinstance(repo, dict) and cast(dict[str, Any], repo).get("visibility") == "public":
        raise PolicyViolationError(
            "Public target Git repositories (repo.visibility: public) are forbidden for customer AI applications.",
            code="ONECH_PUBLIC_REPO_FORBIDDEN",
            valid_values=["private"],
            remediation="Change repo.visibility to 'private' in requirements.yaml.",
        )

    evals_tier = requirements.get("evals_tier")
    if evals_tier == "poc" and target_env == "prod":
        raise PolicyViolationError(
            "evals_tier='poc' is forbidden for production compositions.",
            code="ONECH_POC_EVALS_ON_PROD",
            valid_values=["production"],
            remediation="Set evals_tier: production in requirements.yaml.",
        )

    env_region = str(environment["region"])
    if env_region != customer.region:
        raise PolicyViolationError(
            f"Region mismatch between customer.json ({customer.region!r}) and environment.yaml ({env_region!r}).",
            code="ONECH_REGION_MISMATCH",
            remediation="Align region in customer.json and environment.yaml.",
        )

    profile = str(requirements.get("profile", "standard"))
    hardened = bool(requirements.get("hardened", False))
    validate_profile_rules(profile, hardened)
    normalize_data_residency(policy.data_residency, customer.region)


def _write_conflict_only(
    out_dir: Path | None,
    *,
    dry_run: bool,
    composition_md: str,
) -> tuple[str, ...]:
    if dry_run or out_dir is None:
        return ()
    out_dir.mkdir(parents=True, exist_ok=True)
    comp_path = out_dir / "composition.md"
    comp_path.write_text(composition_md, encoding="utf-8")
    return ("composition.md",)


def _build_bom(
    *,
    region: str,
    profile: str,
    onech_raw: dict[str, Any],
    deps_graph: dict[str, Any],
    snapshot: RegionSnapshot,
    pricing_dir: Path | None,
    pricing_client: PricingClient | None,
    today: datetime,
) -> dict[str, Any]:
    aiapps = cast(dict[str, Any], onech_raw["aiapps"])
    activated_caps = sorted(
        str(node["id"])
        for node in cast(list[dict[str, Any]], deps_graph["nodes"])
        if node.get("kind") == "capability"
    )

    services: set[str] = set()
    packages: list[dict[str, Any]] = [
        {"name": "onech-aiapps", "version": _SDK_VERSION, "extra": None}
    ]
    seen_extras: set[str] = set()

    for cap_id in activated_caps:
        spec = CAPABILITY_CATALOG.get(cap_id)
        if spec is None:
            continue
        services.update(spec.aws_services)
        if spec.optional_extra is not None and spec.optional_extra not in seen_extras:
            seen_extras.add(spec.optional_extra)
            packages.append(
                {
                    "name": "onech-aiapps",
                    "version": _SDK_VERSION,
                    "extra": spec.optional_extra,
                }
            )

    db_cfg = cast(dict[str, Any], aiapps["db"])
    db_engine = str(db_cfg["engine"])
    services.discard("rds_pg_18")
    services.add(db_engine)

    net_cfg = aiapps.get("network")
    if (
        isinstance(net_cfg, dict)
        and cast(dict[str, Any], net_cfg).get("egress") == "network_firewall"
    ):
        services.add("network_firewall")

    sorted_services = sorted(services)
    sorted_packages = sorted(packages, key=lambda p: (str(p["name"]), str(p.get("extra") or "")))

    models_list: list[dict[str, Any]] = []
    llm_models = cast(dict[str, dict[str, Any]], cast(dict[str, Any], aiapps["llm"])["models"])
    for task in sorted(llm_models.keys()):
        mid = str(llm_models[task]["id"])
        entry = snapshot.models[mid]
        models_list.append({"task": task, "model_id": mid, "route": entry.route})

    knowledge_cfg = aiapps.get("knowledge")
    if isinstance(knowledge_cfg, dict):
        embed_id = str(cast(dict[str, Any], knowledge_cfg)["embed"])
        embed_entry = snapshot.models[embed_id]
        models_list.append({"task": "embed", "model_id": embed_id, "route": embed_entry.route})

    models_list.sort(key=lambda m: (str(m["task"]), str(m["model_id"])))

    pricing = resolve_pricing(
        region,
        live_client=pricing_client,
        pricing_dir=pricing_dir,
        today=today.date(),
        strict=(profile == "strict"),
    )
    monthly_cost = estimate_monthly_cost(sorted_services, pricing)

    return {
        "schema_version": "1.0",
        "region": region,
        "profile": profile,
        "pricing_source": pricing.pricing_source,
        "fetched_at": pricing.captured_at,
        "pricing_hash": pricing.pricing_hash,
        "services": sorted_services,
        "packages": sorted_packages,
        "models": models_list,
        "monthly_cost_estimate_usd": monthly_cost,
    }


def compose_solution(
    requirements: dict[str, Any],
    environment: dict[str, Any],
    policy_raw: dict[str, Any],
    customer_raw: dict[str, Any],
    *,
    out_dir: str | Path | None = None,
    dry_run: bool = False,
    clock: Callable[[], datetime] | None = None,
    region_dir: Path | None = None,
    pricing_dir: Path | None = None,
    pricing_client: PricingClient | None = None,
    model_overrides: dict[str, str] | None = None,
    target_env: str = "prod",
) -> ComposeResult:
    """Run Stage 1 deterministic composition.

    - Exit 12 (`REFUSED_CONTEXT`): raises if `AWS_EXECUTION_ENV` is set (writes 0 files).
    - Exit 64 (`USAGE`): raises `ConfigError` on schema-invalid inputs (writes 0 files).
    - Exit 10 (`POLICY_CONFLICT`): writes ONLY `composition.md` (never `onech.yaml`).
    - Exit 11 (`GAPS_FOUND`): writes all 5 artifacts with non-empty `gaps.yaml`.
    - Exit 0 (`OK`): writes all 5 artifacts with empty `gaps.yaml`.
    """
    if os.environ.get("AWS_EXECUTION_ENV"):
        raise OnechError(
            "Refusing to run Stage 1 compose inside an AWS Lambda/ECS execution environment (AWS_EXECUTION_ENV is set).",
            code="ONECH_REFUSED_CONTEXT",
            exit_code=ExitCode.REFUSED_CONTEXT,
            remediation="Run `onech aiapps compose` on a developer workstation or CI runner, never inside a runtime Lambda.",
            doc_path="docs/spec.md",
        )

    # Validate all 4 inputs against contracts/v1/ schemas (exit 64 on violation, 0 files written).
    _validate_input_schema(requirements, "requirements.schema.json")
    _validate_input_schema(environment, "environment.schema.json")
    _validate_input_schema(policy_raw, "policy.schema.json")
    _validate_input_schema(customer_raw, "customer.schema.json")

    customer = CustomerConfig.model_validate(customer_raw)
    effective_sector = policy_raw.get("sector") or customer.sector or "general"
    policy_merged = dict(policy_raw)
    policy_merged["sector"] = effective_sector
    policy = PolicyConfig.model_validate(policy_merged)

    now_dt = clock() if clock is not None else datetime.now(UTC)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=UTC)
    composed_at = now_dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    out_path = Path(out_dir) if out_dir is not None else None

    try:
        _check_policy_conflicts_early(
            requirements,
            customer,
            environment,
            policy,
            target_env=target_env,
        )

        region = customer.region
        snapshot = load_region_snapshot(region, region_dir=region_dir)
        residency = normalize_data_residency(policy.data_residency, region)

        profile = str(requirements.get("profile", "standard"))
        hardened = bool(requirements.get("hardened", False))
        defaults = profile_defaults(profile)
        provenance: dict[str, str] = {
            "aiapps.profile": "requirements" if "profile" in requirements else "default",
            "aiapps.region": "customer",
        }

        # Normalize apps & languages canonically for order-independence.
        raw_apps = [cast(dict[str, Any], a) for a in cast(list[Any], requirements["apps"])]
        sorted_apps = sorted(
            raw_apps,
            key=lambda a: (
                str(a["recipe"]),
                str(a.get("target") or ""),
                str(a.get("review") or ""),
                str(a.get("id") or ""),
            ),
        )
        apps_entries: list[dict[str, Any]] = []
        recipes_set: set[str] = set()
        needs_hitl = False
        hitl_review = "exceptions_only"
        for app in sorted_apps:
            recipe = str(app["recipe"])
            recipes_set.add(recipe)
            entry: dict[str, Any] = {"recipe": recipe}
            if app.get("target") is not None:
                entry["target"] = str(app["target"])
            if app.get("review") is not None:
                entry["review"] = str(app["review"])
                if entry["review"] != "none":
                    needs_hitl = True
                    if entry["review"] == "required":
                        hitl_review = "required"
            elif recipe in RECIPES_REQUIRING_DOCAI:
                needs_hitl = True
                hitl_review = "required"
            apps_entries.append(entry)

        languages = sorted({str(lang) for lang in cast(list[Any], requirements["languages"])})

        # Tenancy (pooled ControlPlane default per ADR 0001).
        tenancy_mode = str(requirements.get("tenancy_mode", "pooled"))
        tenancy: dict[str, Any] = {"mode": tenancy_mode, "byoa": False}
        provenance["aiapps.tenancy.mode"] = (
            "requirements" if "tenancy_mode" in requirements else "default"
        )

        # Auth (cognito_native default unless IdP supplied).
        integrations = cast(dict[str, Any], requirements.get("integrations") or {})
        req_idp = integrations.get("idp")
        env_identity = cast(dict[str, Any], environment.get("identity") or {})
        auth: dict[str, Any] = deepcopy(cast(dict[str, Any], defaults["auth"]))
        if isinstance(req_idp, dict):
            req_idp_map = cast(dict[str, Any], req_idp)
            auth["mode"] = (
                "oidc_direct_api" if req_idp_map.get("direct_api") else "cognito_federated"
            )
            auth["idp"] = {
                "type": str(req_idp_map["type"]),
                "issuer": str(req_idp_map["issuer"]),
            }
            provenance["aiapps.auth.mode"] = "requirements"
        elif env_identity.get("idp_type") in {"oidc", "saml"} and env_identity.get("issuer"):
            auth["mode"] = "cognito_federated"
            auth["idp"] = {
                "type": str(env_identity["idp_type"]),
                "issuer": str(env_identity["issuer"]),
            }
            provenance["aiapps.auth.mode"] = "environment"
        else:
            auth["mode"] = "cognito_native"
            provenance["aiapps.auth.mode"] = "default"

        if env_identity.get("mfa_enforced") is True or profile == "strict":
            auth["mfa"] = "required"

        # LLM models & policy precedence (policy overrides profile defaults when constraining residency).
        llm_cfg: dict[str, Any] = deepcopy(cast(dict[str, Any], defaults["llm"]))
        if residency == "region_only":
            llm_cfg["inference"] = "in_region"
            llm_cfg["sensitive"] = "in_region"
            if profile == "budget":
                llm_cfg["models"] = {
                    "chat": {"id": "anthropic.claude-sonnet-5", "budget_usd_per_unit": 0.02},
                    "extract": {"id": "anthropic.claude-sonnet-5", "budget_usd_per_unit": 0.01},
                }
            provenance["aiapps.llm.inference"] = "policy"
        elif residency == "apac":
            llm_cfg["inference"] = "geo"
            provenance["aiapps.llm.inference"] = "policy"
        else:
            provenance["aiapps.llm.inference"] = "profile"

        if model_overrides:
            models_map = cast(dict[str, dict[str, Any]], llm_cfg["models"])
            for task_name, mid in sorted(model_overrides.items()):
                models_map[task_name] = {"id": mid}
                provenance[f"aiapps.llm.models.{task_name}"] = "override"

        # Validate policy-declared opt-in & judge models against sector/residency rules.
        for opt_in_mid in policy.models_signed_opt_in:
            validate_model_policy(
                "chat",
                opt_in_mid,
                region=region,
                data_residency=policy.data_residency,
                sector=policy.sector,
                geo_allowed=policy.geo_allowed,
                judge_models_allowed=policy.judge_models_allowed,
                models_signed_opt_in=policy.models_signed_opt_in,
                models_with_transfer_assessment=policy.models_with_transfer_assessment,
                snapshot=snapshot,
                today=now_dt.date(),
            )
        for judge_mid in policy.judge_models_allowed:
            validate_model_policy(
                "judge",
                judge_mid,
                region=region,
                data_residency=policy.data_residency,
                sector=policy.sector,
                geo_allowed=policy.geo_allowed,
                judge_models_allowed=policy.judge_models_allowed,
                models_signed_opt_in=policy.models_signed_opt_in,
                models_with_transfer_assessment=policy.models_with_transfer_assessment,
                snapshot=snapshot,
                today=now_dt.date(),
            )

        # Guardrails tier resolution.
        needs_sea_guardrails = any(
            lang.split("-")[0] in _NON_ENGLISH_SEA_LANGS for lang in languages
        )
        guardrail_tier = (
            "standard"
            if needs_sea_guardrails
            and (residency != "region_only" or "guardrails" in policy.geo_allowed)
            else "classic"
        )
        guardrail_entry = validate_guardrail_policy(
            guardrail_tier,
            region=region,
            data_residency=policy.data_residency,
            geo_allowed=policy.geo_allowed,
            snapshot=snapshot,
            today=now_dt.date(),
        )
        guardrails_cfg: dict[str, Any] = {
            "tier": guardrail_tier,
            "profile_id": guardrail_entry.profile_id,
        }

        # Assemble aiapps config ("Nothing without a requirement").
        aiapps_cfg: dict[str, Any] = {
            "profile": profile,
            "hardened": hardened,
            "region": region,
            "tenancy": tenancy,
            "llm": llm_cfg,
            "auth": auth,
            "db": deepcopy(cast(dict[str, Any], defaults["db"])),
            "guardrails": guardrails_cfg,
            "observability": deepcopy(cast(dict[str, Any], defaults["observability"])),
            "apps": apps_entries,
        }

        storage_cfg: dict[str, Any] = {"bucket_prefix": f"{customer.customer_id}-aiapps"}
        kms_keys = environment.get("kms_keys")
        if isinstance(kms_keys, list) and kms_keys:
            storage_cfg["kms_key_arn"] = sorted(str(k) for k in cast(list[Any], kms_keys))[0]
            provenance["aiapps.storage.kms_key_arn"] = "environment"
        aiapps_cfg["storage"] = storage_cfg

        if recipes_set.intersection(RECIPES_REQUIRING_KNOWLEDGE):
            aiapps_cfg["knowledge"] = {
                "vectors": "pgvector",
                "embed": "cohere.embed-multilingual-v3",
                "sources": ["s3"],
            }

        if recipes_set.intersection(RECIPES_REQUIRING_DOCAI):
            aiapps_cfg["docai"] = {
                "engine": "textract",
                "preprocess": ["rotate"],
                "field_threshold": 0.9,
            }

        if needs_hitl:
            aiapps_cfg["hitl"] = {"review": hitl_review, "quorum": 1}

        if recipes_set.intersection(RECIPES_REQUIRING_JOBS):
            aiapps_cfg["jobs"] = {
                "timeout_minutes": 60,
                "max_steps": 10,
                "max_hops": 10,
                "max_retries": 2,
            }

        req_sap = integrations.get("sap")
        if isinstance(req_sap, dict):
            req_sap_map = cast(dict[str, Any], req_sap)
            sap_cfg: dict[str, Any] = {
                "kind": str(req_sap_map["kind"]),
                "write_mode": str(req_sap_map["write_mode"]),
                "idempotency": "document_id",
            }
            if req_sap_map.get("base_url_secret"):
                sap_cfg["base_url_secret"] = str(req_sap_map["base_url_secret"])
            aiapps_cfg["sap"] = sap_cfg
            provenance["aiapps.sap"] = "requirements"
        elif recipes_set.intersection(RECIPES_REQUIRING_SAP):
            aiapps_cfg["sap"] = {
                "kind": "s4_odata",
                "write_mode": "prefill",
                "idempotency": "document_id",
            }

        aiapps_cfg["evals"] = {
            "tier": str(requirements.get("evals_tier", "production")),
            "cadence": "weekly",
        }

        # Network invariant: emit network block ONLY when explicitly discovered; never default.
        env_net = environment.get("network")
        if isinstance(env_net, dict) and env_net:
            env_net_map = cast(dict[str, Any], env_net)
            net_cfg: dict[str, Any] = {}
            if env_net_map.get("vpc_id"):
                net_cfg["vpc_id"] = str(env_net_map["vpc_id"])
            if env_net_map.get("private_subnet_ids"):
                net_cfg["subnet_ids"] = sorted(
                    str(s) for s in cast(list[Any], env_net_map["private_subnet_ids"])
                )
            if env_net_map.get("egress"):
                net_cfg["egress"] = str(env_net_map["egress"])
            if net_cfg:
                aiapps_cfg["network"] = net_cfg
                provenance["aiapps.network"] = "environment"

        onech_raw: dict[str, Any] = {
            "version": 1,
            "sdk_version": _SDK_VERSION,
            "customer": customer.customer_id,
            "account_id": customer.aws_account_id,
            "aiapps": aiapps_cfg,
            "_provenance": {k: provenance[k] for k in sorted(provenance.keys())},
        }

        # Full strict Pydantic + region/residency/EOL validation on synthesized onech.yaml.
        validate_config(
            onech_raw,
            policy=policy,
            region_dir=region_dir,
            today=now_dt.date(),
        )

    except PolicyViolationError as conflict:
        conflict_md = _render_conflict_md(
            customer_id=customer.customer_id,
            region=customer.region,
            error=conflict,
            composed_at=composed_at,
        )
        written = _write_conflict_only(out_path, dry_run=dry_run, composition_md=conflict_md)
        return ComposeResult(
            exit_code=ExitCode.POLICY_CONFLICT,
            content_hash=_canonical_hash(
                {"composition_md": conflict_md, "error": conflict.to_dict()}
            ),
            composition_md=conflict_md,
            onech_config=None,
            deps_graph=None,
            bom=None,
            gaps=None,
            written_files=written,
            conflict_error=conflict,
        )

    # Build requirement-driven deps.json, gaps.yaml, bom.json, and composition.md.
    deps_graph = build_deps_graph(requirements, environment, policy_raw)
    gaps = build_gaps_report(deps_graph)
    bom = _build_bom(
        region=customer.region,
        profile=str(cast(dict[str, Any], onech_raw["aiapps"])["profile"]),
        onech_raw=onech_raw,
        deps_graph=deps_graph,
        snapshot=snapshot,
        pricing_dir=pricing_dir,
        pricing_client=pricing_client,
        today=now_dt,
    )
    composition_md = _render_composition_md(
        customer=customer,
        onech_raw=onech_raw,
        bom=bom,
        gaps=gaps,
        deps_graph=deps_graph,
        composed_at=composed_at,
    )

    exit_code = ExitCode.GAPS_FOUND if int(gaps["blocking_count"]) > 0 else ExitCode.OK
    bundle_hash = _canonical_hash(
        {
            "onech": onech_raw,
            "deps": deps_graph,
            "bom": bom,
            "gaps": gaps,
            "composition_md": composition_md,
        }
    )

    written_files: tuple[str, ...] = ()
    if not dry_run and out_path is not None:
        out_path.mkdir(parents=True, exist_ok=True)
        (out_path / "onech.yaml").write_text(
            yaml.safe_dump(onech_raw, sort_keys=True, allow_unicode=False),
            encoding="utf-8",
        )
        (out_path / "deps.json").write_text(
            json.dumps(deps_graph, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (out_path / "bom.json").write_text(
            json.dumps(bom, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (out_path / "gaps.yaml").write_text(
            yaml.safe_dump(gaps, sort_keys=True, allow_unicode=False),
            encoding="utf-8",
        )
        (out_path / "composition.md").write_text(composition_md, encoding="utf-8")
        written_files = (
            "bom.json",
            "composition.md",
            "deps.json",
            "gaps.yaml",
            "onech.yaml",
        )

    return ComposeResult(
        exit_code=exit_code,
        content_hash=bundle_hash,
        composition_md=composition_md,
        onech_config=onech_raw,
        deps_graph=deps_graph,
        bom=bom,
        gaps=gaps,
        written_files=written_files,
        conflict_error=None,
    )


def compose_from_dir(
    inputs_dir: str | Path,
    out_dir: str | Path | None = None,
    *,
    dry_run: bool = False,
    clock: Callable[[], datetime] | None = None,
    region_dir: Path | None = None,
    pricing_dir: Path | None = None,
    pricing_client: PricingClient | None = None,
    model_overrides: dict[str, str] | None = None,
    target_env: str = "prod",
) -> ComposeResult:
    """Load the 4 Stage 1 input files from `inputs_dir` and run `compose_solution`."""
    in_path = Path(inputs_dir)
    if not in_path.is_dir():
        raise OnechError(
            f"Inputs directory not found: {in_path}",
            code="ONECH_INPUTS_DIR_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation="Pass a valid --inputs directory containing requirements.yaml, environment.yaml, policy.yaml, and customer.json.",
        )

    requirements = _load_structured_file(in_path / "requirements.yaml")
    environment = _load_structured_file(in_path / "environment.yaml")
    policy_raw = _load_structured_file(in_path / "policy.yaml")
    customer_raw = _load_structured_file(in_path / "customer.json")

    return compose_solution(
        requirements=requirements,
        environment=environment,
        policy_raw=policy_raw,
        customer_raw=customer_raw,
        out_dir=out_dir,
        dry_run=dry_run,
        clock=clock,
        region_dir=region_dir,
        pricing_dir=pricing_dir,
        pricing_client=pricing_client,
        model_overrides=model_overrides,
        target_env=target_env,
    )
