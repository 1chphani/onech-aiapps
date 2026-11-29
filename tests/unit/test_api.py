"""Unit tests for `onech.aiapps.api` (`M3-API`): resolver, RBAC, RFC 7807, and pagination."""

from __future__ import annotations

import json
import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from onech.aiapps.api import (
    MAX_PAGE_LIMIT,
    PROBLEM_CONTENT_TYPE,
    app,
    current_request_id,
    current_user,
    paginate,
    require_role,
)
from onech.aiapps.auth import JwtVerifier
from onech.aiapps.config.models import AuthConfig
from onech.aiapps.errors import ConfigError, PolicyViolationError, QuotaExceededError

ISSUER = "https://cognito-idp.ap-southeast-1.amazonaws.com/ap-southeast-1_ApiTest"


class _StaticJwks:
    def __init__(self, jwk: dict[str, Any]) -> None:
        self._doc = {"keys": [jwk]}

    def get_jwks(self, issuer: str, *, force_refresh: bool = False) -> dict[str, Any]:
        return self._doc


@pytest.fixture(scope="module")
def signing_material() -> tuple[rsa.RSAPrivateKey, dict[str, Any]]:
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(priv.public_key()))
    jwk["kid"] = "api-kid-1"
    jwk["use"] = "sig"
    jwk["alg"] = "RS256"
    return priv, jwk


def _make_token(
    priv: rsa.RSAPrivateKey,
    *,
    sub: str = "user-1",
    roles: list[str] | None = None,
) -> str:
    payload: dict[str, Any] = {
        "sub": sub,
        "iss": ISSUER,
        "token_use": "access",
        "exp": int(time.time()) + 300,
    }
    if roles is not None:
        payload["roles"] = roles
    return jwt.encode(payload, priv, algorithm="RS256", headers={"kid": "api-kid-1"})


def _apigw_event(
    path: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "resource": path,
        "path": path,
        "httpMethod": method,
        "headers": headers or {},
        "queryStringParameters": None,
        "pathParameters": None,
        "body": None,
        "isBase64Encoded": False,
        "requestContext": {
            "requestId": "apigw-req-1",
            "stage": "dev",
            "httpMethod": method,
            "path": path,
        },
    }


def _build_api(jwk: dict[str, Any]) -> Any:
    auth_cfg = AuthConfig(mode="cognito_native")
    verifier = JwtVerifier(auth_cfg, issuer=ISSUER, jwks_provider=_StaticJwks(jwk))
    api = app(auth_cfg, verifier=verifier, public_paths=["/health"])

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "request_id": current_request_id()}

    @api.get("/me")
    @require_role("reviewer", "admin")
    def me() -> dict[str, Any]:
        principal = current_user()
        return {"user_id": principal.user_id, "roles": list(principal.roles)}

    @api.get("/conflict")
    def conflict() -> dict[str, Any]:
        raise PolicyViolationError("Duplicate document submission.", code="ONECH_DUPLICATE_DOC")

    @api.get("/quota")
    def quota() -> dict[str, Any]:
        raise QuotaExceededError("Monthly tenant token budget exceeded.")

    @api.get("/boom")
    def boom() -> dict[str, Any]:
        msg = "secret-dsn=postgres://admin:supersecret@db.internal/prod"  # pragma: allowlist secret
        raise RuntimeError(msg)

    return api


