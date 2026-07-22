from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.documents.models import NormalizedDocument
from app.dsl.ast import PolicyModule
from app.dsl.hashes import module_semantic_hash
from app.dsl.typecheck import DSLValidationError, validate_module
from app.policy_builder.linting import Severity, lint_module


def _utcnow() -> str:
    return datetime.now(UTC).isoformat()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class PolicyVersionStatus(StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


@dataclass(frozen=True)
class StoredPolicyVersion:
    version_id: str
    model_id: str
    version_number: int
    status: PolicyVersionStatus
    semantic_hash: str
    module: PolicyModule
    parent_version_id: str | None
    actor: str
    note: str | None
    created_at: str
    published_at: str | None


class StorageConflictError(ValueError):
    pass


class StorageNotFoundError(KeyError):
    pass


class PublicationError(ValueError):
    pass


class SQLiteRepository:
    """Small deterministic persistence layer for the research vertical slice.

    PostgreSQL remains the production target. SQLite keeps the checkpoint runnable
    without infrastructure while preserving version and audit semantics.
    """

    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(self.path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def _init_schema(self) -> None:
        schema = """
        CREATE TABLE IF NOT EXISTS documents (
            document_id TEXT PRIMARY KEY,
            source_name TEXT NOT NULL,
            media_type TEXT NOT NULL,
            raw_sha256 TEXT NOT NULL,
            normalized_sha256 TEXT NOT NULL,
            normalized_text TEXT NOT NULL,
            metadata_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS source_spans (
            span_id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
            ordinal INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            UNIQUE(document_id, ordinal)
        );
        CREATE TABLE IF NOT EXISTS policy_models (
            model_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS policy_versions (
            version_id TEXT PRIMARY KEY,
            model_id TEXT NOT NULL REFERENCES policy_models(model_id) ON DELETE CASCADE,
            version_number INTEGER NOT NULL,
            status TEXT NOT NULL,
            semantic_hash TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            parent_version_id TEXT NULL REFERENCES policy_versions(version_id),
            actor TEXT NOT NULL,
            note TEXT NULL,
            created_at TEXT NOT NULL,
            published_at TEXT NULL,
            UNIQUE(model_id, version_number)
        );
        CREATE INDEX IF NOT EXISTS idx_policy_versions_model_status
            ON policy_versions(model_id, status, version_number DESC);
        CREATE TABLE IF NOT EXISTS translation_runs (
            run_id TEXT PRIMARY KEY,
            model_id TEXT NOT NULL,
            policy_semantic_hash TEXT NOT NULL,
            provider TEXT NOT NULL,
            model_name TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            request_json TEXT NOT NULL,
            response_json TEXT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit_events (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT UNIQUE NOT NULL,
            occurred_at TEXT NOT NULL,
            event_type TEXT NOT NULL,
            actor TEXT NOT NULL,
            aggregate_type TEXT NOT NULL,
            aggregate_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            previous_hash TEXT NULL,
            event_hash TEXT NOT NULL
        );
        """
        with self._lock, self._connection:
            self._connection.executescript(schema)

    def _append_audit(
        self,
        *,
        event_type: str,
        actor: str,
        aggregate_type: str,
        aggregate_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        previous = self._connection.execute(
            "SELECT event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        previous_hash = previous["event_hash"] if previous else None
        event_id = f"evt_{uuid.uuid4().hex}"
        occurred_at = _utcnow()
        payload_json = _canonical_json(payload)
        material = _canonical_json(
            {
                "event_id": event_id,
                "occurred_at": occurred_at,
                "event_type": event_type,
                "actor": actor,
                "aggregate_type": aggregate_type,
                "aggregate_id": aggregate_id,
                "payload": payload,
                "previous_hash": previous_hash,
            }
        )
        event_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()
        self._connection.execute(
            """INSERT INTO audit_events
               (event_id, occurred_at, event_type, actor, aggregate_type, aggregate_id,
                payload_json, previous_hash, event_hash)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_id,
                occurred_at,
                event_type,
                actor,
                aggregate_type,
                aggregate_id,
                payload_json,
                previous_hash,
                event_hash,
            ),
        )
        return {
            "event_id": event_id,
            "occurred_at": occurred_at,
            "event_hash": event_hash,
            "previous_hash": previous_hash,
        }

    def save_document(
        self, document: NormalizedDocument, *, actor: str = "SYSTEM"
    ) -> NormalizedDocument:
        with self._lock, self._connection:
            existing = self._connection.execute(
                "SELECT normalized_sha256 FROM documents WHERE document_id = ?",
                (document.document_id,),
            ).fetchone()
            if existing and existing["normalized_sha256"] != document.normalized_sha256:
                raise StorageConflictError(
                    f"document_id {document.document_id} already exists with different content"
                )
            if not existing:
                self._connection.execute(
                    """INSERT INTO documents
                       (document_id, source_name, media_type, raw_sha256, normalized_sha256,
                        normalized_text, metadata_json, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        document.document_id,
                        document.source_name,
                        document.media_type,
                        document.raw_sha256,
                        document.normalized_sha256,
                        document.normalized_text,
                        _canonical_json(document.metadata),
                        _utcnow(),
                    ),
                )
                self._connection.executemany(
                    "INSERT INTO source_spans (span_id, document_id, ordinal, payload_json) VALUES (?, ?, ?, ?)",
                    [
                        (
                            span.span_id,
                            document.document_id,
                            span.ordinal,
                            span.model_dump_json(),
                        )
                        for span in document.spans
                    ],
                )
                self._append_audit(
                    event_type="DOCUMENT_INGESTED",
                    actor=actor,
                    aggregate_type="DOCUMENT",
                    aggregate_id=document.document_id,
                    payload={
                        "normalized_sha256": document.normalized_sha256,
                        "span_count": len(document.spans),
                        "source_name": document.source_name,
                    },
                )
        return document

    def get_document(self, document_id: str) -> NormalizedDocument:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM documents WHERE document_id = ?", (document_id,)
            ).fetchone()
            if row is None:
                raise StorageNotFoundError(document_id)
            span_rows = self._connection.execute(
                "SELECT payload_json FROM source_spans WHERE document_id = ? ORDER BY ordinal",
                (document_id,),
            ).fetchall()
        payload = {
            "document_id": row["document_id"],
            "source_name": row["source_name"],
            "media_type": row["media_type"],
            "raw_sha256": row["raw_sha256"],
            "normalized_sha256": row["normalized_sha256"],
            "normalized_text": row["normalized_text"],
            "metadata": json.loads(row["metadata_json"]),
            "spans": [json.loads(item["payload_json"]) for item in span_rows],
        }
        return NormalizedDocument.model_validate(payload)

    def create_policy_version(
        self,
        module: PolicyModule,
        *,
        actor: str,
        note: str | None = None,
        parent_version_id: str | None = None,
    ) -> StoredPolicyVersion:
        validate_module(module)
        semantic_hash = module_semantic_hash(module)
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT OR IGNORE INTO policy_models (model_id, created_at) VALUES (?, ?)",
                (module.module_id, _utcnow()),
            )
            latest = self._connection.execute(
                "SELECT MAX(version_number) AS latest FROM policy_versions WHERE model_id = ?",
                (module.module_id,),
            ).fetchone()["latest"]
            version_number = int(latest or 0) + 1
            if parent_version_id is not None:
                parent = self._connection.execute(
                    "SELECT model_id FROM policy_versions WHERE version_id = ?",
                    (parent_version_id,),
                ).fetchone()
                if parent is None:
                    raise StorageNotFoundError(parent_version_id)
                if parent["model_id"] != module.module_id:
                    raise StorageConflictError("parent version belongs to a different policy model")
            version_id = f"pv_{uuid.uuid4().hex}"
            created_at = _utcnow()
            self._connection.execute(
                """INSERT INTO policy_versions
                   (version_id, model_id, version_number, status, semantic_hash, payload_json,
                    parent_version_id, actor, note, created_at, published_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)""",
                (
                    version_id,
                    module.module_id,
                    version_number,
                    PolicyVersionStatus.DRAFT.value,
                    semantic_hash,
                    module.model_dump_json(),
                    parent_version_id,
                    actor,
                    note,
                    created_at,
                ),
            )
            self._append_audit(
                event_type="POLICY_VERSION_CREATED",
                actor=actor,
                aggregate_type="POLICY_MODEL",
                aggregate_id=module.module_id,
                payload={
                    "version_id": version_id,
                    "version_number": version_number,
                    "semantic_hash": semantic_hash,
                    "parent_version_id": parent_version_id,
                },
            )
        return self.get_policy_version(version_id)

    def get_policy_version(self, version_id: str) -> StoredPolicyVersion:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM policy_versions WHERE version_id = ?", (version_id,)
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(version_id)
        return StoredPolicyVersion(
            version_id=row["version_id"],
            model_id=row["model_id"],
            version_number=row["version_number"],
            status=PolicyVersionStatus(row["status"]),
            semantic_hash=row["semantic_hash"],
            module=PolicyModule.model_validate_json(row["payload_json"]),
            parent_version_id=row["parent_version_id"],
            actor=row["actor"],
            note=row["note"],
            created_at=row["created_at"],
            published_at=row["published_at"],
        )

    def list_policy_versions(self, model_id: str) -> list[StoredPolicyVersion]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT version_id FROM policy_versions WHERE model_id = ? ORDER BY version_number DESC",
                (model_id,),
            ).fetchall()
        return [self.get_policy_version(row["version_id"]) for row in rows]

    def publish_policy_version(self, version_id: str, *, actor: str) -> StoredPolicyVersion:
        version = self.get_policy_version(version_id)
        try:
            validate_module(version.module, require_publishable=True)
        except DSLValidationError as error:
            raise PublicationError(f"policy version cannot be published: {error}") from error
        blocking = [item for item in lint_module(version.module) if item.severity == Severity.ERROR]
        if blocking:
            raise PublicationError(
                "policy version cannot be published: "
                + "; ".join(item.message for item in blocking)
            )
        published_at = _utcnow()
        with self._lock, self._connection:
            self._connection.execute(
                "UPDATE policy_versions SET status = ? WHERE model_id = ? AND status = ?",
                (
                    PolicyVersionStatus.ARCHIVED.value,
                    version.model_id,
                    PolicyVersionStatus.PUBLISHED.value,
                ),
            )
            self._connection.execute(
                "UPDATE policy_versions SET status = ?, published_at = ? WHERE version_id = ?",
                (PolicyVersionStatus.PUBLISHED.value, published_at, version_id),
            )
            self._append_audit(
                event_type="POLICY_VERSION_PUBLISHED",
                actor=actor,
                aggregate_type="POLICY_MODEL",
                aggregate_id=version.model_id,
                payload={
                    "version_id": version_id,
                    "version_number": version.version_number,
                    "semantic_hash": version.semantic_hash,
                },
            )
        return self.get_policy_version(version_id)

    def record_translation_run(
        self,
        *,
        model_id: str,
        policy_semantic_hash: str,
        provider: str,
        model_name: str,
        prompt_version: str,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any] | None,
        status: str,
        actor: str = "SYSTEM",
    ) -> str:
        run_id = f"tr_{uuid.uuid4().hex}"
        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO translation_runs
                   (run_id, model_id, policy_semantic_hash, provider, model_name,
                    prompt_version, request_json, response_json, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    model_id,
                    policy_semantic_hash,
                    provider,
                    model_name,
                    prompt_version,
                    _canonical_json(request_payload),
                    None if response_payload is None else _canonical_json(response_payload),
                    status,
                    _utcnow(),
                ),
            )
            self._append_audit(
                event_type="TRANSLATION_RUN_RECORDED",
                actor=actor,
                aggregate_type="TRANSLATION_RUN",
                aggregate_id=run_id,
                payload={
                    "model_id": model_id,
                    "provider": provider,
                    "model_name": model_name,
                    "prompt_version": prompt_version,
                    "status": status,
                },
            )
        return run_id

    def list_audit_events(
        self, *, aggregate_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM audit_events"
        params: list[Any] = []
        if aggregate_id is not None:
            query += " WHERE aggregate_id = ?"
            params.append(aggregate_id)
        query += " ORDER BY sequence DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._connection.execute(query, params).fetchall()
        return [
            {
                "sequence": row["sequence"],
                "event_id": row["event_id"],
                "occurred_at": row["occurred_at"],
                "event_type": row["event_type"],
                "actor": row["actor"],
                "aggregate_type": row["aggregate_type"],
                "aggregate_id": row["aggregate_id"],
                "payload": json.loads(row["payload_json"]),
                "previous_hash": row["previous_hash"],
                "event_hash": row["event_hash"],
            }
            for row in rows
        ]

    def verify_audit_chain(self) -> bool:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM audit_events ORDER BY sequence"
            ).fetchall()
        previous_hash: str | None = None
        for row in rows:
            if row["previous_hash"] != previous_hash:
                return False
            payload = json.loads(row["payload_json"])
            material = _canonical_json(
                {
                    "event_id": row["event_id"],
                    "occurred_at": row["occurred_at"],
                    "event_type": row["event_type"],
                    "actor": row["actor"],
                    "aggregate_type": row["aggregate_type"],
                    "aggregate_id": row["aggregate_id"],
                    "payload": payload,
                    "previous_hash": previous_hash,
                }
            )
            expected = hashlib.sha256(material.encode("utf-8")).hexdigest()
            if expected != row["event_hash"]:
                return False
            previous_hash = row["event_hash"]
        return True
