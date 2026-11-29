"""Thin Typer CLI shell for `onech aiapps` (lazy imports to keep --help < 100 ms)."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from onech.aiapps.errors import ConfigError, ExitCode, OnechError

__all__ = [
    "build_app",
    "entry_point",
    "run_with_error_handling",
]

_FAST_HELP_TEXT = """Usage: onech aiapps [COMMAND]

1CloudHub AI apps SDK CLI.

Commands:
  discover   Discover Stage 0 environment facts into environment.yaml
  compose    Compose Stage 1 artifacts (onech.yaml, deps.json, bom.json, gaps.yaml, composition.md)
  deps       Inspect, graph, trace, or waive requirement dependency leaves
  validate   Validate onech.yaml, AGENTS.md budget, and deps.json orphans
  preflight  Run Stage 3 read-only preflight checks against target environment
  generate   Generate a governed customer project from onech.yaml and deps.json
  eject      Detach Copier coupling and assert zero 1CloudHub lock-in
  gate       Run composable offline PR/deploy/nightly quality gates
  pricing    Sync and inspect regional AWS pricing snapshots
  ui         Run the local-only SA Blueprint UI bridge (loopback only)
  mcp        Inspect and invoke bounded read-only MCP tools
  ontology   Validate and drift-check tenant-scoped ontology definitions
  feedback   Emit compliance-safe evals cadence reports
  schema     Print a canonical contracts/v1 JSON Schema
  describe   Emit machine-readable CLI command & capability metadata
