from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse

from app import __version__
from app.api.routes import router
from app.documents.structure import OCRProvider
from app.evaluation.paths import EvaluationPathSandbox
from app.llm.openai_provider import create_structured_output_provider_from_env
from app.llm.provider import StructuredOutputProvider
from app.observability.telemetry import metric_registry
from app.policy_builder.embedding_provider import create_embedding_backend_from_env
from app.policy_builder.retrieval import EmbeddingBackend
from app.security.auth import (
    AuthSettings,
    Permission,
    Role,
    TokenService,
    TokenVerifier,
)
from app.security.dependencies import require_permission
from app.security.middleware import (
    install_authentication_middleware,
    install_observability_middleware,
)
from app.security.oidc import OIDCSettings, OIDCTokenVerifier
from app.storage.factory import create_repository

logger = logging.getLogger(__name__)


def create_app(
    *,
    db_path: str | None = None,
    database_url: str | None = None,
    auth_required: bool | None = None,
    auth_secret: str | None = None,
    token_verifier: TokenVerifier | None = None,
    oidc_settings: OIDCSettings | None = None,
    embedding_backend: EmbeddingBackend | None = None,
    ocr_provider: OCRProvider | None = None,
    evaluation_root: str | Path | None = None,
    llm_provider: StructuredOutputProvider | None = None,
) -> FastAPI:
    settings = AuthSettings.from_env()
    if auth_required is not None or auth_secret is not None:
        settings = settings.model_copy(
            update={
                "required": settings.required if auth_required is None else auth_required,
                "secret": settings.secret if auth_secret is None else auth_secret,
            }
        )
    auth_mode = os.getenv("POLICYPROOF_AUTH_MODE", "hmac").casefold()
    token_service: TokenService | None = None
    if token_verifier is not None:
        verifier = token_verifier
    elif settings.required and (oidc_settings is not None or auth_mode == "oidc"):
        verifier = OIDCTokenVerifier(oidc_settings or OIDCSettings.from_env())
    else:
        token_service = TokenService(settings)
        verifier = token_service
    resolved_embedding_backend = embedding_backend or create_embedding_backend_from_env()
    resolved_llm_provider = (
        llm_provider
        if llm_provider is not None
        else create_structured_output_provider_from_env()
    )
    evaluation_paths = (
        EvaluationPathSandbox(Path(evaluation_root))
        if evaluation_root is not None
        else EvaluationPathSandbox.from_env()
    )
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
        application.state.token_verifier = verifier
        application.state.embedding_backend = resolved_embedding_backend
        application.state.ocr_provider = ocr_provider
        application.state.evaluation_paths = evaluation_paths
        application.state.llm_provider = resolved_llm_provider
        try:
            yield
        finally:
            initial_repository.close()

    application = FastAPI(
        title="PolicyProof",
        version=__version__,
        description=(
            "Typed policy DSL, solver-backed verification, tenant isolation, and operational controls."
        ),
        lifespan=lifespan,
    )
    application.state.repository = initial_repository
    application.state.auth_settings = settings
    application.state.token_service = token_service
    application.state.token_verifier = verifier
    application.state.embedding_backend = resolved_embedding_backend
    application.state.ocr_provider = ocr_provider
    application.state.evaluation_paths = evaluation_paths
    application.state.llm_provider = resolved_llm_provider

    install_authentication_middleware(
        application,
        settings=settings,
        token_service=verifier,
    )
    # Registered last so request IDs and metrics wrap authentication rejections.
    install_observability_middleware(application)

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
            headers={
                "X-Request-ID": getattr(request.state, "request_id", "request-unavailable")
            },
        )

    @application.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/review")

    @application.get("/review", include_in_schema=False)
    def review_ui() -> FileResponse:
        return FileResponse(Path(__file__).parent / "web" / "review.html")

    @application.get("/annotate", include_in_schema=False)
    def annotation_ui() -> FileResponse:
        return FileResponse(Path(__file__).parent / "web" / "annotate.html")

    @application.get(
        "/metrics",
        include_in_schema=False,
        dependencies=[Depends(require_permission(Permission.VIEW_METRICS))],
    )
    def metrics() -> PlainTextResponse:
        return PlainTextResponse(
            metric_registry.render_prometheus(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    return application


app = create_app()
