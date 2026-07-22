from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from app.api.routes import router
from app.storage.sqlite import SQLiteRepository

logger = logging.getLogger(__name__)


def create_app(*, db_path: str | None = None) -> FastAPI:
    resolved_db_path = (
        db_path if db_path is not None else os.getenv("POLICYPROOF_DB_PATH", ":memory:")
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        repository = SQLiteRepository(resolved_db_path)
        application.state.repository = repository
        try:
            yield
        finally:
            repository.close()

    application = FastAPI(
        title="PolicyProof",
        version="0.3.0",
        description=("Typed DSL, source-bound policy building, and solver-backed verification."),
        lifespan=lifespan,
    )
    application.include_router(router)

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

    return application


app = create_app()