"""


@dataclass
class _CliState:
    output: str | None = None
    json_flag: bool = False
    non_interactive: bool = False


def _parse_clock(raw: str | None) -> Callable[[], datetime] | None:
    if raw is None:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ConfigError(
            f"Invalid --clock ISO-8601 timestamp {raw!r}.",
            code="ONECH_CLOCK_INVALID",
            remediation="Pass an ISO-8601 UTC timestamp such as 2026-11-29T00:00:00Z.",
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    fixed = parsed.astimezone(UTC)
    return lambda: fixed


def _default_contracts_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "contracts" / "v1"
        if candidate.is_dir():
            return candidate
    return Path.cwd() / "contracts" / "v1"


def _effective_output_mode(
    state: _CliState,
    output: str | None,
    json_flag: bool,
) -> str:
    from onech.aiapps_cli.output import resolve_output_mode

    chosen_output = output if output is not None else state.output
    chosen_json = json_flag or state.json_flag
    return resolve_output_mode(chosen_output, chosen_json)


def run_with_error_handling(
    *,
    command: str,
    output_mode: str,
    fn: Callable[[], tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]],
) -> int:
    """Execute a CLI action and emit canonical output / exit code for all 15 `ExitCode` values."""
    from onech.aiapps_cli.output import emit_error, emit_result

    try:
        exit_code, data, err, human_text = fn()
        if err is not None:
            emit_error(command=command, error=err, output_mode=output_mode, data=data)
            return int(exit_code)
        emit_result(
            command=command,
            exit_code=exit_code,
            data=data,
            output_mode=output_mode,
            human_text=human_text,
        )
        return int(exit_code)
    except OnechError as exc:
        emit_error(command=command, error=exc, output_mode=output_mode)
        return int(exc.exit_code)
    except KeyboardInterrupt:
        interrupted = OnechError(
            "Operation interrupted by user (SIGINT).",
            code="ONECH_INTERRUPTED",
            exit_code=ExitCode.INTERRUPTED,
            remediation="Re-run the command when ready.",
        )
        emit_error(command=command, error=interrupted, output_mode=output_mode)
        return int(ExitCode.INTERRUPTED)
    except Exception as exc:
        internal = OnechError(
            f"Unexpected internal error: {exc}",
            code="ONECH_INTERNAL_ERROR",
            exit_code=ExitCode.INTERNAL_ERROR,
            remediation="Inspect stderr diagnostics and report this issue.",
        )
        emit_error(command=command, error=internal, output_mode=output_mode)
        return int(ExitCode.INTERNAL_ERROR)


def build_app() -> Any:
    """Build and return the Typer application tree (`onech aiapps ...`)."""
    import typer

    app = typer.Typer(
        name="onech",
        help="1CloudHub AI apps SDK CLI.",
        no_args_is_help=True,
        add_completion=False,
    )
    aiapps_app = typer.Typer(
        name="aiapps",
        help="Stage 0-4 SDK workflow commands.",
        no_args_is_help=True,
        add_completion=False,
    )
    deps_app = typer.Typer(
        name="deps",
        help="Inspect, graph, trace, or waive requirement dependency leaves.",
        no_args_is_help=True,
        add_completion=False,
    )
    pricing_app = typer.Typer(
        name="pricing",
        help="Sync and inspect regional AWS pricing snapshots.",
        no_args_is_help=True,
        add_completion=False,
    )
    mcp_app = typer.Typer(
        name="mcp",
        help="Inspect and invoke bounded read-only MCP tools.",
        no_args_is_help=True,
        add_completion=False,
    )
    ontology_app = typer.Typer(
        name="ontology",
        help="Validate and drift-check tenant-scoped ontology definitions.",
        no_args_is_help=True,
        add_completion=False,
    )
    feedback_app = typer.Typer(
        name="feedback",
        help="Emit compliance-safe evals cadence reports.",
        no_args_is_help=True,
        add_completion=False,
    )

    state = _CliState()

    opt_output_cb = typer.Option(
        None, "--output", help="Output format: human or json (defaults to json on non-TTY)."
    )
    opt_output = typer.Option(None, "--output", help="Output format: human or json.")
    opt_json = typer.Option(False, "--json", help="Alias for --output json.")
    opt_non_interactive = typer.Option(False, "--non-interactive", help="Never prompt for input.")
    opt_dry_run = typer.Option(False, "--dry-run", help="Compute without writing files.")
    opt_clock = typer.Option(
        None, "--clock", help="Fixed ISO-8601 UTC timestamp for deterministic output."
    )
    opt_from_file = typer.Option(
        None, "--from-file", help="Path to scan JSON or questionnaire YAML."
    )
    opt_out_file = typer.Option(None, "--out", help="Destination path for environment.yaml.")
    opt_inputs_dir = typer.Option(
        ...,
        "--inputs",
        help="Directory containing requirements.yaml, environment.yaml, policy.yaml, customer.json.",
    )
    opt_out_dir = typer.Option(..., "--out", help="Output directory for Stage 1 artifacts.")
    opt_deps_default = typer.Option(Path("deps.json"), "--deps", help="Path to deps.json.")
    opt_deps_optional = typer.Option(None, "--deps", help="Optional path to deps.json.")
    opt_fmt = typer.Option("json", "--format", help="Graph format: json or mermaid.")
    opt_why = typer.Option(None, "--why", help="Trace provenance for a leaf ID.")
    arg_leaf_id = typer.Argument(..., help="Leaf ID to waive.")
    opt_by = typer.Option(..., "--by", help="Approver name/email.")
    opt_reason = typer.Option(..., "--reason", help="Justification for waiver.")
    opt_config = typer.Option(Path("onech.yaml"), "--config", help="Path to onech.yaml.")
    opt_agents_md = typer.Option(None, "--agents-md", help="Optional path to AGENTS.md.")
    opt_env = typer.Option(None, "--env", help="Optional environment overlay name.")
    opt_env_file = typer.Option(
        None, "--env-file", help="Optional path to Stage 0 environment.yaml."
    )
    opt_preflight_mode = typer.Option("deploy", "--mode", help="Preflight mode: strict or deploy.")
    opt_allow_stale_pricing = typer.Option(
        False,
        "--allow-stale-pricing",
        help="Permit stale (>30d) pricing snapshot as a warning during emergency deploy.",
    )
    opt_generate_out = typer.Option(
        ..., "--out", help="Output directory for generated project repository."
    )
    opt_template_dir = typer.Option(
        None,
        "--template",
        help="Optional Copier recipe template directory (e.g. recipes/doc-ai-erp).",
    )
    opt_project_dir = typer.Option(
        Path("."), "--dir", help="Target project or repository directory."
    )
    opt_registry_url = typer.Option(
        None, "--registry", help="Replacement package registry URL for internal mirror rewrites."
    )
    opt_force = typer.Option(
        False, "--force", help="Override dirty git working tree refusal during eject."
    )
    opt_gate_mode = typer.Option("pr", "--mode", help="Quality gate mode: pr, deploy, or nightly.")
    opt_region = typer.Option(
        "ap-southeast-1", "--region", help="Target AWS region for pricing snapshot sync."
    )
    opt_strict_pricing = typer.Option(
        False, "--strict", help="Fail with exit 10 if the pricing snapshot is older than 30 days."
    )
    opt_ui_host = typer.Option(
        "127.0.0.1", "--host", help="Loopback bind address (127.0.0.1, localhost, or ::1)."
    )
    opt_ui_port = typer.Option(4173, "--port", help="Local TCP port for the Blueprint UI bridge.")
    opt_ui_dist = typer.Option(
        Path("apps/blueprint/dist"),
        "--dist",
        help="Path to the built static Blueprint dist directory.",
    )
    opt_ui_check = typer.Option(
        False,
        "--check",
        help="Validate loopback/runtime guards and dist/index.html without starting the server.",
    )
    arg_schema_name = typer.Argument(..., help="Schema name (e.g. onech, deps, cli-envelope).")
    arg_mcp_tool_name = typer.Argument(..., help="Registered MCP tool name to invoke.")
    opt_mcp_args = typer.Option(
        None,
        "--args",
        help='JSON object string of tool arguments (e.g. \'{"mode": "pr"}\').',
    )
    arg_ontology_path = typer.Argument(..., help="Path to ontology YAML or JSON file.")
    opt_lock_hash = typer.Option(
        None,
        "--lock-hash",
        help="Expected sha256:<hex> schema hash to verify against ontology drift.",
    )
    opt_policy_file = typer.Option(
        None,
        "--policy",
        help="Optional path to policy.yaml for Bedrock model residency validation.",
    )
    opt_candidate_models = typer.Option(
        None,
        "--model",
        help="Candidate Bedrock model ID to validate against residency policy (repeatable).",
    )
    opt_tenant_id = typer.Option(
        "default",
        "--tenant",
        help="Tenant identifier for the cadence report.",
    )
    opt_feedback_region = typer.Option(
        "ap-southeast-1",
        "--region",
        help="Target AWS region for residency validation.",
    )

    @aiapps_app.callback()
    def aiapps_callback(
        output: str | None = opt_output_cb,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        state.output = output
        state.json_flag = json_flag
        state.non_interactive = non_interactive

    @aiapps_app.command("discover")
    def discover_cmd(
        from_file: Path | None = opt_from_file,
        out: Path | None = opt_out_file,
        dry_run: bool = opt_dry_run,
        clock: str | None = opt_clock,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.discover import discover_environment, write_environment

            env_data = discover_environment(
                from_file=from_file,
                clock=_parse_clock(clock),
            )
            written: list[str] = []
            if out is not None and not dry_run:
                write_environment(env_data, out)
                written.append(out.as_posix())
            payload: dict[str, Any] = {
                "dry_run": dry_run,
                "environment": env_data,
                "written_files": written,
            }
            return (ExitCode.OK, payload, None, None)

        code = run_with_error_handling(
            command="onech aiapps discover",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @aiapps_app.command("compose")
    def compose_cmd(
        inputs: Path = opt_inputs_dir,
        out: Path = opt_out_dir,
        dry_run: bool = opt_dry_run,
        clock: str | None = opt_clock,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.compose import compose_from_dir

            result = compose_from_dir(
                inputs,
                out,
                dry_run=dry_run,
                clock=_parse_clock(clock),
            )
            payload: dict[str, Any] = {
                "dry_run": dry_run,
                "compose_hash": result.content_hash,
                "written_files": list(result.written_files),
                "blocking_count": (
                    int(result.gaps["blocking_count"]) if result.gaps is not None else 0
                ),
            }
            if result.conflict_error is not None:
                return (
                    result.exit_code,
                    payload,
                    result.conflict_error,
                    result.composition_md,
                )
            return (result.exit_code, payload, None, result.composition_md)

        code = run_with_error_handling(
            command="onech aiapps compose",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    def _load_deps_json(deps_path: Path) -> dict[str, Any]:
        if not deps_path.is_file():
            raise OnechError(
                f"Dependency graph file not found: {deps_path}",
                code="ONECH_DEPS_NOT_FOUND",
                exit_code=ExitCode.NOT_FOUND,
                remediation="Pass --deps <path> or run `onech aiapps compose` first.",
            )
        try:
            loaded: Any = json.loads(deps_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigError(
                f"Malformed JSON in {deps_path}: {exc}",
                code="ONECH_DEPS_PARSE_ERROR",
            ) from exc
        if not isinstance(loaded, dict):
            raise ConfigError(f"Expected JSON object in {deps_path}.")
        return cast(dict[str, Any], loaded)

    @deps_app.command("status")
    def deps_status_cmd(
        deps: Path = opt_deps_default,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.deps import deps_status

            graph = _load_deps_json(deps)
            summary = deps_status(graph)
            return (ExitCode.OK, summary, None, None)

        code = run_with_error_handling(
            command="onech aiapps deps status",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @deps_app.command("next")
    def deps_next_cmd(
        deps: Path = opt_deps_default,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.deps import deps_next

            graph = _load_deps_json(deps)
            items = deps_next(graph)
            return (
                ExitCode.OK,
                {"blocking_count": len(items), "next_leaves": items},
                None,
                None,
            )

        code = run_with_error_handling(
            command="onech aiapps deps next",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @deps_app.command("graph")
    def deps_graph_cmd(
        deps: Path = opt_deps_default,
        fmt: str = opt_fmt,
        why: str | None = opt_why,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.deps import deps_to_mermaid, why_leaf

            graph = _load_deps_json(deps)
            if why is not None:
                trace = why_leaf(graph, why)
                return (ExitCode.OK, trace, None, None)
            if fmt == "mermaid":
                mermaid = deps_to_mermaid(graph)
                return (ExitCode.OK, {"format": "mermaid", "mermaid": mermaid}, None, mermaid)
            if fmt == "json":
                return (ExitCode.OK, graph, None, None)
            raise ConfigError(
                f"Unsupported --format {fmt!r}.",
                code="ONECH_GRAPH_FORMAT_INVALID",
                valid_values=["json", "mermaid"],
                remediation="Pass --format json or --format mermaid.",
            )

        code = run_with_error_handling(
            command="onech aiapps deps graph",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @deps_app.command("waive")
    def deps_waive_cmd(
        leaf_id: str = arg_leaf_id,
        by: str = opt_by,
        reason: str = opt_reason,
        deps: Path = opt_deps_default,
        dry_run: bool = opt_dry_run,
        clock: str | None = opt_clock,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.deps import waive_leaf

            graph = _load_deps_json(deps)
            clock_fn = _parse_clock(clock)
            now = clock_fn() if clock_fn is not None else None
            updated = waive_leaf(graph, leaf_id, by=by, reason=reason, now=now)
            written: list[str] = []
            if not dry_run:
                deps.write_text(
                    json.dumps(updated, indent=2, sort_keys=True) + "\n", encoding="utf-8"
                )
                written.append(deps.as_posix())
            return (
                ExitCode.OK,
                {
                    "dry_run": dry_run,
                    "leaf_id": leaf_id,
                    "content_hash": updated["content_hash"],
                    "written_files": written,
                },
                None,
                None,
            )

        code = run_with_error_handling(
            command="onech aiapps deps waive",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @aiapps_app.command("validate")
    def validate_cmd(
        config: Path = opt_config,
        deps: Path | None = opt_deps_optional,
        agents_md: Path | None = opt_agents_md,
        env: str | None = opt_env,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.validate import validate_solution

            report = validate_solution(
                config,
                deps_path=deps,
                agents_md_path=agents_md,
                env=env,
            )
            return (ExitCode.OK, report.to_dict(), None, None)

        code = run_with_error_handling(
            command="onech aiapps validate",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @aiapps_app.command("preflight")
    def preflight_cmd(
        config: Path = opt_config,
        env_file: Path | None = opt_env_file,
        preflight_mode: str = opt_preflight_mode,
        allow_stale_pricing: bool = opt_allow_stale_pricing,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.preflight import PreflightMode, StaticPreflightProbe, run_preflight

            if preflight_mode not in {"strict", "deploy"}:
                raise ConfigError(
                    f"Unsupported preflight --mode {preflight_mode!r}.",
                    code="ONECH_PREFLIGHT_MODE_INVALID",
                    valid_values=["deploy", "strict"],
                    remediation="Pass --mode deploy or --mode strict.",
                )

            report = run_preflight(
                config,
                StaticPreflightProbe(),
                environment=env_file,
                mode=cast(PreflightMode, preflight_mode),
                allow_stale_pricing=allow_stale_pricing,
            )
            if not report.passed:
                failed = [c.check_id for c in report.checks if c.status == "fail"]
                err = OnechError(
                    f"Preflight failed ({len(failed)} check(s)): {', '.join(failed)}.",
                    code="ONECH_PREFLIGHT_FAILED",
                    exit_code=ExitCode(report.exit_code),
                    remediation="Resolve failing preflight checks and re-run `onech aiapps preflight`.",
                    doc_path="docs/spec.md",
                )
                return (ExitCode(report.exit_code), report.to_dict(), err, None)
            return (ExitCode.OK, report.to_dict(), None, None)

        code = run_with_error_handling(
            command="onech aiapps preflight",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @aiapps_app.command("generate")
    def generate_cmd(
        config: Path = opt_config,
        deps: Path = opt_deps_default,
        out: Path = opt_generate_out,
        template: Path | None = opt_template_dir,
        dry_run: bool = opt_dry_run,
        clock: str | None = opt_clock,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.generate import generate_project

            result = generate_project(
                config,
                deps,
                out,
                template_dir=template,
                dry_run=dry_run,
                clock=_parse_clock(clock),
            )
            return (ExitCode.OK, result.to_dict(), None, None)

        code = run_with_error_handling(
            command="onech aiapps generate",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @aiapps_app.command("eject")
    def eject_cmd(
        project_dir: Path = opt_project_dir,
        dry_run: bool = opt_dry_run,
        registry: str | None = opt_registry_url,
        force: bool = opt_force,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.eject import eject_project

            report = eject_project(
                project_dir,
                dry_run=dry_run,
                registry_url=registry,
                force=force,
            )
            return (ExitCode.OK, report.to_dict(), None, None)

        code = run_with_error_handling(
            command="onech aiapps eject",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @aiapps_app.command("gate")
    def gate_cmd(
        gate_mode: str = opt_gate_mode,
        project_dir: Path = opt_project_dir,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.gate import GateMode, run_gate

            report = run_gate(project_dir, mode=cast(GateMode, gate_mode))
            if not report.passed:
                failed = [c.check_id for c in report.checks if c.status == "fail"]
                err = OnechError(
                    f"Quality gate failed ({len(failed)} check(s)): {', '.join(failed)}.",
                    code="ONECH_GATE_FAILED",
                    exit_code=ExitCode(report.exit_code),
                    remediation="Resolve failing gate checks before merging or deploying.",
                    doc_path="docs/spec.md",
                )
                return (ExitCode(report.exit_code), report.to_dict(), err, None)
            return (ExitCode.OK, report.to_dict(), None, None)

        code = run_with_error_handling(
            command="onech aiapps gate",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @pricing_app.command("sync")
    def pricing_sync_cmd(
        region: str = opt_region,
        strict: bool = opt_strict_pricing,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.compose.pricing import resolve_pricing

            res = resolve_pricing(region, strict=strict)
            payload: dict[str, Any] = {
                "region": res.region,
                "pricing_source": res.pricing_source,
                "captured_at": res.captured_at,
                "pricing_hash": res.pricing_hash,
                "age_days": res.age_days,
                "stale_warning": res.stale_warning,
                "model_count": len(res.models_per_1m_tokens_usd),
                "service_count": len(res.services_monthly_usd),
            }
            return (ExitCode.OK, payload, None, None)

        code = run_with_error_handling(
            command="onech aiapps pricing sync",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @aiapps_app.command("ui")
    def ui_cmd(
        host: str = opt_ui_host,
        port: int = opt_ui_port,
        dist: Path = opt_ui_dist,
        check: bool = opt_ui_check,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            import threading

            from onech.aiapps_cli.ui_bridge import check_ui_bridge, start_ui_server

            if check:
                info = check_ui_bridge(dist, host=host, port=port)
                human = (
                    f"onech Blueprint local bridge ready ({info['host']}:{info['port']}) "
                    f"-> {info['dist_dir']}"
                )
                return (ExitCode.OK, info, None, human)

            server, url = start_ui_server(dist, host=host, port=port)
            sys.stderr.write(f"onech Blueprint local bridge listening on {url} (Ctrl-C to stop)\n")
            sys.stderr.flush()
            try:
                threading.Event().wait()
            finally:
                server.shutdown()
                server.server_close()
            return (ExitCode.OK, {"url": url, "mode": "local_bridge"}, None, None)

        code = run_with_error_handling(
            command="onech aiapps ui",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @aiapps_app.command("schema")
    def schema_cmd(
        name: str = arg_schema_name,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            contracts_dir = _default_contracts_dir()
            filename = name if name.endswith(".schema.json") else f"{name}.schema.json"
            schema_path = contracts_dir / filename
            if not schema_path.is_file():
                available = sorted(
                    p.name.removesuffix(".schema.json") for p in contracts_dir.glob("*.schema.json")
                )
                raise OnechError(
                    f"Schema {name!r} not found in contracts/v1/.",
                    code="ONECH_SCHEMA_NOT_FOUND",
                    exit_code=ExitCode.NOT_FOUND,
                    valid_values=available,
                    remediation="Pass a valid schema name from contracts/v1/.",
                )
            schema_doc = cast(dict[str, Any], json.loads(schema_path.read_text(encoding="utf-8")))
            return (ExitCode.OK, {"name": filename, "schema": schema_doc}, None, None)

        code = run_with_error_handling(
            command="onech aiapps schema",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @aiapps_app.command("describe")
    def describe_cmd(
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.deps.catalog import CAPABILITY_CATALOG
            from onech.aiapps_cli import __version__

            contracts_dir = _default_contracts_dir()
            schemas = sorted(
                p.name.removesuffix(".schema.json") for p in contracts_dir.glob("*.schema.json")
            )
            data: dict[str, Any] = {
                "cli_version": __version__,
                "commands": [
                    "onech aiapps discover",
                    "onech aiapps compose",
                    "onech aiapps deps status",
                    "onech aiapps deps next",
                    "onech aiapps deps graph",
                    "onech aiapps deps waive",
                    "onech aiapps validate",
                    "onech aiapps preflight",
                    "onech aiapps generate",
                    "onech aiapps eject",
                    "onech aiapps gate",
                    "onech aiapps pricing sync",
                    "onech aiapps ui",
                    "onech aiapps mcp list-tools",
                    "onech aiapps mcp call",
                    "onech aiapps ontology check",
                    "onech aiapps feedback cadence",
                    "onech aiapps schema",
                    "onech aiapps describe",
                ],
                "capabilities": sorted(CAPABILITY_CATALOG.keys()),
                "schemas": schemas,
                "exit_codes": {code.name: int(code) for code in ExitCode},
            }
            return (ExitCode.OK, data, None, None)

        code = run_with_error_handling(
            command="onech aiapps describe",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @mcp_app.command("list-tools")
    def mcp_list_tools_cmd(
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.mcp.harness import McpHarness

            harness = McpHarness()
            tools = harness.list_tools()
            lines = [f"{t['name']}: {t['description']}" for t in tools]
            return (
                ExitCode.OK,
                {"count": len(tools), "tools": tools},
                None,
                "\n".join(lines),
            )

        code = run_with_error_handling(
            command="onech aiapps mcp list-tools",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @mcp_app.command("call")
    def mcp_call_cmd(
        tool_name: str = arg_mcp_tool_name,
        args: str | None = opt_mcp_args,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.mcp.harness import McpHarness

            parsed_args: dict[str, Any] = {}
            if args is not None:
                try:
                    loaded: Any = json.loads(args)
                except json.JSONDecodeError as exc:
                    raise ConfigError(
                        f"Malformed JSON in --args: {exc}",
                        code="ONECH_MCP_ARGS_INVALID",
                        remediation='Pass a valid JSON object string to --args (e.g. \'{"mode": "pr"}\').',
                    ) from exc
                if not isinstance(loaded, dict):
                    raise ConfigError(
                        "MCP --args value must decode to a JSON object.",
                        code="ONECH_MCP_ARGS_INVALID",
                        remediation='Pass a JSON object string to --args (e.g. \'{"mode": "pr"}\').',
                    )
                parsed_args = cast(dict[str, Any], loaded)

            harness = McpHarness()
            result = harness.call_tool(tool_name, parsed_args)
            if not result.ok:
                err_info = result.error or {}
                raw_valid = err_info.get("valid_values")
                valid_values = (
                    [str(v) for v in cast(list[Any], raw_valid)]
                    if isinstance(raw_valid, list)
                    else None
                )
                err = OnechError(
                    str(err_info.get("cause", f"MCP tool {tool_name!r} failed.")),
                    code=str(err_info.get("code", "ONECH_MCP_CALL_FAILED")),
                    exit_code=ExitCode(result.exit_code),
                    valid_values=valid_values,
                    remediation=str(
                        err_info.get(
                            "remediation",
                            "Run `onech aiapps mcp list-tools` to inspect registered tools.",
                        )
                    ),
                )
                return (ExitCode(result.exit_code), result.data, err, None)
            return (ExitCode.OK, result.data, None, None)

        code = run_with_error_handling(
            command="onech aiapps mcp call",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @ontology_app.command("check")
    def ontology_check_cmd(
        path: Path = arg_ontology_path,
        lock_hash: str | None = opt_lock_hash,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            from onech.aiapps.ontology.store import OntologyStore

            store = OntologyStore.load(path)
            drift_checked = lock_hash is not None
            if lock_hash is not None:
                store.verify_drift(lock_hash)

            doc = store.document
            payload: dict[str, Any] = {
                "path": path.as_posix(),
                "namespace": doc.namespace,
                "version": doc.version,
                "schema_hash": store.schema_hash,
                "term_count": len(doc.terms),
                "metric_count": len(doc.metrics),
                "drift_checked": drift_checked,
                "drift_ok": True,
            }
            human = (
                f"Ontology {doc.namespace} v{doc.version}: "
                f"{len(doc.terms)} term(s), {len(doc.metrics)} metric(s), "
                f"schema_hash={store.schema_hash}"
                + (" (lock hash verified)" if drift_checked else "")
            )
            return (ExitCode.OK, payload, None, human)

        code = run_with_error_handling(
            command="onech aiapps ontology check",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    @feedback_app.command("cadence")
    def feedback_cadence_cmd(
        policy: Path | None = opt_policy_file,
        model: list[str] | None = opt_candidate_models,
        tenant: str = opt_tenant_id,
        region: str = opt_feedback_region,
        output: str | None = opt_output,
        json_flag: bool = opt_json,
        non_interactive: bool = opt_non_interactive,
    ) -> None:
        _ = non_interactive
        mode = _effective_output_mode(state, output, json_flag)

        def _run() -> tuple[ExitCode, dict[str, Any] | None, OnechError | None, str | None]:
            import yaml
            from pydantic import ValidationError

            from onech.aiapps.config.models import PolicyConfig
            from onech.aiapps.feedback.loop import FeedbackLoop

            if policy is not None:
                if not policy.is_file():
                    raise OnechError(
                        f"Policy file not found: {policy}",
                        code="ONECH_POLICY_NOT_FOUND",
                        exit_code=ExitCode.NOT_FOUND,
                        remediation="Pass a valid --policy path to policy.yaml.",
                    )
                try:
                    raw_policy: Any = yaml.safe_load(policy.read_text(encoding="utf-8"))
                except yaml.YAMLError as exc:
                    raise ConfigError(
                        f"Malformed YAML in {policy}: {exc}",
                        code="ONECH_POLICY_PARSE_ERROR",
                        remediation="Fix YAML syntax errors in policy.yaml.",
                    ) from exc
                if not isinstance(raw_policy, dict):
                    raise ConfigError(
                        f"Expected top-level YAML mapping in {policy}.",
                        code="ONECH_POLICY_INVALID",
                        remediation="Define policy fields as a YAML mapping.",
                    )
                try:
                    policy_cfg = PolicyConfig.model_validate(raw_policy)
                except ValidationError as exc:
                    raise ConfigError(
                        f"Invalid policy.yaml: {exc.error_count()} error(s) — {exc.errors()[0]['msg']}",
                        code="ONECH_POLICY_INVALID",
                        remediation="Ensure policy.yaml conforms to contracts/v1/policy.schema.json.",
                    ) from exc
            else:
                policy_cfg = PolicyConfig()

            loop = FeedbackLoop()
            report = loop.cadence_report(
                tenant,
                policy=policy_cfg,
                region=region,
                candidate_models=tuple(model or ()),
            )
            payload = report.model_dump(mode="json")
            human = (
                f"Cadence report (tenant={report.tenant_id}, region={report.region}, "
                f"residency={report.data_residency}): {report.total_events} event(s), "
                f"{len(report.approved_models)} approved model(s), "
                f"{len(report.rejected_models)} rejected model(s)."
            )
            return (ExitCode.OK, payload, None, human)

        code = run_with_error_handling(
            command="onech aiapps feedback cadence",
            output_mode=mode,
            fn=_run,
        )
        raise typer.Exit(code=code)

    aiapps_app.add_typer(deps_app, name="deps")
    aiapps_app.add_typer(pricing_app, name="pricing")
    aiapps_app.add_typer(mcp_app, name="mcp")
    aiapps_app.add_typer(ontology_app, name="ontology")
    aiapps_app.add_typer(feedback_app, name="feedback")
    app.add_typer(aiapps_app, name="aiapps")
    return app


def _wants_json(args: list[str]) -> bool:
    if "--json" in args:
        return True
    for idx, arg in enumerate(args):
        if arg == "--output" and idx + 1 < len(args):
            return args[idx + 1].strip().lower() == "json"
        if arg.startswith("--output="):
            return arg.split("=", 1)[1].strip().lower() == "json"
    return not sys.stdout.isatty()


def entry_point(argv: list[str] | None = None) -> None:
    """Invoke the `onech` CLI without eagerly importing heavy runtime dependencies."""
    args = sys.argv[1:] if argv is None else list(argv)

    # Fast-path --help / --version before importing typer/click (< 100 ms target).
    if not args or args in (["-h"], ["--help"], ["aiapps", "-h"], ["aiapps", "--help"]):
        sys.stdout.write(_FAST_HELP_TEXT)
        return
    if args[0] == "--version":
        from onech.aiapps_cli import __version__

        sys.stdout.write(f"onech-aiapps-cli {__version__}\n")
        return

    import typer

    app = build_app()
    try:
        rv = app(args=args, standalone_mode=False)
        if isinstance(rv, int) and rv != 0:
            raise SystemExit(rv)
    except typer.Exit as exc:
        if exc.exit_code != 0:
            raise SystemExit(exc.exit_code) from None
    except typer.Abort:
        from onech.aiapps_cli.output import emit_error

        err = OnechError(
            "Operation aborted.",
            code="ONECH_INTERRUPTED",
            exit_code=ExitCode.INTERRUPTED,
            remediation="Re-run the command when ready.",
        )
        mode = "json" if _wants_json(args) else "human"
        emit_error(command="onech aiapps", error=err, output_mode=mode)
        raise SystemExit(int(ExitCode.INTERRUPTED)) from None
    except SystemExit as exc:
        if exc.code == 2:
            raise SystemExit(int(ExitCode.USAGE)) from None
        raise
    except Exception as exc:
        exit_code_attr = getattr(exc, "exit_code", None)
        format_msg = getattr(exc, "format_message", None)
        if exit_code_attr == 2 and callable(format_msg):
            from onech.aiapps_cli.output import emit_error

            err = ConfigError(
                str(format_msg()),
                code="ONECH_CLI_USAGE",
                remediation="Run `onech aiapps --help` to inspect valid commands and flags.",
            )
            mode = "json" if _wants_json(args) else "human"
            emit_error(command="onech aiapps", error=err, output_mode=mode)
            raise SystemExit(int(ExitCode.USAGE)) from None
        if isinstance(exit_code_attr, int) and exit_code_attr != 0:
            raise SystemExit(exit_code_attr) from None
        raise
