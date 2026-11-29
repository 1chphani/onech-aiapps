"""Powertools API Gateway REST resolver wrapper with RBAC, RFC 7807, and `x-request-id` (`M3-API`)."""

from __future__ import annotations

import functools
import uuid
from collections.abc import Callable, Iterable, Mapping
from contextvars import ContextVar
from typing import Any, TypeVar, cast

from aws_lambda_powertools.event_handler import APIGatewayRestResolver, Response

from onech.aiapps.api.problem import (
    PROBLEM_CONTENT_TYPE,
    problem_from_error,
    problem_response,
)
from onech.aiapps.auth.jwt_verifier import JwtVerifier
from onech.aiapps.auth.principal import Principal
from onech.aiapps.config.models import AuthConfig, OnechConfig
from onech.aiapps.errors import AuthError, OnechError

__all__ = [
    "OnechApiApp",
    "app",
    "current_request_id",
    "current_user",
    "require_role",
]

F = TypeVar("F", bound=Callable[..., Any])

_CURRENT_USER: ContextVar[Principal | None] = ContextVar("onech_current_user", default=None)
_CURRENT_REQUEST_ID: ContextVar[str | None] = ContextVar("onech_current_request_id", default=None)


def current_user() -> Principal:
    """Return the authenticated `Principal` for the active request, or raise 401 `AuthError`."""
    principal = _CURRENT_USER.get()
    if principal is None:
        raise AuthError(
            "No authenticated principal in request context.",
            code="ONECH_AUTH_UNAUTHENTICATED",
            http_status=401,
            doc_path="docs/spec.md",
        )
    return principal


def current_request_id() -> str:
    """Return the active request's `x-request-id` correlation identifier."""
    return _CURRENT_REQUEST_ID.get() or ""


