from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app.observability.telemetry import (
    metric_registry,
    reset_request_context,
    set_request_context,
)
from app.security.auth import (
    AuthError,
    AuthSettings,
    Principal,
    Role,
    TokenVerifier,
    principal_for_disabled_auth,
)
from app.storage.tenant import TenantScopedRepository

RequestHandler = Callable[[Request], Awaitable[Response]]


def _request_id(request: Request) -> str:
    supplied = request.headers.get("X-Request-ID")
    if supplied and len(supplied) <= 128 and all(32 <= ord(char) <= 126 for char in supplied):
        return supplied
    return f"req_{uuid.uuid4().hex}"


def _rejection(
    request: Request,
    status_code: int,
    *,
    detail: str,
    error_code: str,
    authenticate: bool = False,
) -> JSONResponse:
    headers = {"X-Request-ID": getattr(request.state, "request_id", _request_id(request))}
    if authenticate:
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse(
        status_code=status_code,
        content={"detail": detail, "error_code": error_code},
        headers=headers,
    )


def install_authentication_middleware(
    application: FastAPI,
    *,
    settings: AuthSettings,
    token_service: TokenVerifier,
) -> None:
    """Install authentication, active-membership, and tenant-binding middleware.

    Authorization is intentionally not inferred from paths here. Every protected
    route declares its permission through ``require_permission``.
    """

    @application.middleware("http")
    async def authentication_middleware(
        request: Request,
        call_next: RequestHandler,
    ) -> Response:
        exempt = request.url.path in {"/", "/review", "/api/health"}
        principal: Principal | None = None
        if settings.required and not exempt:
            authorization = request.headers.get("Authorization", "")
            scheme, separator, token = authorization.partition(" ")
            if separator != " " or scheme.casefold() != "bearer" or not token:
                return _rejection(
                    request,
                    401,
                    detail="Bearer authentication is required.",
                    error_code="AUTH_REQUIRED",
                    authenticate=True,
                )
            try:
                principal = token_service.verify(token)
            except AuthError as error:
                return _rejection(
                    request,
                    401,
                    detail=str(error),
                    error_code="INVALID_TOKEN",
                    authenticate=True,
                )
        elif not exempt:
            principal = principal_for_disabled_auth()

        if principal is None:
            return await call_next(request)

        repository = request.app.state.repository
        with repository.request_scope(principal.tenant_id):
            if settings.required:
                if principal.token_id is not None and repository.is_token_revoked(
                    principal.token_id
                ):
                    return _rejection(
                        request,
                        401,
                        detail="Token has been revoked.",
                        error_code="TOKEN_REVOKED",
                        authenticate=True,
                    )
                membership = repository.get_tenant_membership(
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                )
                if membership is None or membership["disabled"]:
                    return _rejection(
                        request,
                        403,
                        detail="Tenant membership is inactive.",
                        error_code="MEMBERSHIP_REQUIRED",
                    )
                try:
                    allowed_roles = {Role(item) for item in membership["roles"]}
                except ValueError:
                    return _rejection(
                        request,
                        403,
                        detail="Tenant membership contains invalid roles.",
                        error_code="MEMBERSHIP_INVALID",
                    )
                if not set(principal.roles).issubset(allowed_roles):
                    return _rejection(
                        request,
                        403,
                        detail="Token roles exceed the active tenant membership.",
                        error_code="ROLE_MISMATCH",
                    )
            request.state.principal = principal
            request.state.tenant_repository = TenantScopedRepository(
                repository,
                principal.tenant_id,
            )
            return await call_next(request)


def install_observability_middleware(application: FastAPI) -> None:
    """Install request IDs, bounded HTTP metrics, and telemetry context."""

    @application.middleware("http")
    async def observability_middleware(
        request: Request,
        call_next: RequestHandler,
    ) -> Response:
        request_id = _request_id(request)
        request.state.request_id = request_id
        context_tokens = set_request_context(request_id=request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            duration = time.perf_counter() - started
            route = getattr(request.scope.get("route"), "path", request.url.path)
            labels = {
                "method": request.method,
                "route": str(route),
                "status": str(status_code),
            }
            metric_registry.increment("policyproof_http_requests", labels=labels)
            metric_registry.observe(
                "policyproof_http_request_duration_seconds",
                duration,
                labels=labels,
            )
            reset_request_context(context_tokens)
