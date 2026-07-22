from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse

from app.api.routes import router
from app.observability.telemetry import (
    metric_registry,
    reset_request_context,
    set_request_context,
)
from app.security.auth import (
    AuthError,
    AuthSettings,
    Permission,
    Principal,
    Role,
    TokenService,
    principal_for_disabled_auth,
)
from app.storage.factory import create_repository
from app.storage.tenant import TenantScopedRepository

logger = logging.getLogger(__name__)


def _required_permission(method: str, path: str) -> Permission:
    if method == "GET":
        if path.startswith("/api/audit-events"):
            return Permission.VIEW_AUDIT
        return Permission.READ
    if path.startswith("/api/build-jobs"):
        return Permission.RUN_WORKER
    if path.endswith("/publish"):
        return Permission.PUBLISH_POLICY
    if "/reviews" in path or "/test-suites" in path:
        return Permission.REVIEW_POLICY
    if path.startswith(("/api/verifications", "/api/evaluations")):
        return Permission.VERIFY
    if path.startswith("/api/tenants"):
        return Permission.MANAGE_TENANT
    return Permission.EDIT_POLICY


def create_app(
    *,
    db_path: str | None = None,
    database_url: str | None = None,
    auth_required: bool | None = None,
    auth_secret: str | None = None,
) -> FastAPI:
    settings = AuthSettings.from_env()
    if auth_required is not None or auth_secret is not None:
        settings = settings.model_copy(
            update={
                "required": settings.required if auth_required is None else auth_required,
                "secret": settings.secret if auth_secret is None else auth_secret,
            }
        )
    token_service = TokenService(settings)
    resolved_location = database_url or db_path
    initial_repository = create_repository(resolved_location)
    if not settings.required:
        initial_repository.create_tenant("default", name="Development tenant", actor="system")
        initial_repository.upsert_user(
            "development-user",
            email="development@policyproof.local",
            display_name="Development User",
            actor="system",
        )
        initial_repository.set_tenant_membership(
            tenant_id="default",
            user_id="development-user",
            roles=(Role.ADMIN.value,),
            actor="system",
        )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.repository = initial_repository
        application.state.auth_settings = settings
        application.state.token_service = token_service
        try:
            yield
        finally:
            initial_repository.close()

    application = FastAPI(
        title="PolicyProof",
        version="0.6.0",
        description=(
            "Typed policy DSL, solver-backed verification, tenant isolation, and operational controls."
        ),
        lifespan=lifespan,
    )
    application.state.repository = initial_repository
    application.state.auth_settings = settings
    application.state.token_service = token_service

    @application.middleware("http")
    async def operational_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        request_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex}"
        if len(request_id) > 128 or any(ord(char) < 32 for char in request_id):
            request_id = f"req_{uuid.uuid4().hex}"
        context_tokens = set_request_context(request_id=request_id)
        started = time.perf_counter()
        status_code = 500
        principal: Principal | None = None

        def reject(
            code: int,
            *,
            detail: str,
            error_code: str,
            authenticate: bool = False,
        ) -> JSONResponse:
            nonlocal status_code
            status_code = code
            headers = {"X-Request-ID": request_id}
            if authenticate:
                headers["WWW-Authenticate"] = "Bearer"
            return JSONResponse(
                status_code=code,
                content={"detail": detail, "error_code": error_code},
                headers=headers,
            )

        try:
            exempt = request.url.path in {"/", "/review", "/metrics", "/api/health"}
            if settings.required and not exempt:
                authorization = request.headers.get("Authorization", "")
                scheme, separator, token = authorization.partition(" ")
                if separator != " " or scheme.casefold() != "bearer" or not token:
                    return reject(
                        401,
                        detail="Bearer authentication is required.",
                        error_code="AUTH_REQUIRED",
                        authenticate=True,
                    )
                try:
                    principal = token_service.verify(token)
                except AuthError as error:
                    return reject(
                        401,
                        detail=str(error),
                        error_code="INVALID_TOKEN",
                        authenticate=True,
                    )
                membership = request.app.state.repository.get_tenant_membership(
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                )
                if membership is None or membership["disabled"]:
                    return reject(
                        403,
                        detail="Tenant membership is inactive.",
                        error_code="MEMBERSHIP_REQUIRED",
                    )
                try:
                    allowed_roles = {Role(item) for item in membership["roles"]}
                except ValueError:
                    return reject(
                        403,
                        detail="Tenant membership contains invalid roles.",
                        error_code="MEMBERSHIP_INVALID",
                    )
                if not set(principal.roles).issubset(allowed_roles):
                    return reject(
                        403,
                        detail="Token roles exceed the active tenant membership.",
                        error_code="ROLE_MISMATCH",
                    )
            elif not exempt:
                principal = principal_for_disabled_auth()

            if principal is not None:
                required = _required_permission(request.method, request.url.path)
                if not principal.allows(required):
                    return reject(
                        403,
                        detail=f"Permission {required.value} is required.",
                        error_code="PERMISSION_DENIED",
                    )
                request.state.principal = principal
                request.state.tenant_repository = TenantScopedRepository(
                    request.app.state.repository, principal.tenant_id
                )
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            duration = time.perf_counter() - started
            route = getattr(request.scope.get("route"), "path", request.url.path)
            status = str(status_code)
            metric_registry.increment(
                "policyproof_http_requests",
                labels={"method": request.method, "route": str(route), "status": status},
            )
            metric_registry.observe(
                "policyproof_http_request_duration_seconds",
                duration,
                labels={"method": request.method, "route": str(route), "status": status},
            )
            reset_request_context(context_tokens)

    application.include_router(router)

    def custom_openapi() -> dict[str, object]:
        if application.openapi_schema is not None:
            return application.openapi_schema
        schema = get_openapi(
            title=application.title,
            version=application.version,
            description=application.description,
            routes=application.routes,
        )
        components = schema.setdefault("components", {})
        security_schemes = components.setdefault("securitySchemes", {})
        security_schemes["BearerAuth"] = {"type": "http", "scheme": "bearer"}
        for path, operations in schema.get("paths", {}).items():
            if path == "/api/health" or not isinstance(operations, dict):
                continue
            for operation in operations.values():
                if isinstance(operation, dict) and "responses" in operation:
                    operation.setdefault("security", [{"BearerAuth": []}])
        application.openapi_schema = schema
        return schema

    application.openapi = custom_openapi  # type: ignore[method-assign]

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request,
        error: Exception,
    ) -> JSONResponse:
        logger.exception(
            "unhandled API error method=%s path=%s",
            request.method,
            request.url.path,
            exc_info=error,
        )
        return JSONResponse(
            status_code=500,
            content={
                "detail": "An internal server error occurred.",
                "error_code": "INTERNAL_SERVER_ERROR",
            },
        )

    @application.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/review")

    @application.get("/review", include_in_schema=False)
    def review_ui() -> FileResponse:
        return FileResponse(Path(__file__).parent / "web" / "review.html")

    @application.get("/metrics", include_in_schema=False)
    def metrics() -> PlainTextResponse:
        return PlainTextResponse(
            metric_registry.render_prometheus(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    return application


app = create_app()
