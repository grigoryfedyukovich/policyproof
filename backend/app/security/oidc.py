from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from threading import RLock
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.security.auth import AuthError, Principal, Role


class OIDCSettings(BaseModel):
    """OIDC JWT validation and claim-mapping configuration.

    The verifier accepts only asymmetric algorithms and validates issuer, audience,
    timestamps, signature, tenant binding, and role claims. The JWKS source can be
    an HTTPS endpoint or an injected static provider for air-gapped deployments.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    issuer: str = Field(min_length=1)
    audience: str | tuple[str, ...]
    jwks_url: str | None = None
    allowed_algorithms: tuple[str, ...] = ("RS256", "RS384", "RS512", "ES256", "ES384")
    tenant_claim: str = "tenant_id"
    roles_claim: str = "roles"
    email_claim: str = "email"
    subject_claim: str = "sub"
    role_prefix: str = ""
    clock_skew_seconds: int = Field(default=30, ge=0, le=300)
    jwks_cache_seconds: int = Field(default=300, ge=30, le=86_400)
    http_timeout_seconds: float = Field(default=3.0, gt=0, le=30)

    @field_validator("jwks_url")
    @classmethod
    def secure_jwks_url(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith("https://"):
            raise ValueError("OIDC JWKS URL must use HTTPS")
        return value

    @field_validator("allowed_algorithms")
    @classmethod
    def signature_algorithms_only(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("at least one OIDC algorithm is required")
        supported = {
            "RS256",
            "RS384",
            "RS512",
            "PS256",
            "PS384",
            "PS512",
            "ES256",
            "ES384",
            "ES512",
            "EdDSA",
        }
        unsupported = sorted(set(value) - supported)
        if unsupported:
            raise ValueError(
                "OIDC verification accepts only supported asymmetric signature algorithms: "
                + ", ".join(unsupported)
            )
        return tuple(dict.fromkeys(value))

    @classmethod
    def from_env(cls) -> OIDCSettings:
        issuer = os.getenv("POLICYPROOF_OIDC_ISSUER")
        audience = os.getenv("POLICYPROOF_OIDC_AUDIENCE")
        jwks_url = os.getenv("POLICYPROOF_OIDC_JWKS_URL")
        if not issuer or not audience or not jwks_url:
            raise ValueError(
                "POLICYPROOF_OIDC_ISSUER, POLICYPROOF_OIDC_AUDIENCE, and "
                "POLICYPROOF_OIDC_JWKS_URL are required for OIDC mode"
            )
        audiences = tuple(item.strip() for item in audience.split(",") if item.strip())
        return cls(
            issuer=issuer,
            audience=audiences[0] if len(audiences) == 1 else audiences,
            jwks_url=jwks_url,
            tenant_claim=os.getenv("POLICYPROOF_OIDC_TENANT_CLAIM", "tenant_id"),
            roles_claim=os.getenv("POLICYPROOF_OIDC_ROLES_CLAIM", "roles"),
            email_claim=os.getenv("POLICYPROOF_OIDC_EMAIL_CLAIM", "email"),
            subject_claim=os.getenv("POLICYPROOF_OIDC_SUBJECT_CLAIM", "sub"),
            role_prefix=os.getenv("POLICYPROOF_OIDC_ROLE_PREFIX", ""),
            clock_skew_seconds=int(os.getenv("POLICYPROOF_OIDC_CLOCK_SKEW_SECONDS", "30")),
            jwks_cache_seconds=int(os.getenv("POLICYPROOF_OIDC_JWKS_CACHE_SECONDS", "300")),
            http_timeout_seconds=float(os.getenv("POLICYPROOF_OIDC_HTTP_TIMEOUT_SECONDS", "3")),
        )


class JWKSProvider(Protocol):
    def get_jwks(self) -> Mapping[str, Any]: ...


@dataclass
class StaticJWKSProvider:
    jwks: Mapping[str, Any]

    def get_jwks(self) -> Mapping[str, Any]:
        return self.jwks


class HTTPJWKSProvider:
    def __init__(self, url: str, *, timeout_seconds: float = 3.0, cache_seconds: int = 300) -> None:
        if not url.startswith("https://"):
            raise ValueError("JWKS URL must use HTTPS")
        self.url = url
        self.timeout_seconds = timeout_seconds
        self.cache_seconds = cache_seconds
        self._lock = RLock()
        self._cached: Mapping[str, Any] | None = None
        self._expires_at = 0.0

    def get_jwks(self) -> Mapping[str, Any]:
        now = time.monotonic()
        with self._lock:
            if self._cached is not None and now < self._expires_at:
                return self._cached
            request = urllib.request.Request(
                self.url,
                headers={"Accept": "application/json", "User-Agent": "PolicyProof/0.10"},
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    payload = json.loads(response.read().decode("utf-8"))
            except Exception as error:
                raise AuthError(f"OIDC JWKS retrieval failed: {type(error).__name__}") from error
            if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
                raise AuthError("OIDC JWKS response is invalid")
            self._cached = payload
            self._expires_at = now + self.cache_seconds
            return payload


def _claim_at(payload: Mapping[str, Any], path: str) -> Any:
    value: Any = payload
    for part in path.split("."):
        if not isinstance(value, Mapping) or part not in value:
            raise AuthError(f"required OIDC claim is missing: {path}")
        value = value[part]
    return value


def _roles(value: Any, *, prefix: str) -> tuple[Role, ...]:
    if isinstance(value, str):
        raw: Sequence[str] = tuple(item for item in value.replace(",", " ").split() if item)
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray, str)):
        raw = tuple(str(item) for item in value)
    else:
        raise AuthError("OIDC roles claim must be a string or array")
    mapped: list[Role] = []
    for item in raw:
        candidate = item.removeprefix(prefix) if prefix else item
        try:
            mapped.append(Role(candidate.upper()))
        except ValueError:
            continue
    if not mapped:
        raise AuthError("OIDC token does not contain a recognized PolicyProof role")
    return tuple(dict.fromkeys(mapped))


class OIDCTokenVerifier:
    def __init__(self, settings: OIDCSettings, jwks_provider: JWKSProvider | None = None) -> None:
        try:
            import jwt  # noqa: F401
        except ImportError as error:  # pragma: no cover - optional dependency guard
            raise RuntimeError(
                "OIDC support requires `pip install policyproof[enterprise]`"
            ) from error
        self.settings = settings
        if jwks_provider is None:
            if settings.jwks_url is None:
                raise ValueError("jwks_provider or jwks_url is required")
            jwks_provider = HTTPJWKSProvider(
                settings.jwks_url,
                timeout_seconds=settings.http_timeout_seconds,
                cache_seconds=settings.jwks_cache_seconds,
            )
        self.jwks_provider = jwks_provider
        self._key_cache_lock = RLock()
        self._key_cache_version: str | None = None
        self._key_cache: dict[tuple[str, str], Any] = {}

    def _signing_key(self, jwks: Mapping[str, Any], *, key_id: str, algorithm: str) -> Any:
        import jwt

        canonical = json.dumps(jwks, sort_keys=True, separators=(",", ":"), default=str)
        version = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        with self._key_cache_lock:
            if version != self._key_cache_version:
                self._key_cache.clear()
                self._key_cache_version = version
            cache_key = (key_id, algorithm)
            if cache_key in self._key_cache:
                return self._key_cache[cache_key]
            keys = jwks.get("keys")
            if not isinstance(keys, list):
                raise AuthError("OIDC JWKS does not contain a key set")
            matching = [
                item for item in keys if isinstance(item, dict) and item.get("kid") == key_id
            ]
            if len(matching) != 1:
                raise AuthError("OIDC signing key was not found or is ambiguous")
            try:
                signing_key = jwt.PyJWK.from_dict(matching[0], algorithm=algorithm).key
            except (jwt.PyJWTError, ValueError, TypeError) as error:
                raise AuthError("OIDC signing key is invalid") from error
            self._key_cache[cache_key] = signing_key
            return signing_key

    def verify(self, token: str, *, now: int | None = None) -> Principal:
        import jwt

        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as error:
            raise AuthError("OIDC token header is invalid") from error
        algorithm = header.get("alg")
        key_id = header.get("kid")
        if algorithm not in self.settings.allowed_algorithms:
            raise AuthError("OIDC token algorithm is not allowed")
        if not isinstance(key_id, str) or not key_id:
            raise AuthError("OIDC token is missing a key id")
        jwks = self.jwks_provider.get_jwks()
        signing_key = self._signing_key(jwks, key_id=key_id, algorithm=algorithm)
        try:
            options: dict[str, Any] = {"require": ["exp", "iat", self.settings.subject_claim]}
            if now is not None:
                # PyJWT validates timestamps against process wall time. Disable only
                # those checks when a trusted explicit clock is supplied, then apply
                # equivalent deterministic checks below.
                options.update({"verify_exp": False, "verify_iat": False, "verify_nbf": False})
            payload = jwt.decode(
                token,
                key=signing_key,
                algorithms=[algorithm],
                audience=self.settings.audience,
                issuer=self.settings.issuer,
                leeway=self.settings.clock_skew_seconds,
                options=options,  # type: ignore[arg-type]
            )
        except jwt.ExpiredSignatureError as error:
            raise AuthError("OIDC token has expired") from error
        except jwt.InvalidTokenError as error:
            raise AuthError("OIDC token validation failed") from error
        if now is not None:
            # PyJWT uses wall time internally. Explicit deterministic checks support tests
            # and callers that operate against a trusted external clock.
            issued_at = int(payload["iat"])
            expires_at = int(payload["exp"])
            if issued_at > now + self.settings.clock_skew_seconds:
                raise AuthError("OIDC token was issued in the future")
            if expires_at < now - self.settings.clock_skew_seconds:
                raise AuthError("OIDC token has expired")
            not_before = payload.get("nbf")
            if not_before is not None and int(not_before) > now + self.settings.clock_skew_seconds:
                raise AuthError("OIDC token is not active yet")
        try:
            subject = str(_claim_at(payload, self.settings.subject_claim))
            tenant_id = str(_claim_at(payload, self.settings.tenant_claim))
            roles = _roles(
                _claim_at(payload, self.settings.roles_claim), prefix=self.settings.role_prefix
            )
            email_value = payload.get(self.settings.email_claim)
            token_id = payload.get("jti")
            issued_at = int(payload["iat"])
            expires_at = int(payload["exp"])
        except (TypeError, ValueError) as error:
            raise AuthError("OIDC token claims are invalid") from error
        if not subject or not tenant_id:
            raise AuthError("OIDC subject and tenant claims must be non-empty")
        return Principal(
            user_id=subject,
            tenant_id=tenant_id,
            roles=roles,
            email=None if email_value is None else str(email_value),
            token_id=None if token_id is None else str(token_id),
            issued_at=issued_at,
            expires_at=expires_at,
        )
