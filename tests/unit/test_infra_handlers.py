"""Unit tests for fail-closed AppStack Lambda handlers (`chat_stream` and `api_handler`)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from onech.aiapps.auth import Principal
from onech.aiapps.errors import AuthError
from onech.aiapps.handlers.api_handler import handler as api_handler
from onech.aiapps.handlers.chat_stream import handler as chat_stream_handler


def test_chat_stream_denies_missing_token_with_401_and_no_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unauthenticated callers to /stream/* MUST receive 401 without touching Bedrock."""
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-southeast-1_testPool")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-1")

    resp = chat_stream_handler({"headers": {}, "body": json.dumps({"prompt": "hi"})})
    assert resp["statusCode"] == 401
    assert resp["headers"]["content-type"] == "application/problem+json"
    body = json.loads(resp["body"])
    assert body["code"] == "ONECH_AUTH_MISSING_TOKEN"
    assert "Traceback" not in resp["body"]


def test_chat_stream_denies_invalid_jwt_with_401(monkeypatch: pytest.MonkeyPatch) -> None:
    """Invalid JWTs are rejected fail-closed with 401."""
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-southeast-1_testPool")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "test-client-id")

    def _reject(*_args: Any, **_kwargs: Any) -> Principal:
        raise AuthError("Invalid signature", code="ONECH_AUTH_INVALID", http_status=401)

    resp = chat_stream_handler(
        {"headers": {"Authorization": "Bearer forged.jwt.token"}, "body": "{}"},
        jwt_verifier=_reject,
    )
    assert resp["statusCode"] == 401
    body = json.loads(resp["body"])
    assert body["code"] == "ONECH_AUTH_INVALID"


def test_chat_stream_allows_verified_jwt_and_blocks_cross_region_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verified Cognito JWT succeeds for in-region models and rejects global.* models."""
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-southeast-1_testPool")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-1")

    def _accept(*_args: Any, **_kwargs: Any) -> Principal:
        return Principal(
            user_id="user-1",
            tenant_id="tenant-sg-01",
            roles=("operator",),
            email="ops@acme.sg",
            auth_source="cognito_native",
        )

    ok_resp = chat_stream_handler(
        {
            "headers": {"authorization": "Bearer valid.jwt"},
            "body": json.dumps({"model_id": "anthropic.claude-sonnet-5"}),
        },
        jwt_verifier=_accept,
    )
    assert ok_resp["statusCode"] == 200
    assert json.loads(ok_resp["body"])["tenant_id"] == "tenant-sg-01"

    bad_resp = chat_stream_handler(
        {
            "headers": {"authorization": "Bearer valid.jwt"},
            "body": json.dumps({"model_id": "global.anthropic.claude-sonnet-5"}),
        },
        jwt_verifier=_accept,
    )
    assert bad_resp["statusCode"] == 400
    assert json.loads(bad_resp["body"])["code"] == "ONECH_RESIDENCY_VIOLATION"


def test_api_handler_fails_closed_without_jwt_claims_and_serves_routes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """API Lambda rejects unauthenticated invocations and serves /api/health and /api/me."""
    monkeypatch.setenv("DEPLOY_ENV", "dev")
    monkeypatch.setenv(
        "DB_SECRET_ARN", "arn:aws:secretsmanager:ap-southeast-1:123456789012:secret:db"
    )  # pragma: allowlist secret

    unauth = api_handler({"rawPath": "/api/health"})
    assert unauth["statusCode"] == 401

    authed_event = {
        "rawPath": "/api/health",
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": {
                        "sub": "sub-123",
                        "email": "alice@acme.sg",
                        "custom:tenant_id": "tenant-sg-01",
                    }
                }
            }
        },
    }
    health = api_handler(authed_event)
    assert health["statusCode"] == 200
    assert json.loads(health["body"])["db_secret_configured"] is True

    me = api_handler({**authed_event, "rawPath": "/api/me"})
    assert me["statusCode"] == 200
    assert json.loads(me["body"])["tenant_id"] == "tenant-sg-01"
