from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from collections.abc import Iterable
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AuthError(ValueError):
    pass


class Role(StrEnum):
    VIEWER = "VIEWER"
    VERIFIER = "VERIFIER"
    EDITOR = "EDITOR"
    REVIEWER = "REVIEWER"
    PUBLISHER = "PUBLISHER"
    WORKER = "WORKER"
    ADMIN = "ADMIN"


class Permission(StrEnum):
    READ = "READ"
    VERIFY = "VERIFY"
    EDIT_POLICY = "EDIT_POLICY"
    REVIEW_POLICY = "REVIEW_POLICY"
    PUBLISH_POLICY = "PUBLISH_POLICY"
    RUN_WORKER = "RUN_WORKER"
    MANAGE_TENANT = "MANAGE_TENANT"
    VIEW_AUDIT = "VIEW_AUDIT"
    VIEW_METRICS = "VIEW_METRICS"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.VIEWER: frozenset({Permission.READ}),
    Role.VERIFIER: frozenset({Permission.READ, Permission.VERIFY}),
    Role.EDITOR: frozenset({Permission.READ, Permission.VERIFY, Permission.EDIT_POLICY}),
    Role.REVIEWER: frozenset(
        {Permission.READ, Permission.VERIFY, Permission.EDIT_POLICY, Permission.REVIEW_POLICY}
    ),
    Role.PUBLISHER: frozenset(
        {
            Permission.READ,
            Permission.VERIFY,
            Permission.EDIT_POLICY,
            Permission.REVIEW_POLICY,
            Permission.PUBLISH_POLICY,
            Permission.VIEW_AUDIT,
        }
    ),
    Role.WORKER: frozenset({Permission.READ, Permission.RUN_WORKER}),
    Role.ADMIN: frozenset(Permission),
}


class Principal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: str = Field(min_length=1, max_length=200)
    tenant_id: str = Field(min_length=1, max_length=200)
    roles: tuple[Role, ...]
    email: str | None = None
    token_id: str | None = None
    issued_at: int | None = None
    expires_at: int | None = None

    @field_validator("roles")
    @classmethod
    def nonempty_roles(cls, value: tuple[Role, ...]) -> tuple[Role, ...]:
        if not value:
            raise ValueError("at least one role is required")
        return tuple(dict.fromkeys(value))

    @property
    def permissions(self) -> frozenset[Permission]:
        combined: set[Permission] = set()
        for role in self.roles:
            combined.update(ROLE_PERMISSIONS[role])
        return frozenset(combined)

    def allows(self, permission: Permission) -> bool:
        return permission in self.permissions

    def require(self, permission: Permission) -> None:
        if not self.allows(permission):
            raise AuthError(f"principal {self.user_id!r} lacks permission {permission.value}")


class TokenVerifier(Protocol):
    def verify(self, token: str, *, now: int | None = None) -> Principal: ...


class AuthSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    required: bool = False
    secret: str = "policyproof-development-secret-change-me"
    issuer: str = "policyproof"
    token_ttl_seconds: int = Field(default=3600, ge=60, le=86_400)
    clock_skew_seconds: int = Field(default=30, ge=0, le=300)

    @classmethod
    def from_env(cls) -> AuthSettings:
        required = os.getenv("POLICYPROOF_AUTH_REQUIRED", "false").casefold() in {
            "1",
            "true",
            "yes",
            "on",
        }
        configured_secret = os.getenv("POLICYPROOF_AUTH_SECRET")
        if required and configured_secret is None:
            raise ValueError("POLICYPROOF_AUTH_SECRET is required when authentication is enabled")
        return cls(
            required=required,
            secret=configured_secret or "policyproof-development-secret-change-me",
            issuer=os.getenv("POLICYPROOF_AUTH_ISSUER", "policyproof"),
            token_ttl_seconds=int(os.getenv("POLICYPROOF_TOKEN_TTL_SECONDS", "3600")),
        )


def _b64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    padding = "=" * ((4 - len(value) % 4) % 4)
    try:
        decoded = base64.urlsafe_b64decode(value + padding)
    except Exception as error:
        raise AuthError("invalid base64url token component") from error
    if _b64url_encode(decoded) != value:
        raise AuthError("invalid non-canonical base64url token component")
    return decoded


