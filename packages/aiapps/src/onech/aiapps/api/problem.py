"""RFC 7807 `application/problem+json` response helpers (`M3-API`)."""

from __future__ import annotations

import json
from http import HTTPStatus
from typing import Any

from aws_lambda_powertools.event_handler import Response

from onech.aiapps.errors import OnechError

__all__ = [
    "PROBLEM_CONTENT_TYPE",
    "problem_body",
    "problem_from_error",
    "problem_response",
]

PROBLEM_CONTENT_TYPE = "application/problem+json"


def _default_title(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "Error"


def problem_body(
    *,
    status: int,
    code: str,
    detail: str,
    request_id: str,
    title: str | None = None,
    type_uri: str | None = None,
    instance: str | None = None,
) -> dict[str, Any]:
    """Build an RFC 7807 problem details payload without stack traces or secrets."""
    payload: dict[str, Any] = {
        "type": type_uri or f"urn:onech:error:{code.lower()}",
        "title": title or _default_title(status),
        "status": status,
        "detail": detail,
        "code": code,
        "request_id": request_id,
    }
    if instance is not None:
        payload["instance"] = instance
    return payload


def problem_response(
    *,
    status: int,
    code: str,
    detail: str,
    request_id: str,
    title: str | None = None,
    type_uri: str | None = None,
    instance: str | None = None,
) -> Response[str]:
    """Return a Powertools `Response` formatted as RFC 7807 `application/problem+json`."""
    payload = problem_body(
        status=status,
        code=code,
        detail=detail,
        request_id=request_id,
        title=title,
        type_uri=type_uri,
        instance=instance,
    )
    return Response(
        status_code=status,
        content_type=PROBLEM_CONTENT_TYPE,
        body=json.dumps(payload, sort_keys=True),
        headers={"x-request-id": request_id},
    )


def problem_from_error(
    error: OnechError,
    *,
    request_id: str,
    instance: str | None = None,
) -> Response[str]:
    """Convert a structured `OnechError` into an RFC 7807 response using `error.http_status`."""
    status = error.http_status if error.http_status is not None else 500
    return problem_response(
        status=status,
        code=error.code,
        detail=error.cause,
        request_id=request_id,
        title=_default_title(status),
        instance=instance,
    )
