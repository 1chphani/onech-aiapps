"""L3 CLI tests for `onech aiapps ui` local-only SA Blueprint bridge."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from typer.testing import CliRunner

from onech.aiapps.errors import ExitCode
from onech.aiapps_cli import __version__
from onech.aiapps_cli.main import build_app
from onech.aiapps_cli.ui_bridge import start_ui_server


def _envelope_validator(repo_root: Path) -> Draft202012Validator:
    contracts_dir = repo_root / "contracts/v1"
    resources: list[tuple[str, Resource[Any]]] = []
    for schema_path in sorted(contracts_dir.glob("*.schema.json")):
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        res = Resource.from_contents(schema)
        resources.append((schema["$id"], res))
        resources.append((schema_path.name, res))
    reg = Registry().with_resources(resources)
    envelope_schema = json.loads(
        (contracts_dir / "cli-envelope.schema.json").read_text(encoding="utf-8")
    )
    return Draft202012Validator(envelope_schema, registry=reg)


def _make_dist(tmp_path: Path) -> Path:
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body><h1>onech Blueprint</h1></body></html>\n",
        encoding="utf-8",
    )
    (tmp_path / "outside.txt").write_text("do-not-serve\n", encoding="utf-8")
    return dist_dir


def _valid_onech_payload() -> dict[str, Any]:
    return {
        "customer": "acme-sg",
        "aiapps": {
            "profile": "standard",
            "region": "ap-southeast-1",
            "hardened": False,
            "apps": [{"recipe": "doc-ai-erp", "review": "required"}],
            "llm": {
                "models": {
                    "chat": {"id": "anthropic.claude-sonnet-5"},
                }
            },
        },
    }


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_ui_non_loopback_host_exits_10(
    repo_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    dist_dir = _make_dist(tmp_path)
    validator = _envelope_validator(repo_root)
    runner = CliRunner()
    app = build_app()

    res = runner.invoke(
        app,
        ["aiapps", "ui", "--host", "0.0.0.0", "--dist", str(dist_dir), "--check", "--json"],
    )
    assert res.exit_code == int(ExitCode.POLICY_CONFLICT)
    envelope = json.loads(res.stdout)
    validator.validate(envelope)
    assert envelope["ok"] is False
    assert envelope["exit_code"] == 10
    assert envelope["error"]["code"] == "ONECH_UI_NON_LOOPBACK_FORBIDDEN"


def test_ui_aws_execution_env_exits_12(
    repo_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AWS_EXECUTION_ENV", "AWS_Lambda_python3.14")
    dist_dir = _make_dist(tmp_path)
    validator = _envelope_validator(repo_root)
    runner = CliRunner()
    app = build_app()

    res = runner.invoke(
        app,
        ["aiapps", "ui", "--dist", str(dist_dir), "--check", "--json"],
    )
    assert res.exit_code == int(ExitCode.REFUSED_CONTEXT)
    envelope = json.loads(res.stdout)
    validator.validate(envelope)
    assert envelope["ok"] is False
    assert envelope["exit_code"] == 12
    assert envelope["error"]["code"] == "ONECH_REFUSED_CONTEXT"


def test_ui_live_local_server_health_validate_and_static(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    dist_dir = _make_dist(tmp_path)

    server, url = start_ui_server(dist_dir, host="127.0.0.1", port=0)
    try:
        # 1. GET /api/health
        status, health = _http_json(f"{url}/api/health")
        assert status == 200
        assert health == {"ok": True, "mode": "local_bridge", "version": __version__}

        # 2. POST /api/validate (valid config -> 200)
        status, valid_resp = _http_json(
            f"{url}/api/validate",
            method="POST",
            payload=_valid_onech_payload(),
        )
        assert status == 200
        assert valid_resp["ok"] is True
        assert valid_resp["profile"] == "standard"

        # 3. POST /api/validate (invalid schema -> 400 structured OnechError)
        status, invalid_resp = _http_json(
            f"{url}/api/validate",
            method="POST",
            payload={"schema_version": 1},
        )
        assert status == 400
        assert invalid_resp["code"] == "ONECH_CONFIG_INVALID"
        assert invalid_resp["exit_code"] == int(ExitCode.USAGE)

        # 4. POST /api/validate (policy conflict -> 409 structured OnechError)
        conflict_payload = _valid_onech_payload()
        conflict_payload["aiapps"]["hardened"] = True
        status, conflict_resp = _http_json(
            f"{url}/api/validate",
            method="POST",
            payload=conflict_payload,
        )
        assert status == 409
        assert conflict_resp["exit_code"] == int(ExitCode.POLICY_CONFLICT)

        # 5. GET / serves static index.html
        with urllib.request.urlopen(f"{url}/", timeout=5) as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "onech Blueprint" in html

        # 6. Path traversal blocked with 403
        status, traversal_resp = _http_json(f"{url}/%2e%2e/outside.txt")
        assert status == 403
        assert traversal_resp["code"] == "ONECH_UI_PATH_TRAVERSAL"
    finally:
        server.shutdown()
        server.server_close()


def test_ui_check_cli_emits_valid_envelope_and_exits_0(
    repo_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    dist_dir = _make_dist(tmp_path)
    validator = _envelope_validator(repo_root)
    runner = CliRunner()
    app = build_app()

    res = runner.invoke(
        app,
        ["aiapps", "ui", "--dist", str(dist_dir), "--check", "--json"],
    )
    assert res.exit_code == int(ExitCode.OK), res.stdout
    envelope = json.loads(res.stdout)
    validator.validate(envelope)
    assert envelope["command"] == "onech aiapps ui"
    assert envelope["ok"] is True
    assert envelope["exit_code"] == 0
    assert envelope["data"]["mode"] == "local_bridge"
    assert envelope["data"]["ready"] is True

    desc = runner.invoke(app, ["aiapps", "describe", "--json"])
    assert desc.exit_code == 0
    desc_env = json.loads(desc.stdout)
    assert "onech aiapps ui" in desc_env["data"]["commands"]