class TokenService:
    """Small HMAC token service used for self-hosted deployments and tests.

    The wire format is deliberately JWT-compatible (HS256 header, JSON claims), but
    verification is implemented locally so the trust boundary does not depend on an
    authentication SDK. Deployments may replace this adapter with an OIDC gateway.
    """

    def __init__(self, settings: AuthSettings) -> None:
        if settings.required and settings.secret == "policyproof-development-secret-change-me":
            raise ValueError(
                "the development authentication secret cannot be used in required mode"
            )
        if settings.required and len(settings.secret.encode("utf-8")) < 32:
            raise ValueError("POLICYPROOF_AUTH_SECRET must contain at least 32 bytes")
        self.settings = settings

    def issue(
        self,
        *,
        user_id: str,
        tenant_id: str,
        roles: Iterable[Role],
        email: str | None = None,
        ttl_seconds: int | None = None,
        now: int | None = None,
    ) -> str:
        issued_at = int(time.time()) if now is None else now
        ttl = self.settings.token_ttl_seconds if ttl_seconds is None else ttl_seconds
        if ttl < 60 or ttl > 86_400:
            raise ValueError("ttl_seconds must be between 60 and 86400")
        role_values = [Role(role).value for role in roles]
        if not role_values:
            raise ValueError("at least one role is required")
        header = {"alg": "HS256", "typ": "JWT"}
        payload: dict[str, Any] = {
            "iss": self.settings.issuer,
            "sub": user_id,
            "tenant_id": tenant_id,
            "roles": role_values,
            "iat": issued_at,
            "exp": issued_at + ttl,
            "jti": f"tok_{secrets.token_hex(12)}",
        }
        if email is not None:
            payload["email"] = email
        encoded_header = _b64url_encode(
            json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        encoded_payload = _b64url_encode(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
        signature = hmac.new(
            self.settings.secret.encode("utf-8"), signing_input, hashlib.sha256
        ).digest()
        return f"{encoded_header}.{encoded_payload}.{_b64url_encode(signature)}"

    def verify(self, token: str, *, now: int | None = None) -> Principal:
        parts = token.split(".")
        if len(parts) != 3:
            raise AuthError("token must contain three components")
        encoded_header, encoded_payload, encoded_signature = parts
        signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
        expected = hmac.new(
            self.settings.secret.encode("utf-8"), signing_input, hashlib.sha256
        ).digest()
        supplied = _b64url_decode(encoded_signature)
        if not hmac.compare_digest(expected, supplied):
            raise AuthError("token signature is invalid")
        try:
            header = json.loads(_b64url_decode(encoded_header))
            payload = json.loads(_b64url_decode(encoded_payload))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AuthError("token JSON is invalid") from error
        if header != {"alg": "HS256", "typ": "JWT"}:
            raise AuthError("unsupported token header")
        if payload.get("iss") != self.settings.issuer:
            raise AuthError("token issuer is invalid")
        current = int(time.time()) if now is None else now
        try:
            issued_at = int(payload["iat"])
            expires_at = int(payload["exp"])
        except (KeyError, TypeError, ValueError) as error:
            raise AuthError("token timestamps are invalid") from error
        if issued_at > current + self.settings.clock_skew_seconds:
            raise AuthError("token was issued in the future")
        if expires_at < current - self.settings.clock_skew_seconds:
            raise AuthError("token has expired")
        try:
            return Principal(
                user_id=str(payload["sub"]),
                tenant_id=str(payload["tenant_id"]),
                roles=tuple(Role(item) for item in payload["roles"]),
                email=(None if payload.get("email") is None else str(payload["email"])),
                token_id=str(payload.get("jti") or ""),
                issued_at=issued_at,
                expires_at=expires_at,
            )
        except (KeyError, TypeError, ValueError) as error:
            raise AuthError("token claims are invalid") from error


def principal_for_disabled_auth() -> Principal:
    return Principal(
        user_id="development-user",
        tenant_id="default",
        roles=(Role.ADMIN,),
        email="development@policyproof.local",
        token_id="disabled-auth",
    )
