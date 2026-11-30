"""Authenticated API Lambda handler for `AppStack` (`onech.aiapps.handlers.api_handler`).

Runs behind API Gateway HTTP API + Cognito JWT Authorizer (and CloudFront `/api/*`).
Fails closed (`401`) if Cognito authorizer claims are absent, and returns clean RFC 7807
problem responses with zero raw error/traceback leakage.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from typing import Any, cast


def _json_response(
    status: int, payload: dict[str, Any], *, problem: bool = False
) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/problem+json" if problem else "application/json",
            "cache-control": "no-store",
        },
        "body": json.dumps(payload, sort_keys=True),
    }


def _extract_jwt_claims(event: Mapping[str, Any]) -> Mapping[str, Any] | None:
    req_ctx = event.get("requestContext")
    if not isinstance(req_ctx, Mapping):
        return None
    req_ctx_map = cast(Mapping[str, Any], req_ctx)
    authorizer = req_ctx_map.get("authorizer")
    if not isinstance(authorizer, Mapping):
        return None
    auth_map = cast(Mapping[str, Any], authorizer)
    jwt_block = auth_map.get("jwt")
    if not isinstance(jwt_block, Mapping):
        return None
    jwt_map = cast(Mapping[str, Any], jwt_block)
    claims = jwt_map.get("claims")
    if not isinstance(claims, Mapping):
        return None
    claims_map = cast(Mapping[str, Any], claims)
    return claims_map if len(claims_map) > 0 else None


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """Handle authenticated `/api/*` requests via HTTP API v2."""
    _ = context
    try:
        claims = _extract_jwt_claims(event)
        if claims is None:
            return _json_response(
                401,
                {
                    "type": "about:blank",
                    "title": "Unauthorized",
                    "status": 401,
                    "detail": "Authenticated Cognito JWT claims are required.",
                    "code": "ONECH_AUTH_REQUIRED",
                },
                problem=True,
            )

        raw_path = str(event.get("rawPath") or "/").rstrip("/") or "/"
        deploy_env = os.getenv("DEPLOY_ENV", "dev")
        region = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "ap-southeast-1"))

        if raw_path == "/api/health":
            return _json_response(
                200,
                {
                    "status": "ok",
                    "deploy_env": deploy_env,
                    "region": region,
                    "db_secret_configured": bool(os.getenv("DB_SECRET_ARN", "").strip()),
                },
            )

        if raw_path == "/api/me":
            return _json_response(
                200,
                {
                    "sub": str(claims.get("sub", "")),
                    "email": str(claims.get("email", "")),
                    "tenant_id": str(
                        claims.get("custom:tenant_id") or claims.get("tenant_id") or ""
                    ),
                    "deploy_env": deploy_env,
                    "region": region,
                },
            )

        return _json_response(
            404,
            {
                "type": "about:blank",
                "title": "Not Found",
                "status": 404,
                "detail": "Requested API route does not exist.",
                "code": "ONECH_ROUTE_NOT_FOUND",
            },
            problem=True,
        )
    except Exception:
        return _json_response(
            500,
            {
                "type": "about:blank",
                "title": "Internal Server Error",
                "status": 500,
                "detail": "An unexpected error occurred while processing the API request.",
                "code": "ONECH_API_INTERNAL_ERROR",
            },
            problem=True,
        )
