"""Stage 0 environment discovery with provenance tags and zero network assumptions."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, cast

import jsonschema
import yaml
from jsonschema import Draft202012Validator

from onech.aiapps.errors import ConfigError, ExitCode, OnechError

__all__ = [
    "AccountScanner",
    "discover_environment",
    "write_environment",
]

_VALID_DISCOVERY_METHODS: frozenset[str] = frozenset(
    {"scan", "customer_run_scan", "vended_account", "documents", "questionnaire"}
)
_VALID_SOURCES: frozenset[str] = _VALID_DISCOVERY_METHODS | {"assumed_strict"}


class AccountScanner(Protocol):
    """Read-only AWS account scanner protocol (STS / Bedrock / KMS / optional VPC)."""

    def scan(self) -> dict[str, Any]: ...


def _default_contracts_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "contracts" / "v1"
        if candidate.is_dir():
            return candidate
    return Path.cwd() / "contracts" / "v1"


def _validate_environment_schema(payload: dict[str, Any]) -> None:
    schema_path = _default_contracts_dir() / "environment.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator: Any = Draft202012Validator(schema)
    try:
        validator.validate(payload)
    except jsonschema.ValidationError as exc:
        raise ConfigError(
            f"Discovered environment failed schema validation: {exc.message}",
            code="ONECH_ENVIRONMENT_INVALID",
            remediation="Ensure environment facts match contracts/v1/environment.schema.json.",
            doc_path="docs/spec.md",
        ) from exc


def _normalize_network(raw_network: Any) -> dict[str, Any] | None:
    """Return normalized network facts only when explicitly provided; never default."""
    if not isinstance(raw_network, dict):
        return None
    net_map = cast(dict[str, Any], raw_network)
    normalized: dict[str, Any] = {}
    if net_map.get("vpc_id") is not None:
        normalized["vpc_id"] = str(net_map["vpc_id"])
    raw_subnets = net_map.get("private_subnet_ids")
    if isinstance(raw_subnets, list) and raw_subnets:
        normalized["private_subnet_ids"] = sorted(
            str(item) for item in cast(list[Any], raw_subnets)
        )
    if net_map.get("egress") is not None:
        normalized["egress"] = str(net_map["egress"])
    return normalized if normalized else None


def _normalize_identity(raw_identity: Any) -> dict[str, Any] | None:
    if not isinstance(raw_identity, dict):
        return None
    id_map = cast(dict[str, Any], raw_identity)
    normalized: dict[str, Any] = {}
    if id_map.get("idp_type") is not None:
        normalized["idp_type"] = str(id_map["idp_type"])
    if id_map.get("issuer") is not None:
        normalized["issuer"] = str(id_map["issuer"])
    if id_map.get("mfa_enforced") is not None:
        normalized["mfa_enforced"] = bool(id_map["mfa_enforced"])
    return normalized if normalized else None


def discover_environment(
    scanner: AccountScanner | None = None,
    from_file: str | Path | None = None,
    *,
    clock: Callable[[], datetime] | None = None,
    method: str | None = None,
) -> dict[str, Any]:
    """Discover Stage 0 environment facts conforming to `contracts/v1/environment.schema.json`.

    Never defaults or assumes VPC, subnets, or egress: if absent, `network` is omitted.
    Every discovered fact receives a `_source` provenance tag.
    """
    raw: dict[str, Any]
    inferred_method: str

    if from_file is not None:
        path = Path(from_file)
        if not path.is_file():
            raise OnechError(
                f"Discovery input file not found: {path}",
                code="ONECH_DISCOVER_FILE_NOT_FOUND",
                exit_code=ExitCode.NOT_FOUND,
                remediation="Pass an existing --from-file scan JSON or questionnaire YAML.",
            )
        try:
            parsed: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ConfigError(
                f"Malformed discovery input file {path}: {exc}",
                code="ONECH_DISCOVER_PARSE_ERROR",
                remediation="Fix the YAML/JSON syntax in the discovery input file.",
            ) from exc
        if not isinstance(parsed, dict):
            raise ConfigError(
                f"Discovery input {path} must be a YAML/JSON object.",
                code="ONECH_DISCOVER_INVALID",
            )
        raw = cast(dict[str, Any], parsed)
        default_file_method = (
            "customer_run_scan" if path.suffix.lower() == ".json" else "questionnaire"
        )
        inferred_method = str(raw.get("discovery_method") or default_file_method)
    elif scanner is not None:
        scanned: Any = scanner.scan()
        if not isinstance(scanned, dict):
            raise ConfigError("AccountScanner.scan() must return a mapping.")
        raw = cast(dict[str, Any], scanned)
        inferred_method = str(raw.get("discovery_method") or "scan")
    else:
        raise ConfigError(
            "discover_environment requires either an AccountScanner or --from-file input.",
            code="ONECH_DISCOVER_NO_SOURCE",
            remediation="Provide --from-file <scan.json|questionnaire.yaml> or configure an AWS scanner.",
        )

    discovery_method = method if method is not None else inferred_method
    if discovery_method not in _VALID_DISCOVERY_METHODS:
        raise ConfigError(
            f"Invalid discovery_method {discovery_method!r}.",
            code="ONECH_DISCOVER_METHOD_INVALID",
            valid_values=sorted(_VALID_DISCOVERY_METHODS),
            remediation="Use one of scan, customer_run_scan, vended_account, documents, or questionnaire.",
        )

    existing_source_raw = raw.get("_source")
    existing_source: dict[str, str] = {}
    if isinstance(existing_source_raw, dict):
        for k, v in cast(dict[str, Any], existing_source_raw).items():
            s_val = str(v)
            if s_val in _VALID_SOURCES:
                existing_source[str(k)] = s_val

    now_dt = clock() if clock is not None else datetime.now(UTC)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=UTC)
    captured_at = str(
        raw.get("captured_at") or now_dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    result: dict[str, Any] = {
        "region": raw.get("region"),
        "aws_account_id": raw.get("aws_account_id"),
        "captured_at": captured_at,
        "discovery_method": discovery_method,
    }

    source_tags: dict[str, str] = dict(existing_source)
    source_tags.setdefault("region", discovery_method)
    source_tags.setdefault("aws_account_id", discovery_method)

    identity = _normalize_identity(raw.get("identity"))
    if identity is not None:
        result["identity"] = identity
        source_tags.setdefault("identity", discovery_method)

    network = _normalize_network(raw.get("network"))
    if network is not None:
        result["network"] = network
        source_tags.setdefault("network", discovery_method)
        for net_key in sorted(network.keys()):
            source_tags.setdefault(f"network.{net_key}", discovery_method)

    raw_models = raw.get("bedrock_models_available")
    if isinstance(raw_models, list):
        result["bedrock_models_available"] = sorted(
            {str(m) for m in cast(list[Any], raw_models) if str(m)}
        )
        source_tags.setdefault("bedrock_models_available", discovery_method)

    raw_kms = raw.get("kms_keys")
    if isinstance(raw_kms, list):
        result["kms_keys"] = sorted({str(k) for k in cast(list[Any], raw_kms) if str(k)})
        source_tags.setdefault("kms_keys", discovery_method)

    result["_source"] = {k: source_tags[k] for k in sorted(source_tags.keys())}

    _validate_environment_schema(result)
    return result


def write_environment(environment: dict[str, Any], out_path: str | Path) -> Path:
    """Write validated `environment.yaml` deterministically to disk."""
    _validate_environment_schema(environment)
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        yaml.safe_dump(environment, sort_keys=True, allow_unicode=False),
        encoding="utf-8",
    )
    return target
