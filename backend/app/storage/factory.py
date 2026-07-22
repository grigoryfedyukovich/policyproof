from __future__ import annotations

import os

from app.storage.postgres import PostgresRepository
from app.storage.sqlite import SQLiteRepository


def create_repository(location: str | None = None) -> SQLiteRepository:
    resolved: str = (
        location
        or os.getenv("POLICYPROOF_DATABASE_URL")
        or os.getenv("POLICYPROOF_DB_PATH")
        or ":memory:"
    )
    if resolved.startswith(("postgres://", "postgresql://")):
        return PostgresRepository(resolved)
    if resolved.startswith("sqlite:///"):
        resolved = resolved.removeprefix("sqlite:///")
    return SQLiteRepository(resolved)
