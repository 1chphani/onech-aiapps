"""RS256/ES256 JWKS JWT verification and principal extraction (`M2-AUTH`)."""

from __future__ import annotations

import ipaddress
import json
import socket
import time
from collections.abc import Callable
from typing import Any, Protocol, cast
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

import jwt

from onech.aiapps.auth.principal import Principal
from onech.aiapps.config.models import AuthConfig
from onech.aiapps.errors import AuthError, ConfigError, ExternalServiceError

__all__ = [
    "ALLOWED_ALGORITHMS",
    "HttpJwksProvider",
    "JwksProvider",
    "JwtVerifier",
    "validate_issuer_url",
]

ALLOWED_ALGORITHMS: tuple[str, ...] = ("RS256", "ES256")
_MFA_AMR_VALUES: frozenset[str] = frozenset(
    {"mfa", "otp", "totp", "sms", "hwk", "swk", "fido", "webauthn"}
)
_BLOCKED_HOSTNAMES: frozenset[str] = frozenset({"localhost", "localhost.localdomain"})


class JwksProvider(Protocol):
    """Protocol for fetching JWKS documents for an OIDC/Cognito issuer."""

    def get_jwks(self, issuer: str, *, force_refresh: bool = False) -> dict[str, Any]:
        """Return a JWKS dict containing a `'keys'` list for `issuer`."""
        ...


def _check_ip_not_private(ip_str: str, *, context: str) -> None:
    ip_obj = ipaddress.ip_address(ip_str)
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        raise ConfigError(
            f"Issuer {context} resolves to a forbidden non-public IP address.",
            code="ONECH_AUTH_ISSUER_SSRF",
            remediation="Use a public HTTPS OIDC or Cognito issuer URL.",
            doc_path="docs/spec.md",
        )


def validate_issuer_url(url: str, *, resolve_dns: bool = False) -> str:
    """Validate that an OIDC/Cognito issuer or JWKS URL is public HTTPS (SSRF guard)."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme != "https":
        raise ConfigError(
            f"Issuer URL must use 'https://' scheme; got {parsed.scheme!r}.",
            code="ONECH_AUTH_ISSUER_INVALID",
            valid_values=["https"],
            remediation="Configure an HTTPS issuer URL.",
            doc_path="docs/spec.md",
        )
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ConfigError(
            "Issuer URL must include a hostname.",
            code="ONECH_AUTH_ISSUER_INVALID",
            remediation="Configure a valid HTTPS issuer URL with a public hostname.",
            doc_path="docs/spec.md",
        )
    if (
        hostname in _BLOCKED_HOSTNAMES
        or hostname.endswith(".localhost")
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
    ):
        raise ConfigError(
            f"Issuer hostname {hostname!r} is forbidden (local/internal target).",
            code="ONECH_AUTH_ISSUER_SSRF",
            remediation="Use a public HTTPS OIDC or Cognito issuer hostname.",
            doc_path="docs/spec.md",
        )

    try:
        _check_ip_not_private(hostname, context="hostname")
    except ValueError:
        # Not an IP literal; optionally verify DNS resolution before outbound HTTP.
        if resolve_dns:
            try:
                infos = socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM)
            except OSError as exc:
                raise ExternalServiceError(
                    f"Failed to resolve issuer hostname {hostname!r}.",
                    code="ONECH_AUTH_ISSUER_DNS_ERROR",
                    doc_path="docs/spec.md",
                ) from exc
            for info in infos:
                sockaddr = info[4]
                if sockaddr:
                    _check_ip_not_private(str(sockaddr[0]), context=f"hostname {hostname!r}")

    return cleaned


class _SsrfSafeRedirectHandler(HTTPRedirectHandler):
    """Redirect handler that re-validates every 30x target against the SSRF guard."""

    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Request | None:
        safe_newurl = validate_issuer_url(newurl, resolve_dns=True)
        return super().redirect_request(req, fp, code, msg, headers, safe_newurl)


class HttpJwksProvider:
    """HTTPS JWKS fetcher with TTL caching, refresh cooldown, and SSRF validation."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 300.0,
        refresh_cooldown_seconds: float = 10.0,
        timeout_seconds: float = 5.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._refresh_cooldown_seconds = refresh_cooldown_seconds
        self._timeout_seconds = timeout_seconds
        self._clock = clock
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._last_refresh: dict[str, float] = {}

    def _fetch_json(self, url: str) -> dict[str, Any]:
        safe_url = validate_issuer_url(url, resolve_dns=True)
        req = Request(safe_url, headers={"Accept": "application/json"})
        opener = build_opener(_SsrfSafeRedirectHandler())
        try:
            with opener.open(req, timeout=self._timeout_seconds) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except ConfigError:
            raise
        except Exception as exc:
            raise ExternalServiceError(
                f"Failed to fetch JWKS metadata from {safe_url}.",
                code="ONECH_AUTH_JWKS_FETCH_FAILED",
                doc_path="docs/spec.md",
            ) from exc
        if not isinstance(payload, dict):
            raise ExternalServiceError(
                "JWKS endpoint returned a non-object JSON payload.",
                code="ONECH_AUTH_JWKS_INVALID",
                doc_path="docs/spec.md",
            )
        return cast(dict[str, Any], payload)

    def get_jwks(self, issuer: str, *, force_refresh: bool = False) -> dict[str, Any]:
        safe_issuer = validate_issuer_url(issuer)
        now = self._clock()
        cached = self._cache.get(safe_issuer)
        if not force_refresh and cached is not None:
            expires_at, doc = cached
            if now < expires_at:
                return doc

        if force_refresh and cached is not None:
            last = self._last_refresh.get(safe_issuer, -float("inf"))
            if now - last < self._refresh_cooldown_seconds:
                return cached[1]

        base = safe_issuer.rstrip("/")
        jwks_uri = f"{base}/.well-known/jwks.json"
        try:
            discovery = self._fetch_json(f"{base}/.well-known/openid-configuration")
            discovered_uri = discovery.get("jwks_uri")
            if isinstance(discovered_uri, str) and discovered_uri.strip():
                jwks_uri = discovered_uri.strip()
        except ExternalServiceError:
            pass

        jwks_doc = self._fetch_json(jwks_uri)
        self._cache[safe_issuer] = (now + self._ttl_seconds, jwks_doc)
        self._last_refresh[safe_issuer] = now
        return jwks_doc


