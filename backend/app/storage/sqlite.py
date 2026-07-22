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
from app.dsl.ast import Claim, PolicyModule
from app.dsl.hashes import module_semantic_hash
from app.dsl.typecheck import DSLValidationError, validate_module
from app.policy_builder.builds import (
    BuildStatus,
    PolicyBuild,
    SpanBuildJob,
    SpanJobStatus,
)
from app.policy_builder.composition import CompositionResult
from app.policy_builder.linting import Severity, lint_module
from app.verifier.bundles import VerificationBundle
from app.verifier.models import VerificationResult
from app.verifier.refinement import AnswerRefinementResult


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


@dataclass(frozen=True)
class StoredVerification:
    verification_id: str
    module: PolicyModule
    claim: Claim
    result: VerificationResult
    actor: str
    created_at: str


@dataclass(frozen=True)
class StoredRefinement:
    refinement_id: str
    model_id: str
    policy_semantic_hash: str
    question: str
    initial_answer: str
    result: AnswerRefinementResult
    actor: str
    created_at: str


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
        self._audit_chain_cache: bool | None = None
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
        CREATE TABLE IF NOT EXISTS policy_builds (
            build_id TEXT PRIMARY KEY,
            model_id TEXT NOT NULL,
            document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
            base_version_id TEXT NULL REFERENCES policy_versions(version_id),
            status TEXT NOT NULL,
            actor TEXT NOT NULL,
            composition_json TEXT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS policy_build_span_jobs (
            job_id TEXT PRIMARY KEY,
            build_id TEXT NOT NULL REFERENCES policy_builds(build_id) ON DELETE CASCADE,
            span_id TEXT NOT NULL REFERENCES source_spans(span_id) ON DELETE CASCADE,
            ordinal INTEGER NOT NULL,
            status TEXT NOT NULL,
            raw_output TEXT NULL,
            proposal_json TEXT NULL,
            diagnostics_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(build_id, span_id)
        );
        CREATE INDEX IF NOT EXISTS idx_build_span_jobs_build
            ON policy_build_span_jobs(build_id, ordinal);
        CREATE TABLE IF NOT EXISTS verifications (
            verification_id TEXT PRIMARY KEY,
            model_id TEXT NOT NULL,
            policy_semantic_hash TEXT NOT NULL,
            module_json TEXT NOT NULL,
            claim_json TEXT NOT NULL,
            result_json TEXT NOT NULL,
            actor TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS verification_bundles (
            bundle_id TEXT PRIMARY KEY,
            verification_id TEXT UNIQUE NOT NULL REFERENCES verifications(verification_id)
                ON DELETE CASCADE,
            bundle_hash TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS answer_refinements (
            refinement_id TEXT PRIMARY KEY,
            model_id TEXT NOT NULL,
            policy_semantic_hash TEXT NOT NULL,
            question TEXT NOT NULL,
            initial_answer TEXT NOT NULL,
            result_json TEXT NOT NULL,
            actor TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_answer_refinements_model
            ON answer_refinements(model_id, created_at DESC);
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

    def _append_audit_unlocked(
        self,
        *,
        event_type: str,
        actor: str,
        aggregate_type: str,
        aggregate_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Append one audit event while the repository lock and transaction are held."""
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
        self._audit_chain_cache = None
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
                        _canonical_json(dict(document.metadata)),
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
                self._append_audit_unlocked(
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
            self._append_audit_unlocked(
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
        return self._stored_policy_version_from_row(row)

    @staticmethod
    def _stored_policy_version_from_row(row: sqlite3.Row) -> StoredPolicyVersion:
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
                "SELECT * FROM policy_versions WHERE model_id = ? ORDER BY version_number DESC",
                (model_id,),
            ).fetchall()
        return [self._stored_policy_version_from_row(row) for row in rows]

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
            current = self._connection.execute(
                "SELECT status, model_id FROM policy_versions WHERE version_id = ?",
                (version_id,),
            ).fetchone()
            if current is None:
                raise StorageNotFoundError(version_id)
            if current["status"] != PolicyVersionStatus.DRAFT.value:
                raise PublicationError("policy version is no longer a publishable draft")
            self._connection.execute(
                "UPDATE policy_versions SET status = ? WHERE model_id = ? AND status = ?",
                (
                    PolicyVersionStatus.ARCHIVED.value,
                    version.model_id,
                    PolicyVersionStatus.PUBLISHED.value,
                ),
            )
            result = self._connection.execute(
                "UPDATE policy_versions SET status = ?, published_at = ? "
                "WHERE version_id = ? AND status = ?",
                (
                    PolicyVersionStatus.PUBLISHED.value,
                    published_at,
                    version_id,
                    PolicyVersionStatus.DRAFT.value,
                ),
            )
            if result.rowcount != 1:
                raise PublicationError("policy version changed during publication")
            self._append_audit_unlocked(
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

    def create_policy_build(
        self,
        *,
        model_id: str,
        document_id: str,
        actor: str,
        base_version_id: str | None = None,
    ) -> PolicyBuild:
        document = self.get_document(document_id)
        if base_version_id is not None:
            base = self.get_policy_version(base_version_id)
            if base.model_id != model_id:
                raise StorageConflictError("base version belongs to a different policy model")
        build_id = f"build_{uuid.uuid4().hex}"
        created_at = _utcnow()
        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO policy_builds
                   (build_id, model_id, document_id, base_version_id, status, actor,
                    composition_json, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)""",
                (
                    build_id,
                    model_id,
                    document_id,
                    base_version_id,
                    BuildStatus.PENDING.value,
                    actor,
                    created_at,
                    created_at,
                ),
            )
            self._connection.executemany(
                """INSERT INTO policy_build_span_jobs
                   (job_id, build_id, span_id, ordinal, status, raw_output,
                    proposal_json, diagnostics_json, updated_at)
                   VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, ?)""",
                [
                    (
                        f"bsj_{uuid.uuid4().hex}",
                        build_id,
                        span.span_id,
                        span.ordinal,
                        SpanJobStatus.PENDING.value,
                        "[]",
                        created_at,
                    )
                    for span in document.spans
                ],
            )
            self._append_audit_unlocked(
                event_type="POLICY_BUILD_CREATED",
                actor=actor,
                aggregate_type="POLICY_BUILD",
                aggregate_id=build_id,
                payload={
                    "model_id": model_id,
                    "document_id": document_id,
                    "base_version_id": base_version_id,
                    "span_job_count": len(document.spans),
                },
            )
        return self.get_policy_build(build_id)

    def get_policy_build(self, build_id: str) -> PolicyBuild:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM policy_builds WHERE build_id = ?",
                (build_id,),
            ).fetchone()
            if row is None:
                raise StorageNotFoundError(build_id)
            job_rows = self._connection.execute(
                "SELECT * FROM policy_build_span_jobs WHERE build_id = ? ORDER BY ordinal",
                (build_id,),
            ).fetchall()
        jobs = tuple(
            SpanBuildJob(
                job_id=item["job_id"],
                build_id=item["build_id"],
                span_id=item["span_id"],
                ordinal=item["ordinal"],
                status=SpanJobStatus(item["status"]),
                raw_output=item["raw_output"],
                proposal=(
                    None if item["proposal_json"] is None else json.loads(item["proposal_json"])
                ),
                diagnostics=tuple(json.loads(item["diagnostics_json"])),
                updated_at=item["updated_at"],
            )
            for item in job_rows
        )
        return PolicyBuild(
            build_id=row["build_id"],
            model_id=row["model_id"],
            document_id=row["document_id"],
            base_version_id=row["base_version_id"],
            status=BuildStatus(row["status"]),
            actor=row["actor"],
            jobs=jobs,
            composition=(
                None
                if row["composition_json"] is None
                else CompositionResult.model_validate_json(row["composition_json"])
            ),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def update_policy_build_span(
        self,
        *,
        build_id: str,
        span_id: str,
        status: SpanJobStatus,
        raw_output: str,
        proposal: dict[str, Any] | None,
        diagnostics: list[dict[str, Any]],
        actor: str,
    ) -> PolicyBuild:
        updated_at = _utcnow()
        with self._lock, self._connection:
            result = self._connection.execute(
                """UPDATE policy_build_span_jobs
                   SET status = ?, raw_output = ?, proposal_json = ?, diagnostics_json = ?,
                       updated_at = ?
                   WHERE build_id = ? AND span_id = ?""",
                (
                    status.value,
                    raw_output,
                    None if proposal is None else _canonical_json(proposal),
                    _canonical_json(diagnostics),
                    updated_at,
                    build_id,
                    span_id,
                ),
            )
            if result.rowcount != 1:
                raise StorageNotFoundError(f"{build_id}:{span_id}")
            statuses = [
                SpanJobStatus(item["status"])
                for item in self._connection.execute(
                    "SELECT status FROM policy_build_span_jobs WHERE build_id = ?",
                    (build_id,),
                ).fetchall()
            ]
            if statuses and all(item == SpanJobStatus.ACCEPTED for item in statuses):
                build_status = BuildStatus.READY_TO_COMPOSE
            elif any(
                item in {SpanJobStatus.REPAIR_REQUIRED, SpanJobStatus.FAILED} for item in statuses
            ):
                build_status = BuildStatus.REVIEW_REQUIRED
            else:
                build_status = BuildStatus.IN_PROGRESS
            self._connection.execute(
                "UPDATE policy_builds SET status = ?, updated_at = ? WHERE build_id = ?",
                (build_status.value, updated_at, build_id),
            )
            self._append_audit_unlocked(
                event_type="POLICY_BUILD_SPAN_UPDATED",
                actor=actor,
                aggregate_type="POLICY_BUILD",
                aggregate_id=build_id,
                payload={
                    "span_id": span_id,
                    "status": status.value,
                    "diagnostic_count": len(diagnostics),
                },
            )
        return self.get_policy_build(build_id)

    def save_policy_build_composition(
        self,
        *,
        build_id: str,
        composition: CompositionResult,
        status: BuildStatus,
        actor: str,
    ) -> PolicyBuild:
        updated_at = _utcnow()
        with self._lock, self._connection:
            result = self._connection.execute(
                """UPDATE policy_builds
                   SET status = ?, composition_json = ?, updated_at = ?
                   WHERE build_id = ?""",
                (status.value, composition.model_dump_json(), updated_at, build_id),
            )
            if result.rowcount != 1:
                raise StorageNotFoundError(build_id)
            self._append_audit_unlocked(
                event_type="POLICY_BUILD_COMPOSED",
                actor=actor,
                aggregate_type="POLICY_BUILD",
                aggregate_id=build_id,
                payload={
                    "status": status.value,
                    "policy_semantic_hash": module_semantic_hash(composition.module),
                    "conflict_count": len(composition.conflicts),
                    "merge_count": len(composition.applied_merges),
                },
            )
        return self.get_policy_build(build_id)

    def record_verification(
        self,
        *,
        module: PolicyModule,
        claim: Claim,
        result: VerificationResult,
        actor: str,
    ) -> StoredVerification:
        verification_id = f"ver_{uuid.uuid4().hex}"
        created_at = _utcnow()
        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO verifications
                   (verification_id, model_id, policy_semantic_hash, module_json,
                    claim_json, result_json, actor, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    verification_id,
                    module.module_id,
                    module_semantic_hash(module),
                    module.model_dump_json(),
                    claim.model_dump_json(),
                    result.model_dump_json(),
                    actor,
                    created_at,
                ),
            )
            self._append_audit_unlocked(
                event_type="VERIFICATION_RECORDED",
                actor=actor,
                aggregate_type="VERIFICATION",
                aggregate_id=verification_id,
                payload={
                    "model_id": module.module_id,
                    "claim_id": claim.claim_id,
                    "finding": result.finding.value,
                },
            )
        return self.get_verification(verification_id)

    def get_verification(self, verification_id: str) -> StoredVerification:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM verifications WHERE verification_id = ?",
                (verification_id,),
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(verification_id)
        return StoredVerification(
            verification_id=row["verification_id"],
            module=PolicyModule.model_validate_json(row["module_json"]),
            claim=Claim.model_validate_json(row["claim_json"]),
            result=VerificationResult.model_validate_json(row["result_json"]),
            actor=row["actor"],
            created_at=row["created_at"],
        )

    def save_verification_bundle(
        self,
        bundle: VerificationBundle,
        *,
        actor: str,
    ) -> VerificationBundle:
        bundle_id = f"vb_{bundle.bundle_hash[:24]}"
        with self._lock, self._connection:
            existing = self._connection.execute(
                "SELECT payload_json FROM verification_bundles WHERE verification_id = ?",
                (bundle.verification_id,),
            ).fetchone()
            if existing is None:
                self._connection.execute(
                    """INSERT INTO verification_bundles
                       (bundle_id, verification_id, bundle_hash, payload_json, created_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        bundle_id,
                        bundle.verification_id,
                        bundle.bundle_hash,
                        bundle.model_dump_json(),
                        bundle.created_at,
                    ),
                )
                self._append_audit_unlocked(
                    event_type="VERIFICATION_BUNDLE_CREATED",
                    actor=actor,
                    aggregate_type="VERIFICATION",
                    aggregate_id=bundle.verification_id,
                    payload={"bundle_id": bundle_id, "bundle_hash": bundle.bundle_hash},
                )
            else:
                stored = VerificationBundle.model_validate_json(existing["payload_json"])
                if stored.bundle_hash != bundle.bundle_hash:
                    raise StorageConflictError(
                        "verification already has a different immutable bundle"
                    )
                return stored
        return bundle

    def get_verification_bundle(self, verification_id: str) -> VerificationBundle:
        with self._lock:
            row = self._connection.execute(
                "SELECT payload_json FROM verification_bundles WHERE verification_id = ?",
                (verification_id,),
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(verification_id)
        return VerificationBundle.model_validate_json(row["payload_json"])

    def audit_chain_head(self) -> str | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
        return None if row is None else str(row["event_hash"])

    def record_refinement(
        self,
        *,
        module: PolicyModule,
        question: str,
        initial_answer: str,
        result: AnswerRefinementResult,
        actor: str,
    ) -> StoredRefinement:
        if result.policy_model_id != module.module_id:
            raise StorageConflictError("refinement result does not match the supplied policy model")
        refinement_id = f"ref_{uuid.uuid4().hex}"
        created_at = _utcnow()
        stored_result = result.model_copy(update={"refinement_id": refinement_id})
        policy_hash = module_semantic_hash(module)
        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO answer_refinements
                   (refinement_id, model_id, policy_semantic_hash, question, initial_answer,
                    result_json, actor, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    refinement_id,
                    module.module_id,
                    policy_hash,
                    question,
                    initial_answer,
                    stored_result.model_dump_json(),
                    actor,
                    created_at,
                ),
            )
            self._append_audit_unlocked(
                event_type="ANSWER_REFINEMENT_RECORDED",
                actor=actor,
                aggregate_type="ANSWER_REFINEMENT",
                aggregate_id=refinement_id,
                payload={
                    "model_id": module.module_id,
                    "policy_semantic_hash": policy_hash,
                    "status": stored_result.status.value,
                    "iterations": len(stored_result.iterations),
                },
            )
        return StoredRefinement(
            refinement_id=refinement_id,
            model_id=module.module_id,
            policy_semantic_hash=policy_hash,
            question=question,
            initial_answer=initial_answer,
            result=stored_result,
            actor=actor,
            created_at=created_at,
        )

    def get_refinement(self, refinement_id: str) -> StoredRefinement:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM answer_refinements WHERE refinement_id = ?",
                (refinement_id,),
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(refinement_id)
        return StoredRefinement(
            refinement_id=row["refinement_id"],
            model_id=row["model_id"],
            policy_semantic_hash=row["policy_semantic_hash"],
            question=row["question"],
            initial_answer=row["initial_answer"],
            result=AnswerRefinementResult.model_validate_json(row["result_json"]),
            actor=row["actor"],
            created_at=row["created_at"],
        )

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
            self._append_audit_unlocked(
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

    def verify_audit_chain(self, *, force: bool = False) -> bool:
        with self._lock:
            if self._audit_chain_cache is not None and not force:
                return self._audit_chain_cache
            rows = self._connection.execute(
                "SELECT * FROM audit_events ORDER BY sequence"
            ).fetchall()
        previous_hash: str | None = None
        for row in rows:
            if row["previous_hash"] != previous_hash:
                with self._lock:
                    self._audit_chain_cache = False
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
                with self._lock:
                    self._audit_chain_cache = False
                return False
            previous_hash = row["event_hash"]
        with self._lock:
            self._audit_chain_cache = True
        return True
