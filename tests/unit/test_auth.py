"""Unit tests for `onech.aiapps.auth` (`M2-AUTH`): JWT verification, SSRF, RBAC, MFA, and Cognito."""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import boto3
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from moto import mock_aws

from onech.aiapps.auth import CognitoAdmin, JwtVerifier, validate_issuer_url
from onech.aiapps.config.models import AuthConfig, IdpConfig
from onech.aiapps.errors import AuthError, ConfigError

COGNITO_ISSUER = "https://cognito-idp.ap-southeast-1.amazonaws.com/ap-southeast-1_TestPool1"
ENTRA_ISSUER = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"


def _make_rsa_keypair(kid: str) -> tuple[rsa.RSAPrivateKey, dict[str, Any]]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk_dict = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    jwk_dict["kid"] = kid
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"
    return private_key, jwk_dict


def _make_ec_keypair(kid: str) -> tuple[ec.EllipticCurvePrivateKey, dict[str, Any]]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    jwk_dict = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(private_key.public_key()))
    jwk_dict["kid"] = kid
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "ES256"
    return private_key, jwk_dict


class StaticJwksProvider:
    """In-memory JWKS provider supporting key rotation on `force_refresh`."""

    def __init__(
        self,
        initial_keys: list[dict[str, Any]],
        refreshed_keys: list[dict[str, Any]] | None = None,
    ) -> None:
        self._initial = {"keys": initial_keys}
        self._refreshed = {"keys": refreshed_keys if refreshed_keys is not None else initial_keys}
        self.calls: list[bool] = []

    def get_jwks(self, issuer: str, *, force_refresh: bool = False) -> dict[str, Any]:
        self.calls.append(force_refresh)
        return self._refreshed if force_refresh else self._initial


@pytest.fixture(scope="module")
def rsa_key_1() -> tuple[rsa.RSAPrivateKey, dict[str, Any]]:
    return _make_rsa_keypair("kid-rsa-1")


@pytest.fixture(scope="module")
def rsa_key_2() -> tuple[rsa.RSAPrivateKey, dict[str, Any]]:
    return _make_rsa_keypair("kid-rsa-2")


@pytest.fixture(scope="module")
def ec_key_1() -> tuple[ec.EllipticCurvePrivateKey, dict[str, Any]]:
    return _make_ec_keypair("kid-ec-1")


def _sign(
    payload: dict[str, Any],
    private_key: Any,
    *,
    kid: str,
    alg: str = "RS256",
) -> str:
    return jwt.encode(payload, private_key, algorithm=alg, headers={"kid": kid})


