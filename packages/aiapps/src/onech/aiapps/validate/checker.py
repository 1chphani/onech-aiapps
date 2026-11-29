"""Solution validator: JSON Schema, Pydantic + residency/EOL, AGENTS.md budget, and orphan checks."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, cast

import jsonschema
import yaml
from jsonschema import Draft202012Validator

from onech.aiapps.config.loader import load as load_config
from onech.aiapps.config.models import PolicyConfig
from onech.aiapps.deps.graph import find_orphans
from onech.aiapps.errors import ConfigError, ExitCode, OnechError, PolicyViolationError

__all__ = [
    "MAX_AGENTS_MD_BYTES",
    "ValidationReport",
    "validate_solution",
]

MAX_AGENTS_MD_BYTES = 8192


@dataclass(frozen=True)
class ValidationReport:
    """Structured result returned when `validate_solution` passes all checks."""

    valid: bool
    config_path: str
    customer: str
    region: str
    profile: str
    agents_md_bytes: int | None
    orphans: tuple[str, ...]
    checks: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "config_path": self.config_path,
            "customer": self.customer,
            "region": self.region,
            "profile": self.profile,
            "agents_md_bytes": self.agents_md_bytes,
            "orphans": list(self.orphans),
            "checks": list(self.checks),
        }


def _default_contracts_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "contracts" / "v1"
        if candidate.is_dir():
            return candidate
    return Path.cwd() / "contracts" / "v1"


def _validate_against_schema(payload: dict[str, Any], schema_name: str, label: str) -> None:
    schema_path = _default_contracts_dir() / schema_name
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator: Any = Draft202012Validator(schema)
    try:
        validator.validate(payload)
    except jsonschema.ValidationError as exc:
        raise ConfigError(
            f"{label} failed {schema_name} validation: {exc.message}",
            code="ONECH_SCHEMA_VALIDATION_FAILED",
            remediation=f"Fix {label} so it conforms to contracts/v1/{schema_name}.",
            doc_path="docs/spec.md",
        ) from exc


def validate_solution(
    config_path: str | Path,
    *,
    deps_path: str | Path | None = None,
    agents_md_path: str | Path | None = None,
    env: str | None = None,
    policy: PolicyConfig | None = None,
    region_dir: Path | None = None,
    today: date | None = None,
) -> ValidationReport:
    """Validate `onech.yaml`, optional `AGENTS.md` size budget (<= 8192 bytes), and optional `deps.json` orphans."""
    cfg_file = Path(config_path)
    if not cfg_file.is_file():
        raise OnechError(
            f"Configuration file not found: {cfg_file}",
            code="ONECH_CONFIG_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation="Pass an existing --config path or run `onech aiapps compose` first.",
        )

    try:
        raw_parsed: Any = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(
            f"Malformed YAML in {cfg_file}: {exc}",
            code="ONECH_YAML_PARSE_ERROR",
            remediation="Fix the YAML syntax error in onech.yaml.",
        ) from exc

    if not isinstance(raw_parsed, dict):
        raise ConfigError(f"Expected top-level YAML mapping in {cfg_file}.")

    checks: list[str] = []

    # 1. JSON Schema validation against contracts/v1/onech.schema.json
    _validate_against_schema(cast(dict[str, Any], raw_parsed), "onech.schema.json", str(cfg_file))
    checks.append("onech.schema.json")

    # 2. Strict Pydantic + profile + region/residency/EOL validation via config.load()
    cfg = load_config(
        cfg_file,
        env=env,
        policy=policy,
        region_dir=region_dir,
        today=today,
    )
    checks.append("config.load")

    # 3. AGENTS.md <= 8192 bytes budget check (if explicitly passed or adjacent to config)
    agents_file: Path | None = None
    if agents_md_path is not None:
        agents_file = Path(agents_md_path)
        if not agents_file.is_file():
            raise OnechError(
                f"AGENTS.md file not found: {agents_file}",
                code="ONECH_AGENTS_MD_NOT_FOUND",
                exit_code=ExitCode.NOT_FOUND,
                remediation="Pass a valid --agents-md path or omit it.",
            )
    else:
        sibling = cfg_file.parent / "AGENTS.md"
        if sibling.is_file():
            agents_file = sibling

    agents_bytes: int | None = None
    if agents_file is not None:
        agents_bytes = agents_file.stat().st_size
        if agents_bytes > MAX_AGENTS_MD_BYTES:
            raise PolicyViolationError(
                f"AGENTS.md exceeds the {MAX_AGENTS_MD_BYTES}-byte budget ({agents_bytes} bytes at {agents_file}).",
                code="ONECH_AGENTS_MD_BUDGET_EXCEEDED",
                remediation=f"Trim AGENTS.md to <= {MAX_AGENTS_MD_BYTES} bytes.",
                doc_path="AGENTS.md",
            )
        checks.append("agents_md_budget")

    # 4. Optional deps.json orphan check ("Nothing without a requirement")
    orphans: list[str] = []
    if deps_path is not None:
        deps_file = Path(deps_path)
        if not deps_file.is_file():
            raise OnechError(
                f"Dependency graph file not found: {deps_file}",
                code="ONECH_DEPS_NOT_FOUND",
                exit_code=ExitCode.NOT_FOUND,
                remediation="Pass a valid --deps deps.json path or run `onech aiapps compose` first.",
            )
        try:
            deps_raw: Any = json.loads(deps_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigError(
                f"Malformed JSON in {deps_file}: {exc}",
                code="ONECH_DEPS_PARSE_ERROR",
                remediation="Re-generate deps.json via `onech aiapps compose`.",
            ) from exc
        if not isinstance(deps_raw, dict):
            raise ConfigError(f"Expected JSON object in {deps_file}.")
        deps_map = cast(dict[str, Any], deps_raw)
        _validate_against_schema(deps_map, "deps.schema.json", str(deps_file))
        orphans = find_orphans(cfg, deps_map)
        if orphans:
            raise PolicyViolationError(
                f"Orphan configuration section(s) not backed by any requirement in deps.json: {', '.join(orphans)}.",
                code="ONECH_ORPHAN_CONFIG",
                remediation="Remove the unrequired section(s) from onech.yaml or declare a matching aiapps.escape_hatches entry.",
                doc_path="docs/spec.md",
            )
        checks.append("deps_orphans")

    return ValidationReport(
        valid=True,
        config_path=cfg_file.as_posix(),
        customer=cfg.customer,
        region=cfg.aiapps.region,
        profile=cfg.aiapps.profile,
        agents_md_bytes=agents_bytes,
        orphans=tuple(orphans),
        checks=tuple(checks),
    )