def require_role(*roles: str) -> Callable[[F], F]:
    """Enforce that `current_user()` holds at least one of `roles` (fail-closed 403)."""
    required = tuple(r.strip() for r in roles if r.strip())

    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            principal = current_user()
            if not required or not principal.has_any_role(required):
                raise AuthError(
                    f"Access denied; missing required role ({', '.join(required) or 'none'}).",
                    code="ONECH_AUTH_FORBIDDEN",
                    http_status=403,
                    remediation="Ensure the caller's JWT contains an authorized role claim.",
                    doc_path="docs/spec.md",
                )
            return fn(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator


def _get_header_ci(headers: Mapping[str, Any] | None, name: str) -> str | None:
    if not headers:
        return None
    target = name.lower()
    for key, value in headers.items():
        if key.lower() == target and isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _response_to_apigw_dict(resp: Response[str], *, request_id: str) -> dict[str, Any]:
    headers: dict[str, str] = {"Content-Type": resp.content_type or PROBLEM_CONTENT_TYPE}
    if resp.headers:
        for k, v in resp.headers.items():
            if isinstance(v, str):
                headers[k] = v
    headers["x-request-id"] = request_id
    return {
        "statusCode": resp.status_code,
        "headers": headers,
        "body": resp.body or "",
        "isBase64Encoded": False,
    }


class OnechApiApp(APIGatewayRestResolver):
    """`APIGatewayRestResolver` with JWT verification, RBAC, RFC 7807 errors, and `x-request-id`."""

    def __init__(
        self,
        auth_config: AuthConfig,
        *,
        verifier: JwtVerifier | None = None,
        public_paths: Iterable[str] = (),
    ) -> None:
        super().__init__()  # pyright: ignore[reportUnknownMemberType]
        self._auth_config = auth_config
        self._verifier = verifier
        self._public_paths: frozenset[str] = frozenset(public_paths)
        self._register_error_handlers()

    def _register_error_handlers(self) -> None:
        @self.exception_handler(OnechError)
        def _handle_onech_error(exc: OnechError) -> Response[str]:
            return problem_from_error(
                exc,
                request_id=current_request_id(),
                instance=self.current_event.path if self.current_event else None,
            )

        @self.exception_handler(Exception)
        def _handle_unexpected_error(_exc: Exception) -> Response[str]:
            return problem_response(
                status=500,
                code="ONECH_INTERNAL_ERROR",
                detail="An internal error occurred.",
                request_id=current_request_id(),
                instance=self.current_event.path if self.current_event else None,
            )

    def _authenticate(self, event: Mapping[str, Any]) -> Principal | None:
        path = str(event.get("path") or "")
        if path in self._public_paths:
            return None

        raw_headers = event.get("headers")
        headers = cast(Mapping[str, Any], raw_headers) if isinstance(raw_headers, Mapping) else None
        auth_header = _get_header_ci(headers, "authorization")
        if auth_header is None:
            raise AuthError(
                "Missing Authorization header.",
                code="ONECH_AUTH_HEADER_MISSING",
                http_status=401,
                remediation="Provide an 'Authorization: Bearer <jwt>' header.",
                doc_path="docs/spec.md",
            )

        scheme, _, token = auth_header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise AuthError(
                "Authorization header must use 'Bearer <token>' format.",
                code="ONECH_AUTH_HEADER_INVALID",
                http_status=401,
                remediation="Provide an 'Authorization: Bearer <jwt>' header.",
                doc_path="docs/spec.md",
            )

        if self._verifier is None:
            raise AuthError(
                "JWT verifier is not configured for this API resolver.",
                code="ONECH_AUTH_VERIFIER_MISSING",
                http_status=401,
                doc_path="docs/spec.md",
            )
        return self._verifier.verify(token.strip())

    def resolve(self, event: Mapping[str, Any], context: Any) -> dict[str, Any]:
        """Resolve an API Gateway REST event with correlation ID, auth, and RFC 7807 errors."""
        raw_headers = event.get("headers")
        headers = cast(Mapping[str, Any], raw_headers) if isinstance(raw_headers, Mapping) else None
        request_id = _get_header_ci(headers, "x-request-id") or str(uuid.uuid4())

        req_token = _CURRENT_REQUEST_ID.set(request_id)
        user_token = _CURRENT_USER.set(None)
        try:
            try:
                principal = self._authenticate(event)
            except OnechError as exc:
                resp = problem_from_error(
                    exc,
                    request_id=request_id,
                    instance=str(event.get("path")) if event.get("path") else None,
                )
                return _response_to_apigw_dict(resp, request_id=request_id)

            _CURRENT_USER.set(principal)
            result: dict[str, Any] = super().resolve(event, context)

            res_headers = result.get("headers")
            if not isinstance(res_headers, dict):
                res_headers = {}
                result["headers"] = res_headers
            typed_res_headers = cast(dict[str, Any], res_headers)
            typed_res_headers["x-request-id"] = request_id

            mv_headers = result.get("multiValueHeaders")
            if isinstance(mv_headers, dict):
                typed_mv = cast(dict[str, Any], mv_headers)
                typed_mv["x-request-id"] = [request_id]
                ct_values = typed_mv.get("Content-Type") or typed_mv.get("content-type")
                if (
                    isinstance(ct_values, list)
                    and ct_values
                    and "Content-Type" not in typed_res_headers
                ):
                    typed_ct = cast(list[Any], ct_values)
                    typed_res_headers["Content-Type"] = str(typed_ct[0])

            return result
        finally:
            _CURRENT_USER.reset(user_token)
            _CURRENT_REQUEST_ID.reset(req_token)


def app(
    config: OnechConfig | AuthConfig,
    verifier: JwtVerifier | None = None,
    *,
    public_paths: Iterable[str] = (),
) -> OnechApiApp:
    """Create a configured `OnechApiApp` wrapping `APIGatewayRestResolver`."""
    auth_cfg = config.aiapps.auth if isinstance(config, OnechConfig) else config
    return OnechApiApp(auth_cfg, verifier=verifier, public_paths=public_paths)