def test_authorized_request_echoes_request_id(
    signing_material: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    priv, jwk = signing_material
    api = _build_api(jwk)
    token = _make_token(priv, sub="alice", roles=["reviewer"])

    resp = api.resolve(
        _apigw_event(
            "/me",
            headers={
                "Authorization": f"Bearer {token}",
                "x-request-id": "req-corr-42",
            },
        ),
        {},
    )
    assert resp["statusCode"] == 200
    assert resp["headers"]["x-request-id"] == "req-corr-42"
    body = json.loads(resp["body"])
    assert body == {"user_id": "alice", "roles": ["reviewer"]}


def test_missing_or_unmatched_role_returns_403_problem_json(
    signing_material: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    priv, jwk = signing_material
    api = _build_api(jwk)

    # Token with missing role_claim -> empty roles -> fail closed 403
    token_no_roles = _make_token(priv, sub="bob", roles=None)
    resp = api.resolve(
        _apigw_event(
            "/me",
            headers={"Authorization": f"Bearer {token_no_roles}", "x-request-id": "req-403"},
        ),
        {},
    )
    assert resp["statusCode"] == 403
    assert resp["headers"]["x-request-id"] == "req-403"
    assert PROBLEM_CONTENT_TYPE in resp["headers"]["Content-Type"]
    problem = json.loads(resp["body"])
    assert problem["status"] == 403
    assert problem["code"] == "ONECH_AUTH_FORBIDDEN"
    assert problem["request_id"] == "req-403"


def test_invalid_or_missing_token_returns_401_problem_json(
    signing_material: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    _, jwk = signing_material
    api = _build_api(jwk)

    resp_missing = api.resolve(_apigw_event("/me", headers={"x-request-id": "req-401a"}), {})
    assert resp_missing["statusCode"] == 401
    assert resp_missing["headers"]["x-request-id"] == "req-401a"
    assert resp_missing["headers"]["Content-Type"] == PROBLEM_CONTENT_TYPE
    assert json.loads(resp_missing["body"])["code"] == "ONECH_AUTH_HEADER_MISSING"

    resp_bad = api.resolve(
        _apigw_event(
            "/me",
            headers={"Authorization": "Bearer not.a.jwt", "x-request-id": "req-401b"},
        ),
        {},
    )
    assert resp_bad["statusCode"] == 401
    assert resp_bad["headers"]["x-request-id"] == "req-401b"
    assert json.loads(resp_bad["body"])["status"] == 401


def test_onech_error_and_unexpected_error_to_rfc7807_without_stack_trace(
    signing_material: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    priv, jwk = signing_material
    api = _build_api(jwk)
    token = _make_token(priv, roles=["admin"])

    resp_conflict = api.resolve(
        _apigw_event(
            "/conflict",
            headers={"Authorization": f"Bearer {token}", "x-request-id": "req-409"},
        ),
        {},
    )
    assert resp_conflict["statusCode"] == 409
    assert PROBLEM_CONTENT_TYPE in resp_conflict["headers"]["Content-Type"]
    body_409 = json.loads(resp_conflict["body"])
    assert body_409["code"] == "ONECH_DUPLICATE_DOC"
    assert body_409["request_id"] == "req-409"
    assert "Traceback" not in resp_conflict["body"]

    resp_quota = api.resolve(
        _apigw_event(
            "/quota",
            headers={"Authorization": f"Bearer {token}", "x-request-id": "req-429"},
        ),
        {},
    )
    assert resp_quota["statusCode"] == 429
    assert json.loads(resp_quota["body"])["code"] == "ONECH_QUOTA_EXCEEDED"

    resp_boom = api.resolve(
        _apigw_event(
            "/boom",
            headers={"Authorization": f"Bearer {token}", "x-request-id": "req-500"},
        ),
        {},
    )
    assert resp_boom["statusCode"] == 500
    assert "supersecret" not in resp_boom["body"]
    assert "Traceback" not in resp_boom["body"]
    assert json.loads(resp_boom["body"])["detail"] == "An internal error occurred."


def test_paginate_edge_cases() -> None:
    empty = paginate([])
    assert empty.items == ()
    assert empty.next_cursor is None
    assert empty.total == 0

    items = list(range(1, 8))
    p1 = paginate(items, limit=3)
    assert p1.items == (1, 2, 3)
    assert p1.next_cursor is not None

    p2 = paginate(items, limit=3, cursor=p1.next_cursor)
    assert p2.items == (4, 5, 6)
    assert p2.next_cursor is not None

    p3 = paginate(items, limit=3, cursor=p2.next_cursor)
    assert p3.items == (7,)
    assert p3.next_cursor is None

    capped = paginate(list(range(300)), limit=999)
    assert capped.limit == MAX_PAGE_LIMIT
    assert len(capped.items) == MAX_PAGE_LIMIT

    with pytest.raises(ConfigError) as exc_cursor:
        paginate(items, cursor="!!!not-valid-base64!!!")
    assert exc_cursor.value.http_status == 400

    with pytest.raises(ConfigError) as exc_limit:
        paginate(items, limit=0)
    assert exc_limit.value.http_status == 400
