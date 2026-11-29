"""Stage 2 idempotent project generator with `pre_generate` gate and governance scaffolding."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

import yaml

from onech.aiapps.config.loader import load as load_config
from onech.aiapps.config.models import OnechConfig, PolicyConfig
from onech.aiapps.errors import ConfigError, ExitCode, OnechError
from onech.aiapps.validate.checker import MAX_AGENTS_MD_BYTES

__all__ = [
    "GENERATE_MANIFEST_SCHEMA",
    "PROTECTED_PATHS",
    "GenerateResult",
    "generate_project",
]

GENERATE_MANIFEST_SCHEMA = "onech.generate/1"
PROTECTED_PATHS: tuple[str, ...] = (
    "tests/",
    "evals/",
    "contracts/",
    "policy.yaml",
    ".github/",
)
_RESOLVED_LEAF_STATUSES: frozenset[str] = frozenset({"verified", "waived"})
_REFUSED_RUNTIME_ENV_VARS: tuple[str, ...] = (
    "AWS_EXECUTION_ENV",
    "ECS_CONTAINER_METADATA_URI",
    "ECS_CONTAINER_METADATA_URI_V4",
)


@dataclass(frozen=True)
class GenerateResult:
    """Deterministic result returned by `generate_project`."""

    schema: str
    customer: str
    region: str
    out_dir: str
    dry_run: bool
    planned_files: tuple[str, ...]
    written_files: tuple[str, ...]
    content_hash: str
    agents_md_bytes: int
    generated_at: str
    exit_code: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "customer": self.customer,
            "region": self.region,
            "out_dir": self.out_dir,
            "dry_run": self.dry_run,
            "planned_files": list(self.planned_files),
            "written_files": list(self.written_files),
            "content_hash": self.content_hash,
            "agents_md_bytes": self.agents_md_bytes,
            "generated_at": self.generated_at,
            "exit_code": self.exit_code,
        }


def _assert_not_in_runtime_context() -> None:
    """Refuse project generation inside AWS Lambda or ECS runtime containers (exit 12)."""
    for var in _REFUSED_RUNTIME_ENV_VARS:
        val = os.environ.get(var)
        if val:
            raise OnechError(
                f"Refusing to run project generation inside runtime container ({var}={val!r}).",
                code="ONECH_REFUSED_CONTEXT",
                exit_code=ExitCode.REFUSED_CONTEXT,
                remediation="Run `onech aiapps generate` from a developer workstation or CI build runner, not inside Lambda/ECS.",
                doc_path="docs/spec.md",
            )


def _load_deps_json(deps_path: Path) -> dict[str, Any]:
    if not deps_path.is_file():
        raise OnechError(
            f"Dependency graph file not found: {deps_path}",
            code="ONECH_DEPS_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation="Run `onech aiapps compose` to generate deps.json before running generate.",
            doc_path="docs/spec.md",
        )
    try:
        parsed: Any = json.loads(deps_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"Malformed JSON in {deps_path}: {exc}",
            code="ONECH_DEPS_PARSE_ERROR",
            remediation="Re-generate deps.json via `onech aiapps compose`.",
        ) from exc
    if not isinstance(parsed, dict):
        raise ConfigError(f"Expected JSON object in {deps_path}.")
    return cast(dict[str, Any], parsed)


def _enforce_pre_generate_gate(deps: dict[str, Any]) -> None:
    """Block generation (exit 11) if any `pre_generate` blocking leaf is neither verified nor waived."""
    raw_leaves = deps.get("leaves", [])
    if not isinstance(raw_leaves, list):
        raise ConfigError("deps.json field 'leaves' must be a list.")

    by_owner: dict[str, list[str]] = {}
    for item in cast(list[Any], raw_leaves):
        if not isinstance(item, dict):
            continue
        leaf = cast(dict[str, Any], item)
        if leaf.get("phase") != "pre_generate":
            continue
        if not bool(leaf.get("blocking", False)):
            continue
        status = str(leaf.get("status", "unknown"))
        if status in _RESOLVED_LEAF_STATUSES:
            continue
        owner = str(leaf.get("owner") or "unassigned")
        leaf_id = str(leaf.get("id") or "unknown_leaf")
        by_owner.setdefault(owner, []).append(f"{leaf_id} (status={status})")

    if by_owner:
        owner_summaries: list[str] = []
        for owner in sorted(by_owner.keys()):
            leaves_str = ", ".join(sorted(by_owner[owner]))
            owner_summaries.append(f"{owner}: [{leaves_str}]")
        detail = "; ".join(owner_summaries)
        raise OnechError(
            f"Unresolved pre_generate blocking leaf(s) by owner — {detail}",
            code="ONECH_GAPS_FOUND",
            exit_code=ExitCode.GAPS_FOUND,
            remediation="Verify or waive all pre_generate blocking leaves in deps.json before running generate.",
            doc_path="docs/spec.md",
        )


def _render_codeowners(codeowners_team: str = "@1cloudhub/platform-owners") -> str:
    lines = [
        "# Protected governance paths — require CODEOWNERS review (onech-aiapps).",
        *[f"/{path} {codeowners_team}" for path in PROTECTED_PATHS],
        "",
    ]
    return "\n".join(lines)


def _render_gitleaks_toml() -> str:
    return (
        'title = "onech-aiapps secret scanning rules"\n'
        "\n"
        "[extend]\n"
        "useDefault = true\n"
        "\n"
        "[allowlist]\n"
        'description = "Allowlist non-secret schema and lock metadata"\n'
        "paths = [\n"
        '  """generate-manifest\\.json$""",\n'
        "]\n"
    )


def _render_branch_protection_json(default_branch: str = "main") -> str:
    payload: dict[str, Any] = {
        "branch": default_branch,
        "required_status_checks": {
            "strict": True,
            "contexts": ["onech-aiapps-gate"],
        },
        "enforce_admins": True,
        "required_pull_request_reviews": {
            "dismiss_stale_reviews": True,
            "require_code_owner_reviews": True,
            "required_approving_review_count": 1,
        },
        "allow_force_pushes": False,
        "allow_deletions": False,
    }
    return json.dumps(payload, sort_keys=True, indent=2) + "\n"


def _render_agents_md(cfg: OnechConfig) -> str:
    recipes = ", ".join(app.recipe for app in cfg.aiapps.apps)
    content = (
        f"# AGENTS.md — {cfg.customer} (`onech-aiapps`)\n\n"
        "> Budget: keep this file <= 8192 bytes (enforced by `onech aiapps validate` and `onech aiapps gate`).\n\n"
        "## Architecture & Invariants\n"
        f"- **Customer:** `{cfg.customer}` | **Region:** `{cfg.aiapps.region}` | **Profile:** `{cfg.aiapps.profile}`\n"
        f"- **Recipes:** {recipes}\n"
        f"- **Tenancy:** `{cfg.aiapps.tenancy.mode}` (`byoa={str(cfg.aiapps.tenancy.byoa).lower()}`)\n"
        "- **Runtime:** AWS Bedrock only, ARM64 Lambda (`python3.14`), Graviton RDS PG `18.3-R2`.\n"
        "- **Ejectable:** Zero post-handover 1CloudHub registry or control-plane dependencies.\n\n"
        "## Governance\n"
        "- Protected paths (`tests/`, `evals/`, `contracts/`, `policy.yaml`, `.github/`) require CODEOWNERS approval.\n"
        "- Never commit secret values; reference AWS Secrets Manager ARNs only.\n"
        "- Run `onech aiapps validate` and `onech aiapps gate --mode pr` before opening a PR.\n"
    )
    encoded_len = len(content.encode("utf-8"))
    if encoded_len > MAX_AGENTS_MD_BYTES:
        raise OnechError(
            f"Generated AGENTS.md exceeds {MAX_AGENTS_MD_BYTES} bytes ({encoded_len} bytes).",
            code="ONECH_AGENTS_MD_BUDGET_EXCEEDED",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Reduce generated AGENTS.md content to <= 8192 bytes.",
        )
    return content


def _render_infra_app_py(cfg: OnechConfig) -> str:
    return (
        '"""AWS CDK entrypoint generated by `onech aiapps generate`."""\n\n'
        "from __future__ import annotations\n\n"
        "from pathlib import Path\n\n"
        "from onech.aiapps.config import load\n\n"
        'CONFIG_PATH = Path(__file__).resolve().parent.parent / "onech.yaml"\n\n\n'
        "def synthesize() -> str:\n"
        '    """Load validated solution configuration for CDK synthesis."""\n'
        "    cfg = load(CONFIG_PATH)\n"
        '    return f"{cfg.customer}:{cfg.aiapps.region}:{cfg.aiapps.profile}"\n\n\n'
        'if __name__ == "__main__":\n'
        f"    # Customer: {cfg.customer} | Region: {cfg.aiapps.region}\n"
        "    print(synthesize())\n"
    )


def _render_starter_golden_yaml(cfg: OnechConfig) -> str:
    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "customer": cfg.customer,
        "tier": cfg.aiapps.evals.tier if cfg.aiapps.evals is not None else "production",
        "evaluation_unit": "document",
        "languages": ["en"],
        "cases": [],
    }
    return yaml.safe_dump(payload, sort_keys=True, allow_unicode=False)


def _render_copier_answers(cfg: OnechConfig, app_recipe: str) -> str:
    payload: dict[str, Any] = {
        "_src_path": "builtin:onech-aiapps",
        "customer": cfg.customer,
        "region": cfg.aiapps.region,
        "profile": cfg.aiapps.profile,
        "recipe": app_recipe,
        "tenancy_mode": cfg.aiapps.tenancy.mode,
    }
    return yaml.safe_dump(payload, sort_keys=True, allow_unicode=False)


def _render_from_copier_template(
    template_dir: Path,
    cfg: OnechConfig,
) -> dict[str, bytes]:
    """Render a Copier template into an isolated temp directory and return `{rel_path: bytes}`."""
    try:
        copier_mod: Any = importlib.import_module("copier")
    except ModuleNotFoundError as exc:
        raise OnechError(
            "Copier template rendering requested, but `copier` is not installed in this environment.",
            code="ONECH_COPIER_NOT_INSTALLED",
            exit_code=ExitCode.INTERNAL_ERROR,
            remediation="Install the `cli` dependency group (`onech-aiapps-cli`) or omit template_dir.",
        ) from exc

    answers: dict[str, Any] = {
        "customer": cfg.customer,
        "region": cfg.aiapps.region,
        "profile": cfg.aiapps.profile,
        "account_id": cfg.account_id or "",
        "recipe": cfg.aiapps.apps[0].recipe,
        "tenancy_mode": cfg.aiapps.tenancy.mode,
    }

    rendered: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory(prefix="onech-generate-") as tmp:
        dst = Path(tmp)
        copier_mod.run_copy(
            str(template_dir),
            str(dst),
            data=answers,
            defaults=True,
            overwrite=True,
            unsafe=False,
            quiet=True,
        )
        for path in sorted(dst.rglob("*")):
            if path.is_file():
                rel = path.relative_to(dst).as_posix()
                rendered[rel] = path.read_bytes()
    return rendered


def _build_builtin_scaffold(
    cfg: OnechConfig,
    onech_bytes: bytes,
    deps_bytes: bytes,
) -> dict[str, bytes]:
    files: dict[str, bytes] = {
        "onech.yaml": onech_bytes,
        "deps.json": deps_bytes,
        "infra/app.py": _render_infra_app_py(cfg).encode("utf-8"),
        f"evals/{cfg.customer}.golden.yaml": _render_starter_golden_yaml(cfg).encode("utf-8"),
    }
    if len(cfg.aiapps.apps) == 1:
        files[".copier-answers.yml"] = _render_copier_answers(
            cfg, cfg.aiapps.apps[0].recipe
        ).encode("utf-8")
    else:
        for app in cfg.aiapps.apps:
            files[f".copier-answers.{app.recipe}.yml"] = _render_copier_answers(
                cfg, app.recipe
            ).encode("utf-8")
    return files


def _sha256_bytes(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def _compute_content_hash(file_digests: list[dict[str, Any]]) -> str:
    canonical_pairs = [(entry["path"], entry["sha256"]) for entry in file_digests]
    encoded = json.dumps(canonical_pairs, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def generate_project(
    onech_path: str | Path,
    deps_path: str | Path,
    out_dir: str | Path,
    *,
    template_dir: str | Path | None = None,
    dry_run: bool = False,
    clock: Callable[[], datetime] | None = None,
    env: str | None = None,
    policy: PolicyConfig | None = None,
    region_dir: Path | None = None,
    today: date | None = None,
    codeowners_team: str = "@1cloudhub/platform-owners",
) -> GenerateResult:
    """Generate a governed customer project repository from `onech.yaml` and `deps.json`."""
    # 1. Refuse execution inside Lambda/ECS containers (exit 12)
    _assert_not_in_runtime_context()

    # 2. Enforce `pre_generate` blocking leaf gate from deps.json (exit 11)
    deps_file = Path(deps_path)
    deps_map = _load_deps_json(deps_file)
    _enforce_pre_generate_gate(deps_map)

    # 3. Validate `onech.yaml` strictly via `onech.aiapps.config.load()`
    onech_file = Path(onech_path)
    cfg = load_config(
        onech_file,
        env=env,
        policy=policy,
        region_dir=region_dir,
        today=today,
    )

    # 4. Render Copier template (if copier.yml/copier.yaml present) or deterministic built-in scaffold
    tpl_path = Path(template_dir) if template_dir is not None else None
    has_copier_cfg = tpl_path is not None and (
        (tpl_path / "copier.yml").is_file() or (tpl_path / "copier.yaml").is_file()
    )
    if has_copier_cfg and tpl_path is not None:
        files = _render_from_copier_template(tpl_path, cfg)
    else:
        files = _build_builtin_scaffold(
            cfg,
            onech_file.read_bytes(),
            deps_file.read_bytes(),
        )

    # 5. Ensure standard governance files
    agents_md_text = _render_agents_md(cfg)
    agents_md_bytes_data = agents_md_text.encode("utf-8")
    files["CODEOWNERS"] = _render_codeowners(codeowners_team).encode("utf-8")
    files[".gitleaks.toml"] = _render_gitleaks_toml().encode("utf-8")
    files[".github/branch-protection.json"] = _render_branch_protection_json().encode("utf-8")
    files["AGENTS.md"] = agents_md_bytes_data

    # 6. Compute deterministic `content_hash` and `generate-manifest.json`
    now_dt = clock() if clock is not None else datetime.now(UTC)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=UTC)
    generated_at = now_dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    file_digests: list[dict[str, Any]] = [
        {
            "path": rel_path,
            "sha256": _sha256_bytes(files[rel_path]),
            "bytes": len(files[rel_path]),
        }
        for rel_path in sorted(files.keys())
        if rel_path != "generate-manifest.json"
    ]
    content_hash = _compute_content_hash(file_digests)

    manifest_payload: dict[str, Any] = {
        "schema": GENERATE_MANIFEST_SCHEMA,
        "customer": cfg.customer,
        "region": cfg.aiapps.region,
        "profile": cfg.aiapps.profile,
        "generated_at": generated_at,
        "content_hash": content_hash,
        "files": file_digests,
    }
    files["generate-manifest.json"] = (
        json.dumps(manifest_payload, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")

    planned_files = tuple(sorted(files.keys()))
    out_path = Path(out_dir)

    # 7. Write files unless `--dry-run`
    written_files: tuple[str, ...]
    if dry_run:
        written_files = ()
    else:
        for rel_path in planned_files:
            target = out_path / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(files[rel_path])
        written_files = planned_files

    return GenerateResult(
        schema=GENERATE_MANIFEST_SCHEMA,
        customer=cfg.customer,
        region=cfg.aiapps.region,
        out_dir=out_path.as_posix(),
        dry_run=dry_run,
        planned_files=planned_files,
        written_files=written_files,
        content_hash=content_hash,
        agents_md_bytes=len(agents_md_bytes_data),
        generated_at=generated_at,
        exit_code=int(ExitCode.OK),
    )
