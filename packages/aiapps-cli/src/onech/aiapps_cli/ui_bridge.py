"""Local-only stdlib HTTP bridge for `onech aiapps ui` (Solutions Architect local runner)."""

from __future__ import annotations

import json
import mimetypes
import os
import socket
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import unquote, urlsplit

from onech.aiapps.config import validate_config
from onech.aiapps.errors import ConfigError, ExitCode, OnechError, PolicyViolationError
from onech.aiapps_cli import __version__

__all__ = [
    "LOOPBACK_HOSTS",
    "MAX_REQUEST_BODY_BYTES",
    "assert_local_runtime_context",
    "assert_loopback_host",
    "check_ui_bridge",
    "start_ui_server",
]

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_REQUEST_BODY_BYTES: int = 1_048_576
_CLOUD_RUNTIME_ENV_VARS: tuple[str, ...] = (
    "AWS_EXECUTION_ENV",
    "ECS_CONTAINER_METADATA_URI",
    "ECS_CONTAINER_METADATA_URI_V4",
    "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
)


def assert_loopback_host(host: str) -> str:
    """Enforce loopback-only binding for the local SA UI bridge."""
    normalized = host.strip().lower()
    if normalized not in LOOPBACK_HOSTS:
        raise PolicyViolationError(
            f"Refusing to bind `onech aiapps ui` to non-loopback host {host!r}.",
            code="ONECH_UI_NON_LOOPBACK_FORBIDDEN",
            valid_values=sorted(LOOPBACK_HOSTS),
            remediation="Use a loopback host (--host 127.0.0.1, localhost, or ::1).",
            doc_path="docs/spec.md",
        )
    return normalized


def assert_local_runtime_context() -> None:
    """Refuse execution inside AWS Lambda or ECS cloud runtime environments."""
    for env_var in _CLOUD_RUNTIME_ENV_VARS:
        value = os.environ.get(env_var, "").strip()
        if value:
            raise OnechError(
                f"`onech aiapps ui` is a local-only SA bridge and cannot run in cloud runtime ({env_var}={value!r}).",
                code="ONECH_REFUSED_CONTEXT",
                exit_code=ExitCode.REFUSED_CONTEXT,
                remediation="Run `onech aiapps ui` on a local developer or Solutions Architect workstation.",
                doc_path="docs/spec.md",
            )


def _validate_dist_dir(dist_dir: Path) -> tuple[Path, Path]:
    resolved_dist = dist_dir.resolve()
    index_html = resolved_dist / "index.html"
    if not resolved_dist.is_dir() or not index_html.is_file():
        raise OnechError(
            f"Static Blueprint bundle not found at {resolved_dist} (missing index.html).",
            code="ONECH_UI_DIST_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            remediation="Build the static Blueprint UI (`pnpm --dir apps/blueprint run build`) or pass --dist <dir>.",
            doc_path="docs/ux-spec.md",
        )
    return resolved_dist, index_html


def check_ui_bridge(
    dist_dir: str | Path,
    *,
    host: str = "127.0.0.1",
    port: int = 4173,
) -> dict[str, Any]:
    """Validate runtime context, loopback host guard, port range, and static dist directory."""
    assert_local_runtime_context()
    normalized_host = assert_loopback_host(host)
    if port < 0 or port > 65535:
        raise ConfigError(
            f"Invalid --port {port}; expected an integer between 0 and 65535.",
            code="ONECH_UI_PORT_INVALID",
            remediation="Pass a valid TCP port (e.g. --port 4173).",
        )
    resolved_dist, index_html = _validate_dist_dir(Path(dist_dir))
    return {
        "mode": "local_bridge",
        "host": normalized_host,
        "port": port,
        "dist_dir": resolved_dist.as_posix(),
        "index_html": index_html.as_posix(),
        "version": __version__,
        "ready": True,
    }


class _IPv6ThreadingHTTPServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6


