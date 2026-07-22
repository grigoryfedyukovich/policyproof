from __future__ import annotations

import base64
import json
import time
from typing import Any

import jwt
import pytest
from app.security.auth import AuthError, AuthSettings, Role, TokenService
from app.security.oidc import OIDCSettings, OIDCTokenVerifier, StaticJWKSProvider
from cryptography.hazmat.primitives.asymmetric import rsa


def _rsa_material(kid: str = "key-a") -> tuple[Any, dict[str, Any]]:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = private.public_key().public_numbers()

    def encoded(value: int) -> str:
        raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    return private, {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "alg": "RS256",
        "n": encoded(numbers.n),
        "e": encoded(numbers.e),
    }


def _settings() -> OIDCSettings:
    return OIDCSettings(
        issuer="https://issuer.example.test",
        audience=("policyproof-api", "policyproof-admin"),
        tenant_claim="tenant.id",
        roles_claim="realm_access.roles",
        role_prefix="pp-",
        clock_skew_seconds=30,
    )


def _token(private: Any, **updates: Any) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": "https://issuer.example.test",
        "aud": "policyproof-api",
        "sub": "user-1",
        "tenant": {"id": "tenant-1"},
        "realm_access": {"roles": ["pp-viewer"]},
        "iat": now,
        "exp": now + 600,
        "jti": "jti-1",
    }
    payload.update(updates)
    headers = payload.pop("_headers", {"kid": "key-a"})
    return jwt.encode(payload, private, algorithm="RS256", headers=headers)


@pytest.mark.parametrize(
    ("roles_claim", "expected"),
    [
        (["pp-viewer"], (Role.VIEWER,)),
        (["pp-reviewer", "pp-reviewer"], (Role.REVIEWER,)),
        ("pp-verifier, pp-viewer", (Role.VERIFIER, Role.VIEWER)),
        ("pp-editor pp-unknown", (Role.EDITOR,)),
    ],
)
def test_oidc_role_mapping_accepts_supported_shapes(
    roles_claim: Any, expected: tuple[Role, ...]
) -> None:
    private, jwk = _rsa_material()
    verifier = OIDCTokenVerifier(_settings(), StaticJWKSProvider({"keys": [jwk]}))
    token = _token(private, realm_access={"roles": roles_claim})
    assert verifier.verify(token).roles == expected


@pytest.mark.parametrize(
    ("payload_update", "message"),
    [
        ({"tenant": {}}, "claims are invalid"),
        ({"realm_access": {}}, "claims are invalid"),
        ({"realm_access": {"roles": ["unknown"]}}, "claims are invalid"),
        ({"realm_access": {"roles": {"role": "pp-viewer"}}}, "claims are invalid"),
        ({"sub": ""}, "non-empty"),
        ({"tenant": {"id": ""}}, "non-empty"),
    ],
)
def test_oidc_claim_boundary_rejects_invalid_values(
    payload_update: dict[str, Any], message: str
) -> None:
    private, jwk = _rsa_material()
    verifier = OIDCTokenVerifier(_settings(), StaticJWKSProvider({"keys": [jwk]}))
    with pytest.raises(AuthError, match=message):
        verifier.verify(_token(private, **payload_update))


def test_oidc_rejects_missing_unknown_and_ambiguous_key_ids() -> None:
    private, jwk = _rsa_material()
    verifier = OIDCTokenVerifier(_settings(), StaticJWKSProvider({"keys": [jwk]}))
    with pytest.raises(AuthError, match="missing a key id"):
        verifier.verify(_token(private, _headers={}))
    with pytest.raises(AuthError, match="not found or is ambiguous"):
        verifier.verify(_token(private, _headers={"kid": "missing"}))
    ambiguous = OIDCTokenVerifier(_settings(), StaticJWKSProvider({"keys": [jwk, dict(jwk)]}))
    with pytest.raises(AuthError, match="not found or is ambiguous"):
        ambiguous.verify(_token(private))


def test_oidc_deterministic_clock_checks_future_and_expired_tokens() -> None:
    private, jwk = _rsa_material()
    verifier = OIDCTokenVerifier(_settings(), StaticJWKSProvider({"keys": [jwk]}))
    issued = int(time.time())
    token = _token(private, iat=issued, exp=issued + 600)
    with pytest.raises(AuthError, match="issued in the future"):
        verifier.verify(token, now=issued - 100)
    with pytest.raises(AuthError, match="expired"):
        verifier.verify(token, now=issued + 700)


def test_hmac_required_mode_rejects_known_or_short_secrets() -> None:
    with pytest.raises(ValueError, match="development authentication secret"):
        TokenService(AuthSettings(required=True))
    with pytest.raises(ValueError, match="at least 32 bytes"):
        TokenService(AuthSettings(required=True, secret="too-short"))


@pytest.mark.parametrize("ttl", [59, 86_401])
def test_hmac_token_ttl_is_bounded(ttl: int) -> None:
    service = TokenService(AuthSettings(secret="x" * 32))
    with pytest.raises(ValueError, match="ttl_seconds"):
        service.issue(user_id="u", tenant_id="t", roles=(Role.VIEWER,), ttl_seconds=ttl)


def test_hmac_token_rejects_noncanonical_base64_and_tampering() -> None:
    service = TokenService(AuthSettings(secret="x" * 32))
    token = service.issue(user_id="u", tenant_id="t", roles=(Role.VIEWER,), now=1_000)
    header, payload, signature = token.split(".")
    with pytest.raises(AuthError, match="non-canonical"):
        service.verify(f"{header}.{payload}.{signature}=", now=1_100)

    decoded = json.loads(base64.urlsafe_b64decode(header + "=="))
    decoded["typ"] = "OTHER"
    altered_header = (
        base64.urlsafe_b64encode(json.dumps(decoded, separators=(",", ":")).encode())
        .rstrip(b"=")
        .decode()
    )
    with pytest.raises(AuthError, match="signature"):
        service.verify(f"{altered_header}.{payload}.{signature}", now=1_100)


def test_hmac_principal_deduplicates_roles_and_combines_permissions() -> None:
    service = TokenService(AuthSettings(secret="x" * 32))
    token = service.issue(
        user_id="u",
        tenant_id="t",
        roles=(Role.VIEWER, Role.REVIEWER, Role.REVIEWER),
        now=1_000,
    )
    principal = service.verify(token, now=1_100)
    assert principal.roles == (Role.VIEWER, Role.REVIEWER)
    assert principal.allows(
        next(
            permission
            for permission in principal.permissions
            if permission.value == "REVIEW_POLICY"
        )
    )