def _normalize_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part for part in value.split() if part]
    if isinstance(value, (list, tuple, set)):
        items = cast(list[Any] | tuple[Any, ...] | set[Any], value)
        return [item for item in items if isinstance(item, str) and item.strip()]
    return []


def _extract_mfa_present(claims: dict[str, Any]) -> bool:
    for key in ("amr", "cognito:amr"):
        values = {v.lower() for v in _normalize_str_list(claims.get(key))}
        if values & _MFA_AMR_VALUES:
            return True
    acr = claims.get("acr")
    return isinstance(acr, str) and "mfa" in acr.lower()


def _find_jwk(jwks: dict[str, Any], kid: str) -> dict[str, Any] | None:
    keys: Any = jwks.get("keys")
    if not isinstance(keys, list):
        return None
    for entry in cast(list[Any], keys):
        if isinstance(entry, dict):
            entry_dict = cast(dict[str, Any], entry)
            if entry_dict.get("kid") == kid:
                return entry_dict
    return None


class JwtVerifier:
    """Verifies RS256/ES256 JWTs and resolves a `Principal` for Cognito, OIDC, and M2M."""

    def __init__(
        self,
        auth_config: AuthConfig,
        *,
        issuer: str | None = None,
        audience: str | None = None,
        client_id: str | None = None,
        jwks_provider: JwksProvider | None = None,
        clock_skew_seconds: int = 30,
        tenant_claim: str = "custom:tenant_id",
    ) -> None:
        resolved_issuer = issuer or (
            auth_config.idp.issuer if auth_config.idp is not None else None
        )
        if not resolved_issuer:
            raise ConfigError(
                "JwtVerifier requires an HTTPS issuer via `issuer=` or `auth_config.idp.issuer`.",
                code="ONECH_AUTH_ISSUER_MISSING",
                remediation="Supply a valid HTTPS issuer URL for token verification.",
                doc_path="docs/spec.md",
            )
        self._auth_config = auth_config
        self._issuer = validate_issuer_url(resolved_issuer)
        self._audience = audience
        self._client_id = client_id
        self._jwks_provider: JwksProvider = jwks_provider or HttpJwksProvider()
        self._clock_skew_seconds = clock_skew_seconds
        self._tenant_claim = tenant_claim

    def _resolve_jwk(self, kid: str) -> dict[str, Any]:
        jwks = self._jwks_provider.get_jwks(self._issuer, force_refresh=False)
        key_dict = _find_jwk(jwks, kid)
        if key_dict is not None:
            return key_dict

        # Single refresh on unknown kid to handle key rotation cleanly.
        refreshed = self._jwks_provider.get_jwks(self._issuer, force_refresh=True)
        key_dict = _find_jwk(refreshed, kid)
        if key_dict is None:
            raise AuthError(
                f"Signing key id {kid!r} not found in issuer JWKS.",
                code="ONECH_AUTH_UNKNOWN_KID",
                http_status=401,
                remediation="Ensure the token is signed by an active key from the configured issuer.",
                doc_path="docs/spec.md",
            )
        return key_dict

    def _validate_mode_claims(self, claims: dict[str, Any]) -> None:
        mode = self._auth_config.mode
        if mode in {"cognito_native", "cognito_federated"}:
            token_use = claims.get("token_use")
            if token_use != "access":
                raise AuthError(
                    f"Invalid Cognito token_use {token_use!r}; expected 'access' (ID tokens are rejected).",
                    code="ONECH_AUTH_INVALID_TOKEN_USE",
                    http_status=401,
                    valid_values=["access"],
                    remediation="Send a Cognito access token in the Authorization header, not an ID token.",
                    doc_path="docs/spec.md",
                )
            if self._client_id is not None and claims.get("client_id") != self._client_id:
                raise AuthError(
                    "Token client_id does not match configured client_id.",
                    code="ONECH_AUTH_INVALID_CLIENT_ID",
                    http_status=401,
                    doc_path="docs/spec.md",
                )
            if self._audience is not None and self._client_id is None:
                aud = claims.get("aud")
                aud_matches = (aud == self._audience) or (
                    isinstance(aud, list) and self._audience in aud
                )
                if not aud_matches and claims.get("client_id") != self._audience:
                    raise AuthError(
                        "Token audience/client_id does not match configured audience.",
                        code="ONECH_AUTH_INVALID_AUDIENCE",
                        http_status=401,
                        doc_path="docs/spec.md",
                    )
        elif mode == "oidc_direct_api":
            if self._audience is not None:
                aud = claims.get("aud")
                aud_matches = (aud == self._audience) or (
                    isinstance(aud, list) and self._audience in aud
                )
                if not aud_matches:
                    raise AuthError(
                        "Token audience does not match configured OIDC audience.",
                        code="ONECH_AUTH_INVALID_AUDIENCE",
                        http_status=401,
                        doc_path="docs/spec.md",
                    )
        elif mode == "m2m":
            token_use = claims.get("token_use")
            if token_use is not None and token_use != "access":
                raise AuthError(
                    f"Invalid M2M token_use {token_use!r}; expected 'access'.",
                    code="ONECH_AUTH_INVALID_TOKEN_USE",
                    http_status=401,
                    doc_path="docs/spec.md",
                )
            if self._client_id is not None:
                token_client = claims.get("client_id") or claims.get("azp")
                if token_client != self._client_id:
                    raise AuthError(
                        "M2M token client_id/azp does not match configured client_id.",
                        code="ONECH_AUTH_INVALID_CLIENT_ID",
                        http_status=401,
                        doc_path="docs/spec.md",
                    )
            if self._audience is not None:
                aud = claims.get("aud")
                aud_matches = (aud == self._audience) or (
                    isinstance(aud, list) and self._audience in aud
                )
                if not aud_matches:
                    raise AuthError(
                        "M2M token audience does not match configured audience.",
                        code="ONECH_AUTH_INVALID_AUDIENCE",
                        http_status=401,
                        doc_path="docs/spec.md",
                    )

    def _extract_roles_and_groups(
        self, claims: dict[str, Any]
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        cfg = self._auth_config
        raw_roles = _normalize_str_list(claims.get(cfg.role_claim))

        raw_groups = _normalize_str_list(claims.get(cfg.group_claim))
        if (
            not raw_groups
            and cfg.group_claim == "groups"
            and cfg.mode in {"cognito_native", "cognito_federated"}
        ):
            raw_groups = _normalize_str_list(claims.get("cognito:groups"))

        resolved_roles: set[str] = set()
        if cfg.role_map:
            for role in raw_roles:
                resolved_roles.add(cfg.role_map.get(role, role))
            for group in raw_groups:
                mapped = cfg.role_map.get(group)
                if mapped is not None:
                    resolved_roles.add(mapped)
        else:
            resolved_roles.update(raw_roles)

        if cfg.mode == "m2m":
            scopes = _normalize_str_list(claims.get("scope")) or _normalize_str_list(
                claims.get("scp")
            )
            for scope in scopes:
                if cfg.role_map:
                    mapped = cfg.role_map.get(scope)
                    if mapped is not None:
                        resolved_roles.add(mapped)
                else:
                    resolved_roles.add(scope)

        return tuple(sorted(resolved_roles)), tuple(sorted(set(raw_groups)))

    def verify(self, token: str) -> Principal:
        """Verify a JWT string and return the resolved `Principal`."""
        raw_token = token.strip()
        if not raw_token:
            raise AuthError(
                "Authorization token is empty.",
                code="ONECH_AUTH_TOKEN_MISSING",
                http_status=401,
                doc_path="docs/spec.md",
            )

        try:
            header = jwt.get_unverified_header(raw_token)
        except jwt.PyJWTError as exc:
            raise AuthError(
                "Malformed JWT header.",
                code="ONECH_AUTH_MALFORMED_TOKEN",
                http_status=401,
                doc_path="docs/spec.md",
            ) from exc

        alg = header.get("alg")
        if not isinstance(alg, str) or alg not in ALLOWED_ALGORITHMS:
            raise AuthError(
                f"Unsupported JWT algorithm {alg!r}; only RS256 and ES256 are permitted.",
                code="ONECH_AUTH_INVALID_ALG",
                http_status=401,
                valid_values=list(ALLOWED_ALGORITHMS),
                doc_path="docs/spec.md",
            )

        kid = header.get("kid")
        if not isinstance(kid, str) or not kid.strip():
            raise AuthError(
                "JWT header is missing required 'kid' claim.",
                code="ONECH_AUTH_MISSING_KID",
                http_status=401,
                doc_path="docs/spec.md",
            )

        jwk_dict = self._resolve_jwk(kid)
        try:
            signing_key = jwt.PyJWK.from_dict(jwk_dict).key
            claims: dict[str, Any] = jwt.decode(
                raw_token,
                signing_key,
                algorithms=list(ALLOWED_ALGORITHMS),
                issuer=self._issuer,
                leeway=self._clock_skew_seconds,
                options={
                    "require": ["exp", "sub"],
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_nbf": True,
                    "verify_iss": True,
                    "verify_aud": False,
                },
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthError(
                "JWT has expired.",
                code="ONECH_AUTH_TOKEN_EXPIRED",
                http_status=401,
                doc_path="docs/spec.md",
            ) from exc
        except jwt.InvalidIssuerError as exc:
            raise AuthError(
                "JWT issuer does not match configured issuer.",
                code="ONECH_AUTH_INVALID_ISSUER",
                http_status=401,
                doc_path="docs/spec.md",
            ) from exc
        except jwt.PyJWTError as exc:
            raise AuthError(
                "JWT signature or claims validation failed.",
                code="ONECH_AUTH_INVALID_TOKEN",
                http_status=401,
                doc_path="docs/spec.md",
            ) from exc

        self._validate_mode_claims(claims)

        if (
            self._auth_config.mfa == "required"
            and self._auth_config.mode != "m2m"
            and not _extract_mfa_present(claims)
        ):
            raise AuthError(
                "MFA is required by auth policy, but token lacks MFA proof.",
                code="ONECH_AUTH_MFA_REQUIRED",
                http_status=401,
                remediation="Re-authenticate with multi-factor authentication enabled.",
                doc_path="docs/spec.md",
            )

        roles, groups = self._extract_roles_and_groups(claims)
        tenant_raw = (
            claims.get(self._tenant_claim)
            or claims.get("tenant_id")
            or claims.get("tid")
            or "default"
        )
        tenant_id = (
            str(tenant_raw).strip()
            if isinstance(tenant_raw, str) and tenant_raw.strip()
            else "default"
        )
        email_raw = claims.get("email")
        email = email_raw if isinstance(email_raw, str) and email_raw.strip() else None

        return Principal(
            user_id=str(claims["sub"]),
            roles=roles,
            groups=groups,
            auth_source=self._auth_config.mode,
            tenant_id=tenant_id,
            email=email,
        )
