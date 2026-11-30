"""Fail-closed authenticated streaming chat Lambda handler (`onech.aiapps.handlers.chat_stream`).

Invoked via CloudFront OAC -> Lambda Function URL (`AWS_IAM`, `RESPONSE_STREAM`, outside VPC).
Because CloudFront OAC authenticates CloudFront-to-Lambda (not the end user), this handler
MUST verify the end user's Cognito JWT (`Authorization: Bearer <jwt>`) on every request
before invoking Amazon Bedrock, and must NEVER leak raw exceptions or stack traces.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from typing import Any, cast

from onech.aiapps.auth import JwtVerifier, Principal
from onech.aiapps.config import AuthConfig
from onech.aiapps.errors import AuthError, OnechError

_RESTRICTED_GEO_PREFIXES: tuple[str, ...] = ("global.", "us.", "eu.", "apac.", "jp.", "au.")
_DEFAULT_MODEL_ID = "anthropic.claude-sonnet-5"
_VERIFIER_CACHE: dict[tuple[str, str], JwtVerifier] = {}


def _default_verify_token(token: str, *, issuer: str, client_id: str) -> Principal:
    cache_key = (issuer, client_id)
    verifier = _VERIFIER_CACHE.get(cache_key)
    if verifier is None:
        verifier = JwtVerifier(
            AuthConfig(mode="cognito_native"),
            issuer=issuer,
            client_id=client_id,
        )
        _VERIFIER_CACHE[cache_key] = verifier
    return verifier.verify(token)


def _rfc7807_response(
    status: int,
    title: str,
    detail: str,
    *,
    code: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "type": "about:blank",
        "title": title,
        "status": status,
        "detail": detail,
    }
    if code:
        body["code"] = code
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/problem+json",
            "cache-control": "no-store",
        },
        "body": json.dumps(body, sort_keys=True),
    }


def _extract_bearer_token(headers: Mapping[str, Any] | None) -> str | None:
    if not headers:
        return None
    for key, value in headers.items():
        if str(key).lower() == "authorization" and isinstance(value, str):
            parts = value.strip().split(" ", 1)
            if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
                return parts[1].strip()
    return None


def _authenticate_request(
    event: Mapping[str, Any],
    *,
    verifier: Callable[..., Principal] = _default_verify_token,
) -> Principal:
    user_pool_id = os.getenv("COGNITO_USER_POOL_ID", "").strip()
    client_id = os.getenv("COGNITO_CLIENT_ID", "").strip()
    region = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "ap-southeast-1")).strip()

    if not user_pool_id or not client_id:
        raise AuthError(
            "Authentication is not configured on this endpoint.",
            code="ONECH_AUTH_MISCONFIGURED",
            http_status=401,
        )

    raw_headers = event.get("headers")
    headers: Mapping[str, Any] | None = (
        cast(Mapping[str, Any], raw_headers) if isinstance(raw_headers, Mapping) else None
    )
    token = _extract_bearer_token(headers)
    if token is None:
        raise AuthError(
            "Missing or malformed Authorization Bearer token.",
            code="ONECH_AUTH_MISSING_TOKEN",
            http_status=401,
        )

    issuer = f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}"
    return verifier(token, issuer=issuer, client_id=client_id)


def handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    jwt_verifier: Callable[..., Principal] = _default_verify_token,
) -> dict[str, Any]:
    """Fail-closed Cognito-authenticated handler for `/stream/*`."""
    _ = context
    try:
        principal = _authenticate_request(event, verifier=jwt_verifier)
    except OnechError as exc:
        status = exc.http_status if exc.http_status is not None else 401
        return _rfc7807_response(
            status,
            "Unauthorized" if status == 401 else "Forbidden",
            "Authentication required.",
            code=exc.code,
        )
    except Exception:
        return _rfc7807_response(
            401,
            "Unauthorized",
            "Authentication required.",
            code="ONECH_AUTH_FAILED",
        )

    try:
        raw_body = event.get("body") or "{}"
        parsed: Any = json.loads(raw_body) if isinstance(raw_body, str) else raw_body
        if not isinstance(parsed, Mapping):
            return _rfc7807_response(400, "Bad Request", "Request body must be a JSON object.")
        payload = cast(Mapping[str, Any], parsed)

        model_id = str(payload.get("model_id", _DEFAULT_MODEL_ID)).strip()
        model_lower = model_id.lower()
        if (
            not model_lower
            or any(model_lower.startswith(p) for p in _RESTRICTED_GEO_PREFIXES)
            or ":inference-profile/" in model_lower
        ):
            return _rfc7807_response(
                400,
                "Residency Policy Violation",
                "Cross-region or global.* model IDs are forbidden under region_only residency.",
                code="ONECH_RESIDENCY_VIOLATION",
            )

        region = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "ap-southeast-1"))
        return {
            "statusCode": 200,
            "headers": {
                "content-type": "application/json",
                "cache-control": "no-store",
            },
            "body": json.dumps(
                {
                    "ok": True,
                    "region": region,
                    "model_id": model_id,
                    "tenant_id": principal.tenant_id,
                    "user_id": principal.user_id,
                },
                sort_keys=True,
            ),
        }
    except json.JSONDecodeError:
        return _rfc7807_response(400, "Bad Request", "Malformed JSON request body.")
    except Exception:
        return _rfc7807_response(
            500,
            "Internal Server Error",
            "An unexpected error occurred while processing the stream request.",
            code="ONECH_STREAM_INTERNAL_ERROR",
        )