def test_cognito_native_access_token_valid(
    rsa_key_1: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    priv, jwk = rsa_key_1
    now = int(time.time())
    token = _sign(
        {
            "sub": "user-123",
            "iss": COGNITO_ISSUER,
            "token_use": "access",
            "client_id": "app-client-1",
            "exp": now + 300,
            "cognito:groups": ["grp-approvers"],
            "roles": ["reviewer"],
            "custom:tenant_id": "tenant-sg-1",
            "email": "alice@example.com",
        },
        priv,
        kid="kid-rsa-1",
    )
    cfg = AuthConfig(
        mode="cognito_native",
        role_map={"grp-approvers": "approver"},
    )
    verifier = JwtVerifier(
        cfg,
        issuer=COGNITO_ISSUER,
        client_id="app-client-1",
        jwks_provider=StaticJwksProvider([jwk]),
    )

    principal = verifier.verify(token)
    assert principal.user_id == "user-123"
    assert principal.auth_source == "cognito_native"
    assert principal.roles == ("approver", "reviewer")
    assert principal.groups == ("grp-approvers",)
    assert principal.tenant_id == "tenant-sg-1"
    assert principal.email == "alice@example.com"


def test_cognito_federated_and_oidc_direct_es256(
    ec_key_1: tuple[ec.EllipticCurvePrivateKey, dict[str, Any]],
) -> None:
    priv, jwk = ec_key_1
    now = int(time.time())
    token = _sign(
        {
            "sub": "entra-user-9",
            "iss": ENTRA_ISSUER,
            "aud": "api://onech-erp",
            "exp": now + 300,
            "roles": ["Finance.Approver"],
            "groups": ["oid-group-1"],
            "tid": "tenant-entra-42",
        },
        priv,
        kid="kid-ec-1",
        alg="ES256",
    )
    cfg = AuthConfig(
        mode="oidc_direct_api",
        idp=IdpConfig(type="oidc", issuer=ENTRA_ISSUER),
        role_map={"Finance.Approver": "approver", "oid-group-1": "viewer"},
    )
    verifier = JwtVerifier(
        cfg,
        audience="api://onech-erp",
        jwks_provider=StaticJwksProvider([jwk]),
    )
    principal = verifier.verify(token)
    assert principal.user_id == "entra-user-9"
    assert principal.auth_source == "oidc_direct_api"
    assert principal.roles == ("approver", "viewer")
    assert principal.tenant_id == "tenant-entra-42"


def test_m2m_scope_extraction(
    rsa_key_1: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    priv, jwk = rsa_key_1
    now = int(time.time())
    token = _sign(
        {
            "sub": "svc-erp-sync",
            "iss": COGNITO_ISSUER,
            "token_use": "access",
            "client_id": "m2m-client",
            "scope": "invoices/read invoices/post",
            "exp": now + 300,
        },
        priv,
        kid="kid-rsa-1",
    )
    cfg = AuthConfig(
        mode="m2m",
        role_map={"invoices/post": "erp_writer", "invoices/read": "erp_reader"},
    )
    verifier = JwtVerifier(
        cfg,
        issuer=COGNITO_ISSUER,
        client_id="m2m-client",
        jwks_provider=StaticJwksProvider([jwk]),
    )
    principal = verifier.verify(token)
    assert principal.auth_source == "m2m"
    assert principal.roles == ("erp_reader", "erp_writer")


def test_rejects_id_token_used_as_access_token(
    rsa_key_1: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    priv, jwk = rsa_key_1
    now = int(time.time())
    id_token = _sign(
        {
            "sub": "user-123",
            "iss": COGNITO_ISSUER,
            "token_use": "id",
            "aud": "app-client-1",
            "exp": now + 300,
        },
        priv,
        kid="kid-rsa-1",
    )
    verifier = JwtVerifier(
        AuthConfig(mode="cognito_native"),
        issuer=COGNITO_ISSUER,
        client_id="app-client-1",
        jwks_provider=StaticJwksProvider([jwk]),
    )
    with pytest.raises(AuthError) as exc_info:
        verifier.verify(id_token)
    assert exc_info.value.http_status == 401
    assert exc_info.value.code == "ONECH_AUTH_INVALID_TOKEN_USE"


def test_rejects_expired_wrong_issuer_wrong_aud_wrong_client_id(
    rsa_key_1: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    priv, jwk = rsa_key_1
    now = int(time.time())
    provider = StaticJwksProvider([jwk])

    cog_verifier = JwtVerifier(
        AuthConfig(mode="cognito_native"),
        issuer=COGNITO_ISSUER,
        client_id="expected-client",
        jwks_provider=provider,
        clock_skew_seconds=0,
    )

    expired = _sign(
        {
            "sub": "u1",
            "iss": COGNITO_ISSUER,
            "token_use": "access",
            "client_id": "expected-client",
            "exp": now - 60,
        },
        priv,
        kid="kid-rsa-1",
    )
    with pytest.raises(AuthError) as exc_exp:
        cog_verifier.verify(expired)
    assert exc_exp.value.http_status == 401
    assert exc_exp.value.code == "ONECH_AUTH_TOKEN_EXPIRED"

    wrong_iss = _sign(
        {
            "sub": "u1",
            "iss": "https://evil.example.com",
            "token_use": "access",
            "client_id": "expected-client",
            "exp": now + 300,
        },
        priv,
        kid="kid-rsa-1",
    )
    with pytest.raises(AuthError) as exc_iss:
        cog_verifier.verify(wrong_iss)
    assert exc_iss.value.http_status == 401
    assert exc_iss.value.code == "ONECH_AUTH_INVALID_ISSUER"

    wrong_client = _sign(
        {
            "sub": "u1",
            "iss": COGNITO_ISSUER,
            "token_use": "access",
            "client_id": "other-client",
            "exp": now + 300,
        },
        priv,
        kid="kid-rsa-1",
    )
    with pytest.raises(AuthError) as exc_client:
        cog_verifier.verify(wrong_client)
    assert exc_client.value.http_status == 401
    assert exc_client.value.code == "ONECH_AUTH_INVALID_CLIENT_ID"

    oidc_verifier = JwtVerifier(
        AuthConfig(mode="oidc_direct_api", idp=IdpConfig(type="oidc", issuer=ENTRA_ISSUER)),
        audience="api://expected",
        jwks_provider=provider,
    )
    wrong_aud = _sign(
        {
            "sub": "u1",
            "iss": ENTRA_ISSUER,
            "aud": "api://wrong",
            "exp": now + 300,
        },
        priv,
        kid="kid-rsa-1",
    )
    with pytest.raises(AuthError) as exc_aud:
        oidc_verifier.verify(wrong_aud)
    assert exc_aud.value.http_status == 401
    assert exc_aud.value.code == "ONECH_AUTH_INVALID_AUDIENCE"


def test_rejects_alg_none_and_hs256(
    rsa_key_1: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    _, jwk = rsa_key_1
    verifier = JwtVerifier(
        AuthConfig(mode="cognito_native"),
        issuer=COGNITO_ISSUER,
        jwks_provider=StaticJwksProvider([jwk]),
    )
    now = int(time.time())
    header_b64 = (
        base64.urlsafe_b64encode(
            json.dumps({"alg": "none", "typ": "JWT", "kid": "kid-rsa-1"}).encode()
        )
        .decode()
        .rstrip("=")
    )
    body_b64 = (
        base64.urlsafe_b64encode(
            json.dumps({"sub": "u1", "iss": COGNITO_ISSUER, "exp": now + 300}).encode()
        )
        .decode()
        .rstrip("=")
    )
    alg_none_token = f"{header_b64}.{body_b64}."

    with pytest.raises(AuthError) as exc_none:
        verifier.verify(alg_none_token)
    assert exc_none.value.http_status == 401
    assert exc_none.value.code == "ONECH_AUTH_INVALID_ALG"

    hs256_token = jwt.encode(
        {"sub": "u1", "iss": COGNITO_ISSUER, "exp": now + 300},
        "symmetric-secret-key-at-least-32-bytes-long",
        algorithm="HS256",
        headers={"kid": "kid-rsa-1"},
    )
    with pytest.raises(AuthError) as exc_hs:
        verifier.verify(hs256_token)
    assert exc_hs.value.http_status == 401
    assert exc_hs.value.code == "ONECH_AUTH_INVALID_ALG"


def test_unknown_kid_triggers_single_jwks_refresh(
    rsa_key_1: tuple[rsa.RSAPrivateKey, dict[str, Any]],
    rsa_key_2: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    _, jwk1 = rsa_key_1
    priv2, jwk2 = rsa_key_2
    now = int(time.time())

    rotated_token = _sign(
        {
            "sub": "user-rotated",
            "iss": COGNITO_ISSUER,
            "token_use": "access",
            "exp": now + 300,
        },
        priv2,
        kid="kid-rsa-2",
    )

    # Rotation succeeds after single force_refresh=True call.
    provider_ok = StaticJwksProvider(initial_keys=[jwk1], refreshed_keys=[jwk1, jwk2])
    verifier_ok = JwtVerifier(
        AuthConfig(mode="cognito_native"),
        issuer=COGNITO_ISSUER,
        jwks_provider=provider_ok,
    )
    principal = verifier_ok.verify(rotated_token)
    assert principal.user_id == "user-rotated"
    assert provider_ok.calls == [False, True]

    # Unknown kid even after refresh fails cleanly with exactly one refresh call.
    provider_miss = StaticJwksProvider(initial_keys=[jwk1], refreshed_keys=[jwk1])
    verifier_miss = JwtVerifier(
        AuthConfig(mode="cognito_native"),
        issuer=COGNITO_ISSUER,
        jwks_provider=provider_miss,
    )
    with pytest.raises(AuthError) as exc_info:
        verifier_miss.verify(rotated_token)
    assert exc_info.value.http_status == 401
    assert exc_info.value.code == "ONECH_AUTH_UNKNOWN_KID"
    assert provider_miss.calls == [False, True]


@pytest.mark.parametrize(
    "bad_issuer",
    [
        "http://cognito-idp.ap-southeast-1.amazonaws.com/pool",
        "https://127.0.0.1/pool",
        "https://10.0.0.5/pool",
        "https://169.254.169.254/latest/meta-data",
        "https://192.168.1.10/pool",
        "https://[::1]/pool",
        "https://localhost/pool",
    ],
)
def test_ssrf_and_http_issuer_rejected(bad_issuer: str) -> None:
    with pytest.raises(ConfigError):
        validate_issuer_url(bad_issuer)
    with pytest.raises(ConfigError):
        JwtVerifier(AuthConfig(mode="cognito_native"), issuer=bad_issuer)


def test_missing_role_claim_yields_empty_roles_fail_closed(
    rsa_key_1: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    priv, jwk = rsa_key_1
    now = int(time.time())
    token = _sign(
        {
            "sub": "user-no-roles",
            "iss": COGNITO_ISSUER,
            "token_use": "access",
            "exp": now + 300,
        },
        priv,
        kid="kid-rsa-1",
    )
    verifier = JwtVerifier(
        AuthConfig(mode="cognito_native"),
        issuer=COGNITO_ISSUER,
        jwks_provider=StaticJwksProvider([jwk]),
    )
    principal = verifier.verify(token)
    assert principal.roles == ()


def test_mfa_required_enforces_mfa_claim(
    rsa_key_1: tuple[rsa.RSAPrivateKey, dict[str, Any]],
) -> None:
    priv, jwk = rsa_key_1
    now = int(time.time())
    verifier = JwtVerifier(
        AuthConfig(mode="cognito_native", mfa="required"),
        issuer=COGNITO_ISSUER,
        jwks_provider=StaticJwksProvider([jwk]),
    )

    no_mfa_token = _sign(
        {
            "sub": "user-mfa",
            "iss": COGNITO_ISSUER,
            "token_use": "access",
            "amr": ["pwd"],
            "exp": now + 300,
        },
        priv,
        kid="kid-rsa-1",
    )
    with pytest.raises(AuthError) as exc_info:
        verifier.verify(no_mfa_token)
    assert exc_info.value.http_status == 401
    assert exc_info.value.code == "ONECH_AUTH_MFA_REQUIRED"

    with_mfa_token = _sign(
        {
            "sub": "user-mfa",
            "iss": COGNITO_ISSUER,
            "token_use": "access",
            "amr": ["pwd", "mfa"],
            "exp": now + 300,
        },
        priv,
        kid="kid-rsa-1",
    )
    principal = verifier.verify(with_mfa_token)
    assert principal.user_id == "user-mfa"


@mock_aws
def test_cognito_admin_lifecycle() -> None:
    client = boto3.client("cognito-idp", region_name="ap-southeast-1")
    pool = client.create_user_pool(PoolName="onech-test-pool")
    pool_id: str = pool["UserPool"]["Id"]
    client.create_group(GroupName="reviewers", UserPoolId=pool_id)
    client.create_group(GroupName="approvers", UserPoolId=pool_id)

    admin = CognitoAdmin(pool_id, client=client)

    invited = admin.invite("jdoe", email="jdoe@example.com", groups=["reviewers"])
    assert invited["username"] == "jdoe"

    listed = admin.list_users()
    assert len(listed["users"]) == 1
    assert listed["users"][0]["username"] == "jdoe"
    assert listed["users"][0]["enabled"] is True

    updated_groups = admin.set_groups("jdoe", ["approvers"])
    assert updated_groups == ("approvers",)
    raw_groups = client.admin_list_groups_for_user(UserPoolId=pool_id, Username="jdoe")["Groups"]
    assert [g["GroupName"] for g in raw_groups] == ["approvers"]

    admin.disable("jdoe")
    listed_after = admin.list_users()
    assert listed_after["users"][0]["enabled"] is False
