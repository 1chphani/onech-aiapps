"""L3 CLI tests for `discover`, `deps`, `validate`, `schema`, and `describe`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from typer.testing import CliRunner

from onech.aiapps.errors import ExitCode
from onech.aiapps_cli.main import build_app

FIXED_TS = "2026-11-29T12:00:00Z"


def _compose_fixture(tmp_path: Path, *, include_repo: bool = False) -> tuple[Path, Path]:
    inputs_dir = tmp_path / "inputs"
    out_dir = tmp_path / "out"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    req: dict[str, Any] = {
        "apps": [{"recipe": "doc-ai-erp", "review": "required"}],
        "languages": ["en"],
        "profile": "standard",
    }
    if include_repo:
        req["repo"] = {
            "provider": "github",
            "url": "https://github.com/acme-sg/doc-ai-erp",
            "owner": "acme-sg",
            "visibility": "private",
            "default_branch": "main",
        }
    env = {
        "region": "ap-southeast-1",
        "aws_account_id": "123456789012",
        "discovery_method": "questionnaire",
        "network": {
            "vpc_id": "vpc-0123456789abcdef0",
            "private_subnet_ids": ["subnet-0aaa1111"],
            "egress": "nat",
        },
        "_source": {"region": "questionnaire", "aws_account_id": "questionnaire"},
    }
    policy = {"data_residency": "region_only", "sector": "general"}
    customer = {
        "customer_id": "acme-sg",
        "name": "Acme Pte Ltd",
        "aws_account_id": "123456789012",
        "region": "ap-southeast-1",
    }
    (inputs_dir / "requirements.yaml").write_text(yaml.safe_dump(req), encoding="utf-8")
    (inputs_dir / "environment.yaml").write_text(yaml.safe_dump(env), encoding="utf-8")
    (inputs_dir / "policy.yaml").write_text(yaml.safe_dump(policy), encoding="utf-8")
    (inputs_dir / "customer.json").write_text(json.dumps(customer), encoding="utf-8")

    runner = CliRunner()
    app = build_app()
    runner.invoke(
        app,
        [
            "aiapps",
            "compose",
            "--inputs",
            str(inputs_dir),
            "--out",
            str(out_dir),
            "--clock",
            FIXED_TS,
            "--json",
        ],
    )
    return inputs_dir, out_dir


def test_discover_from_file_never_assumes_network_and_honors_dry_run(tmp_path: Path) -> None:
    questionnaire = tmp_path / "q.yaml"
    questionnaire.write_text(
        yaml.safe_dump(
            {
                "region": "ap-southeast-1",
                "aws_account_id": "123456789012",
            }
        ),
        encoding="utf-8",
    )
    out_file = tmp_path / "environment.yaml"
    runner = CliRunner()
    app = build_app()

    # --dry-run writes zero files
    dry = runner.invoke(
        app,
        [
            "aiapps",
            "discover",
            "--from-file",
            str(questionnaire),
            "--out",
            str(out_file),
            "--dry-run",
            "--clock",
            FIXED_TS,
            "--json",
        ],
    )
    assert dry.exit_code == 0
    assert not out_file.exists()

    # Live write emits environment.yaml without defaulted network and with _source provenance
    res = runner.invoke(
        app,
        [
            "aiapps",
            "discover",
            "--from-file",
            str(questionnaire),
            "--out",
            str(out_file),
            "--clock",
            FIXED_TS,
            "--json",
        ],
    )
    assert res.exit_code == 0
    assert out_file.is_file()
    written = yaml.safe_load(out_file.read_text(encoding="utf-8"))
    assert "network" not in written
    assert written["_source"]["region"] == "questionnaire"
    assert written["_source"]["aws_account_id"] == "questionnaire"


def test_deps_status_next_graph_why_and_waive(tmp_path: Path) -> None:
    _, out_dir = _compose_fixture(tmp_path, include_repo=False)
    deps_path = out_dir / "deps.json"
    runner = CliRunner()
    app = build_app()

    # status
    st_res = runner.invoke(app, ["aiapps", "deps", "status", "--deps", str(deps_path), "--json"])
    assert st_res.exit_code == 0
    st_data = json.loads(st_res.stdout)["data"]
    assert st_data["blocking_count"] == 1
    assert "leaf.repo.target" in st_data["blocking_leaves"]

    # next
    nx_res = runner.invoke(app, ["aiapps", "deps", "next", "--deps", str(deps_path), "--json"])
    assert nx_res.exit_code == 0
    nx_data = json.loads(nx_res.stdout)["data"]
    assert nx_data["next_leaves"][0]["id"] == "leaf.repo.target"

    # graph --format mermaid
    mm_res = runner.invoke(
        app,
        ["aiapps", "deps", "graph", "--deps", str(deps_path), "--format", "mermaid", "--json"],
    )
    assert mm_res.exit_code == 0
    assert "flowchart LR" in json.loads(mm_res.stdout)["data"]["mermaid"]

    # graph --why
    why_res = runner.invoke(
        app,
        [
            "aiapps",
            "deps",
            "graph",
            "--deps",
            str(deps_path),
            "--why",
            "leaf.repo.target",
            "--json",
        ],
    )
    assert why_res.exit_code == 0
    why_data = json.loads(why_res.stdout)["data"]
    assert "core.repo" in why_data["capabilities"]
    assert "req.app.doc-ai-erp" in why_data["requirements"]

    # waive protected residency/security leaf -> exit 10
    bad_waive = runner.invoke(
        app,
        [
            "aiapps",
            "deps",
            "waive",
            "leaf.network.egress",
            "--by",
            "alice",
            "--reason",
            "skip",
            "--deps",
            str(deps_path),
            "--json",
        ],
    )
    assert bad_waive.exit_code == int(ExitCode.POLICY_CONFLICT)

    # waive non-protected leaf (--dry-run first, then write)
    ok_dry = runner.invoke(
        app,
        [
            "aiapps",
            "deps",
            "waive",
            "leaf.repo.target",
            "--by",
            "alice",
            "--reason",
            "Repo provisioned next week",
            "--deps",
            str(deps_path),
            "--dry-run",
            "--clock",
            FIXED_TS,
            "--json",
        ],
    )
    assert ok_dry.exit_code == 0
    assert json.loads(ok_dry.stdout)["data"]["written_files"] == []

    ok_waive = runner.invoke(
        app,
        [
            "aiapps",
            "deps",
            "waive",
            "leaf.repo.target",
            "--by",
            "alice",
            "--reason",
            "Repo provisioned next week",
            "--deps",
            str(deps_path),
            "--clock",
            FIXED_TS,
            "--json",
        ],
    )
    assert ok_waive.exit_code == 0
    updated_graph = json.loads(deps_path.read_text(encoding="utf-8"))
    leaf = next(lf for lf in updated_graph["leaves"] if lf["id"] == "leaf.repo.target")
    assert leaf["status"] == "waived"
    assert leaf["blocking"] is False


def test_validate_agents_md_budget_and_orphan_detection(tmp_path: Path) -> None:
    _, out_dir = _compose_fixture(tmp_path, include_repo=True)
    cfg_path = out_dir / "onech.yaml"
    deps_path = out_dir / "deps.json"
    runner = CliRunner()
    app = build_app()

    # Clean config + deps passes
    ok_res = runner.invoke(
        app,
        ["aiapps", "validate", "--config", str(cfg_path), "--deps", str(deps_path), "--json"],
    )
    assert ok_res.exit_code == 0
    assert json.loads(ok_res.stdout)["data"]["valid"] is True

    # AGENTS.md > 8192 bytes fails with exit 10
    big_agents = out_dir / "AGENTS.md"
    big_agents.write_text("x" * 9000, encoding="utf-8")
    bad_agents = runner.invoke(
        app,
        [
            "aiapps",
            "validate",
            "--config",
            str(cfg_path),
            "--deps",
            str(deps_path),
            "--agents-md",
            str(big_agents),
            "--json",
        ],
    )
    assert bad_agents.exit_code == int(ExitCode.POLICY_CONFLICT)
    assert json.loads(bad_agents.stdout)["error"]["code"] == "ONECH_AGENTS_MD_BUDGET_EXCEEDED"
    big_agents.unlink()

    # Orphan `sap:` section fails with exit 10
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    raw["aiapps"]["sap"] = {"kind": "s4_odata", "write_mode": "prefill"}
    cfg_path.write_text(yaml.safe_dump(raw, sort_keys=True), encoding="utf-8")

    orphan_res = runner.invoke(
        app,
        ["aiapps", "validate", "--config", str(cfg_path), "--deps", str(deps_path), "--json"],
    )
    assert orphan_res.exit_code == int(ExitCode.POLICY_CONFLICT)
    assert json.loads(orphan_res.stdout)["error"]["code"] == "ONECH_ORPHAN_CONFIG"


def test_schema_and_describe_commands() -> None:
    runner = CliRunner()
    app = build_app()

    sch_res = runner.invoke(app, ["aiapps", "schema", "onech", "--json"])
    assert sch_res.exit_code == 0
    sch_env = json.loads(sch_res.stdout)
    assert sch_env["data"]["name"] == "onech.schema.json"
    assert sch_env["data"]["schema"]["title"] == "OnechConfig"

    missing_sch = runner.invoke(app, ["aiapps", "schema", "nonexistent", "--json"])
    assert missing_sch.exit_code == int(ExitCode.NOT_FOUND)

    desc_res = runner.invoke(app, ["aiapps", "describe", "--json"])
    assert desc_res.exit_code == 0
    desc_data = json.loads(desc_res.stdout)["data"]
    assert "onech aiapps compose" in desc_data["commands"]
    assert "core.sap" in desc_data["capabilities"]
    assert len(desc_data["exit_codes"]) == 15