def _make_handler(dist_root: Path) -> type[BaseHTTPRequestHandler]:
    class _UiBridgeHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            _ = (format, args)

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any]:
            raw_len = self.headers.get("Content-Length", "0").strip()
            try:
                content_length = int(raw_len)
            except ValueError as exc:
                raise ConfigError(
                    f"Invalid Content-Length header: {raw_len!r}.",
                    code="ONECH_UI_INVALID_CONTENT_LENGTH",
                    remediation="Send a valid JSON payload with numeric Content-Length.",
                ) from exc
            if content_length < 0 or content_length > MAX_REQUEST_BODY_BYTES:
                raise ConfigError(
                    f"Request body size {content_length} exceeds allowed limit ({MAX_REQUEST_BODY_BYTES} bytes).",
                    code="ONECH_UI_BODY_TOO_LARGE",
                    http_status=int(HTTPStatus.REQUEST_ENTITY_TOO_LARGE),
                    remediation="Reduce request payload size below 1 MiB.",
                )
            raw_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            try:
                decoded: Any = json.loads(raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ConfigError(
                    f"Malformed JSON request body: {exc}",
                    code="ONECH_UI_INVALID_JSON",
                    remediation="Send a valid UTF-8 JSON object representing onech.yaml.",
                ) from exc
            if not isinstance(decoded, dict):
                raise ConfigError(
                    "Expected a JSON object body for configuration validation.",
                    code="ONECH_UI_INVALID_JSON",
                    remediation="Send a JSON object matching contracts/v1/onech.schema.json.",
                )
            return cast(dict[str, Any], decoded)

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/api/health":
                self._send_json(
                    int(HTTPStatus.OK),
                    {
                        "ok": True,
                        "mode": "local_bridge",
                        "version": __version__,
                    },
                )
                return

            if path.startswith("/api/"):
                err = OnechError(
                    f"Unknown API endpoint: {path}",
                    code="ONECH_UI_ENDPOINT_NOT_FOUND",
                    exit_code=ExitCode.NOT_FOUND,
                    remediation="Use GET /api/health or POST /api/validate.",
                )
                self._send_json(int(HTTPStatus.NOT_FOUND), err.to_dict())
                return

            self._serve_static(path)

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            if path != "/api/validate":
                err = OnechError(
                    f"Unknown API endpoint: {path}",
                    code="ONECH_UI_ENDPOINT_NOT_FOUND",
                    exit_code=ExitCode.NOT_FOUND,
                    remediation="Use POST /api/validate.",
                )
                self._send_json(int(HTTPStatus.NOT_FOUND), err.to_dict())
                return

            try:
                payload = self._read_json_body()
                cfg = validate_config(payload)
            except OnechError as exc:
                status = (
                    exc.http_status if exc.http_status is not None else int(HTTPStatus.BAD_REQUEST)
                )
                self._send_json(status, exc.to_dict())
                return

            self._send_json(
                int(HTTPStatus.OK),
                {
                    "ok": True,
                    "profile": cfg.aiapps.profile,
                    "region": cfg.aiapps.region,
                },
            )

        def _serve_static(self, raw_url_path: str) -> None:
            decoded_path = unquote(raw_url_path)
            if "\x00" in decoded_path:
                err = PolicyViolationError(
                    "Null byte detected in static asset path.",
                    code="ONECH_UI_PATH_TRAVERSAL",
                    http_status=int(HTTPStatus.FORBIDDEN),
                    remediation="Request assets strictly within the Blueprint dist directory.",
                )
                self._send_json(int(HTTPStatus.FORBIDDEN), err.to_dict())
                return

            parts = [part for part in decoded_path.split("/") if part]
            if any(part == ".." for part in parts):
                err = PolicyViolationError(
                    f"Path traversal attempt blocked: {raw_url_path!r}.",
                    code="ONECH_UI_PATH_TRAVERSAL",
                    http_status=int(HTTPStatus.FORBIDDEN),
                    remediation="Request assets strictly within the Blueprint dist directory.",
                )
                self._send_json(int(HTTPStatus.FORBIDDEN), err.to_dict())
                return

            rel = "/".join(parts) if parts else "index.html"
            candidate = (dist_root / rel).resolve()
            if not candidate.is_relative_to(dist_root):
                err = PolicyViolationError(
                    f"Resolved path escapes dist directory: {raw_url_path!r}.",
                    code="ONECH_UI_PATH_TRAVERSAL",
                    http_status=int(HTTPStatus.FORBIDDEN),
                    remediation="Request assets strictly within the Blueprint dist directory.",
                )
                self._send_json(int(HTTPStatus.FORBIDDEN), err.to_dict())
                return

            if candidate.is_dir():
                candidate = (candidate / "index.html").resolve()
                if not candidate.is_relative_to(dist_root):
                    err = PolicyViolationError(
                        "Directory index escapes dist directory.",
                        code="ONECH_UI_PATH_TRAVERSAL",
                        http_status=int(HTTPStatus.FORBIDDEN),
                        remediation="Request assets strictly within the Blueprint dist directory.",
                    )
                    self._send_json(int(HTTPStatus.FORBIDDEN), err.to_dict())
                    return

            if not candidate.is_file():
                err = OnechError(
                    f"Static asset not found: {raw_url_path}",
                    code="ONECH_UI_ASSET_NOT_FOUND",
                    exit_code=ExitCode.NOT_FOUND,
                    remediation="Verify the Blueprint dist bundle was built completely.",
                )
                self._send_json(int(HTTPStatus.NOT_FOUND), err.to_dict())
                return

            mime_type, _ = mimetypes.guess_type(candidate.name)
            content_type = mime_type or "application/octet-stream"
            if content_type.startswith("text/") or content_type in {
                "application/javascript",
                "application/json",
                "image/svg+xml",
            }:
                content_type = f"{content_type}; charset=utf-8"

            self._send_bytes(int(HTTPStatus.OK), content_type, candidate.read_bytes())

    return _UiBridgeHandler


def start_ui_server(
    dist_dir: str | Path,
    *,
    host: str = "127.0.0.1",
    port: int = 4173,
) -> tuple[ThreadingHTTPServer, str]:
    """Start the local-only Blueprint UI bridge server in a daemon thread and return `(server, url)`."""
    info = check_ui_bridge(dist_dir, host=host, port=port)
    normalized_host = str(info["host"])
    dist_root = Path(str(info["dist_dir"]))

    handler_cls = _make_handler(dist_root)
    server_cls = _IPv6ThreadingHTTPServer if normalized_host == "::1" else ThreadingHTTPServer
    server = server_cls((normalized_host, port), handler_cls)
    server.daemon_threads = True

    bound_port = int(server.server_address[1])
    url_host = f"[{normalized_host}]" if normalized_host == "::1" else normalized_host
    url = f"http://{url_host}:{bound_port}"

    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.05},
        name="onech-ui-bridge",
        daemon=True,
    )
    thread.start()
    return server, url
