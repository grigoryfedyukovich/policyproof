from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse

from app.api.routes import router
from app.storage.sqlite import SQLiteRepository


def create_app(*, db_path: str | None = None) -> FastAPI:
    resolved_db_path = db_path if db_path is not None else os.getenv("POLICYPROOF_DB_PATH", ":memory:")

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        repository = SQLiteRepository(resolved_db_path)
        application.state.repository = repository
        try:
            yield
        finally:
            repository.close()

    application = FastAPI(
        title="PolicyProof",
        version="0.2.0",
        description="Typed DSL, source-bound policy building, and solver-backed verification.",
        lifespan=lifespan,
    )
    application.include_router(router)

    @application.get("/", include_in_schema=False)
    def root():
        return RedirectResponse(url="/review")

    @application.get("/review", include_in_schema=False)
    def review_ui():
        return FileResponse(Path(__file__).parent / "web" / "review.html")

    return application


app = create_app()
