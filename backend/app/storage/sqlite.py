from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.documents.models import NormalizedDocument
from app.documents.structure import StructuredDocument
from app.dsl.ast import Claim, PolicyModule
from app.dsl.hashes import module_semantic_hash
from app.dsl.typecheck import DSLValidationError, validate_module
from app.evaluation.annotation_ops import (
    AnnotationAssignment,
    AnnotationAssignmentStatus,
    AnnotationProject,
    AnnotationProjectProgress,
    AnnotationProjectStatus,
    build_adjudication_queue,
)
from app.evaluation.governance import BenchmarkCaseRef, CaseAdjudication, CaseAnnotation
from app.policy_builder.builds import (
    BuildStatus,
    PolicyBuild,
    SpanBuildJob,
    SpanJobStatus,
)
from app.policy_builder.composition import CompositionResult
from app.policy_builder.coverage import compute_source_coverage
from app.policy_builder.linting import LintFinding, Severity, lint_module
from app.policy_builder.publication import PublicationReadiness
from app.policy_builder.review import (
    ReviewDecision,
    ReviewDecisionKind,
    ReviewSummary,
    ReviewTargetKind,
    module_review_targets,
    summarize_reviews,
)
from app.policy_builder.testing import (
    PolicyTestCase,
    PolicyTestSuite,
    PolicyTestSuiteRun,
    PolicyTestSuiteStatus,
    run_policy_tests,
)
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


def _is_unique_constraint_error(error: Exception) -> bool:
    if isinstance(error, sqlite3.IntegrityError):
        return "UNIQUE" in str(error).upper() or "PRIMARY KEY" in str(error).upper()
    sqlstate = getattr(error, "sqlstate", None) or getattr(error, "pgcode", None)
    return sqlstate == "23505" or error.__class__.__name__ == "UniqueViolation"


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
        self._audit_verified_sequence = 0
        self._audit_verified_hash: str | None = None
        self._lint_cache: dict[str, tuple[LintFinding, ...]] = {}
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    @contextmanager
    def request_scope(
        self,
        tenant_id: str | None,
        *,
        bypass_rls: bool = False,
    ) -> Iterator[None]:
        """Repository request boundary.

        SQLite tenant isolation is enforced by ``TenantScopedRepository``. The
        PostgreSQL adapter overrides this hook to establish a transaction-local
        tenant for row-level-security policies.
        """

        del tenant_id, bypass_rls
        yield

    def _bind_generated_resource_unlocked(
        self,
        *,
        resource_type: str,
        resource_id: str,
    ) -> None:
        """Bind a generated root resource inside the current transaction.

        SQLite uses the explicit ``TenantScopedRepository`` facade and therefore
        does not need an internal pre-insert binding. PostgreSQL overrides this
        hook so row-level-security ``WITH CHECK`` policies can see the tenant
        binding before the protected root row is inserted.
        """

        del resource_type, resource_id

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
        CREATE TABLE IF NOT EXISTS document_structures (
            document_id TEXT PRIMARY KEY REFERENCES documents(document_id) ON DELETE CASCADE,
            parser_version TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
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
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            lease_owner TEXT NULL,
            lease_expires_at TEXT NULL,
            last_error TEXT NULL,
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
        CREATE TABLE IF NOT EXISTS policy_review_decisions (
            decision_id TEXT PRIMARY KEY,
            version_id TEXT NOT NULL REFERENCES policy_versions(version_id) ON DELETE CASCADE,
            target_kind TEXT NOT NULL,
            target_id TEXT NOT NULL,
            decision TEXT NOT NULL,
            reviewer TEXT NOT NULL,
            rationale TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_review_decisions_version_target
            ON policy_review_decisions(version_id, target_kind, target_id, created_at DESC);
        CREATE TABLE IF NOT EXISTS policy_test_suites (
            suite_id TEXT PRIMARY KEY,
            version_id TEXT NOT NULL REFERENCES policy_versions(version_id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            mandatory INTEGER NOT NULL,
            status TEXT NOT NULL,
            cases_json TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS policy_test_suite_runs (
            run_id TEXT PRIMARY KEY,
            suite_id TEXT NOT NULL REFERENCES policy_test_suites(suite_id) ON DELETE CASCADE,
            version_id TEXT NOT NULL REFERENCES policy_versions(version_id) ON DELETE CASCADE,
            results_json TEXT NOT NULL,
            passed INTEGER NOT NULL,
            runner TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_test_runs_suite_created
            ON policy_test_suite_runs(suite_id, created_at DESC);
        CREATE TABLE IF NOT EXISTS tenants (
            tenant_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            email TEXT NULL,
            display_name TEXT NULL,
            disabled INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tenant_memberships (
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            roles_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (tenant_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS revoked_tokens (
            token_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            expires_at INTEGER NOT NULL,
            revoked_at TEXT NOT NULL,
            actor TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expiry
            ON revoked_tokens(expires_at);
        CREATE TABLE IF NOT EXISTS resource_tenants (
            resource_type TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            PRIMARY KEY (resource_type, resource_id)
        );
        CREATE INDEX IF NOT EXISTS idx_resource_tenants_tenant
            ON resource_tenants(tenant_id, resource_type, resource_id);
        CREATE TABLE IF NOT EXISTS symbol_embeddings (
            model_id TEXT NOT NULL,
            policy_semantic_hash TEXT NOT NULL,
            symbol_id TEXT NOT NULL,
            embedding_model TEXT NOT NULL,
            dimensions INTEGER NOT NULL,
            vector_json TEXT NOT NULL,
            text_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (model_id, policy_semantic_hash, symbol_id, embedding_model)
        );
        CREATE TABLE IF NOT EXISTS annotation_projects (
            project_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            benchmark_root TEXT NOT NULL,
            corpus_root TEXT NOT NULL,
            benchmark_manifest_sha256 TEXT NOT NULL,
            source_corpus_manifest_sha256 TEXT NOT NULL,
            required_annotations_per_case INTEGER NOT NULL,
            status TEXT NOT NULL,
            case_count INTEGER NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS annotation_project_cases (
            project_id TEXT NOT NULL REFERENCES annotation_projects(project_id) ON DELETE CASCADE,
            case_id TEXT NOT NULL,
            source_case_id TEXT NOT NULL,
            split TEXT NOT NULL,
            domain_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            PRIMARY KEY (project_id, case_id)
        );
        CREATE INDEX IF NOT EXISTS idx_annotation_cases_project_split
            ON annotation_project_cases(project_id, split, domain_id, case_id);
        CREATE TABLE IF NOT EXISTS annotation_assignments (
            assignment_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES annotation_projects(project_id) ON DELETE CASCADE,
            case_id TEXT NOT NULL,
            annotator_id TEXT NOT NULL,
            status TEXT NOT NULL,
            assigned_at TEXT NOT NULL,
            completed_at TEXT NULL,
            UNIQUE(project_id, case_id, annotator_id),
            FOREIGN KEY(project_id, case_id) REFERENCES annotation_project_cases(project_id, case_id)
                ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_annotation_assignments_project_status
            ON annotation_assignments(project_id, status, annotator_id, case_id);
        CREATE TABLE IF NOT EXISTS benchmark_case_annotations (
            annotation_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES annotation_projects(project_id) ON DELETE CASCADE,
            assignment_id TEXT NOT NULL UNIQUE REFERENCES annotation_assignments(assignment_id)
                ON DELETE CASCADE,
            case_id TEXT NOT NULL,
            annotator_id TEXT NOT NULL,
            disposition TEXT NULL,
            label_fingerprint TEXT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(project_id, case_id, annotator_id)
        );
        CREATE INDEX IF NOT EXISTS idx_case_annotations_project_case
            ON benchmark_case_annotations(project_id, case_id, created_at);
        CREATE TABLE IF NOT EXISTS benchmark_case_adjudications (
            adjudication_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES annotation_projects(project_id) ON DELETE CASCADE,
            case_id TEXT NOT NULL,
            adjudicator_id TEXT NOT NULL,
            disposition TEXT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(project_id, case_id)
        );
        CREATE INDEX IF NOT EXISTS idx_case_adjudications_project_case
            ON benchmark_case_adjudications(project_id, case_id);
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
            self._ensure_column_unlocked(
                "policy_build_span_jobs", "attempts", "INTEGER NOT NULL DEFAULT 0"
            )
            self._ensure_column_unlocked(
                "policy_build_span_jobs", "max_attempts", "INTEGER NOT NULL DEFAULT 3"
            )
            self._ensure_column_unlocked("policy_build_span_jobs", "lease_owner", "TEXT NULL")
            self._ensure_column_unlocked("policy_build_span_jobs", "lease_expires_at", "TEXT NULL")
            self._ensure_column_unlocked("policy_build_span_jobs", "last_error", "TEXT NULL")
            self._ensure_column_unlocked("benchmark_case_annotations", "disposition", "TEXT NULL")
            self._ensure_column_unlocked(
                "benchmark_case_annotations", "label_fingerprint", "TEXT NULL"
            )
            self._ensure_column_unlocked("benchmark_case_adjudications", "disposition", "TEXT NULL")
            self._backfill_annotation_label_columns_unlocked()

    def _ensure_column_unlocked(self, table: str, column: str, definition: str) -> None:
        columns = {
            row["name"]
            for row in self._connection.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in columns:
            self._connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _backfill_annotation_label_columns_unlocked(self) -> None:
        annotation_rows = self._connection.execute(
            """SELECT annotation_id, payload_json FROM benchmark_case_annotations
               WHERE disposition IS NULL"""
        ).fetchall()
        for row in annotation_rows:
            annotation = CaseAnnotation.model_validate_json(row["payload_json"])
            self._connection.execute(
                """UPDATE benchmark_case_annotations
                   SET disposition = ?, label_fingerprint = ?
                   WHERE annotation_id = ?""",
                (
                    annotation.disposition.value,
                    annotation.label_fingerprint(),
                    row["annotation_id"],
                ),
            )
        adjudication_rows = self._connection.execute(
            """SELECT adjudication_id, payload_json FROM benchmark_case_adjudications
               WHERE disposition IS NULL"""
        ).fetchall()
        for row in adjudication_rows:
            adjudication = CaseAdjudication.model_validate_json(row["payload_json"])
            self._connection.execute(
                """UPDATE benchmark_case_adjudications SET disposition = ?
                   WHERE adjudication_id = ?""",
                (adjudication.disposition.value, row["adjudication_id"]),
            )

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
            self._bind_generated_resource_unlocked(
                resource_type="DOCUMENT", resource_id=document.document_id
            )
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

    def save_structured_document(
        self,
        structured: StructuredDocument,
        *,
        actor: str = "SYSTEM",
    ) -> StructuredDocument:
        self.save_document(structured.document, actor=actor)
        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO document_structures
                   (document_id, parser_version, payload_json, created_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(document_id) DO UPDATE SET
                     parser_version = excluded.parser_version,
                     payload_json = excluded.payload_json""",
                (
                    structured.document.document_id,
                    structured.parser_version,
                    structured.model_dump_json(),
                    _utcnow(),
                ),
            )
            self._append_audit_unlocked(
                event_type="DOCUMENT_STRUCTURE_EXTRACTED",
                actor=actor,
                aggregate_type="DOCUMENT",
                aggregate_id=structured.document.document_id,
                payload={
                    "parser": structured.parser.value,
                    "parser_version": structured.parser_version,
                    "section_count": len(structured.sections),
                    "table_count": len(structured.tables),
                    "reference_count": len(structured.cross_references),
                    "gap_count": len(structured.gaps),
                },
            )
        return structured

    def get_structured_document(self, document_id: str) -> StructuredDocument:
        with self._lock:
            row = self._connection.execute(
                "SELECT payload_json FROM document_structures WHERE document_id = ?",
                (document_id,),
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(document_id)
        return StructuredDocument.model_validate_json(row["payload_json"])

    def list_documents(self, *, limit: int = 100) -> list[dict[str, Any]]:
        if limit < 1 or limit > 10_000:
            raise ValueError("limit must be between 1 and 10000")
        with self._lock:
            rows = self._connection.execute(
                """SELECT d.document_id, d.source_name, d.media_type, d.normalized_sha256,
                          d.created_at, COUNT(s.span_id) AS span_count,
                          ds.parser_version
                   FROM documents d
                   LEFT JOIN source_spans s ON s.document_id = d.document_id
                   LEFT JOIN document_structures ds ON ds.document_id = d.document_id
                   GROUP BY d.document_id
                   ORDER BY d.created_at DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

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
        with self._lock, self._connection:
            version_id = self._create_policy_version_unlocked(
                module,
                actor=actor,
                note=note,
                parent_version_id=parent_version_id,
            )
        return self.get_policy_version(version_id)

    def _create_policy_version_unlocked(
        self,
        module: PolicyModule,
        *,
        actor: str,
        note: str | None = None,
        parent_version_id: str | None = None,
    ) -> str:
        """Insert a version inside an already-open repository transaction."""
        semantic_hash = module_semantic_hash(module)
        self._bind_generated_resource_unlocked(
            resource_type="POLICY_MODEL", resource_id=module.module_id
        )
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
        self._bind_generated_resource_unlocked(
            resource_type="POLICY_VERSION", resource_id=version_id
        )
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
        return version_id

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

    def record_review_decision(
        self,
        *,
        version_id: str,
        target_kind: ReviewTargetKind,
        target_id: str,
        decision: ReviewDecisionKind,
        reviewer: str,
        rationale: str,
    ) -> ReviewDecision:
        version = self.get_policy_version(version_id)
        valid_targets = set(module_review_targets(version.module))
        if (
            target_kind != ReviewTargetKind.POLICY_VERSION
            and (target_kind, target_id) not in valid_targets
        ):
            raise StorageNotFoundError(f"review target {target_kind}:{target_id}")
        if target_kind == ReviewTargetKind.POLICY_VERSION and target_id != version_id:
            raise StorageConflictError("policy-version review target must equal version_id")
        if not reviewer.strip() or reviewer.strip().upper() in {"UNKNOWN", "SYSTEM"}:
            raise ValueError("reviewer must identify a human or accountable service principal")
        if not rationale.strip():
            raise ValueError("review rationale is required")
        record = ReviewDecision(
            decision_id=f"review_{uuid.uuid4().hex}",
            version_id=version_id,
            target_kind=target_kind,
            target_id=target_id,
            decision=decision,
            reviewer=reviewer.strip(),
            rationale=rationale.strip(),
            created_at=_utcnow(),
        )
        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO policy_review_decisions
                   (decision_id, version_id, target_kind, target_id, decision,
                    reviewer, rationale, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    record.decision_id,
                    record.version_id,
                    record.target_kind.value,
                    record.target_id,
                    record.decision.value,
                    record.reviewer,
                    record.rationale,
                    record.created_at,
                ),
            )
            self._append_audit_unlocked(
                event_type="POLICY_REVIEW_DECIDED",
                actor=record.reviewer,
                aggregate_type="POLICY_VERSION",
                aggregate_id=version_id,
                payload=record.model_dump(mode="json"),
            )
        return record

    def list_review_decisions(self, version_id: str) -> list[ReviewDecision]:
        self.get_policy_version(version_id)
        with self._lock:
            rows = self._connection.execute(
                """SELECT * FROM policy_review_decisions
                   WHERE version_id = ? ORDER BY created_at, decision_id""",
                (version_id,),
            ).fetchall()
        return [
            ReviewDecision(
                decision_id=row["decision_id"],
                version_id=row["version_id"],
                target_kind=ReviewTargetKind(row["target_kind"]),
                target_id=row["target_id"],
                decision=ReviewDecisionKind(row["decision"]),
                reviewer=row["reviewer"],
                rationale=row["rationale"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def get_review_summary(self, version_id: str) -> ReviewSummary:
        version = self.get_policy_version(version_id)
        return summarize_reviews(
            version_id=version_id,
            module=version.module,
            decisions=self.list_review_decisions(version_id),
        )

    def create_policy_test_suite(
        self,
        *,
        version_id: str,
        name: str,
        cases: tuple[PolicyTestCase, ...],
        created_by: str,
        mandatory: bool = True,
        activate: bool = False,
    ) -> PolicyTestSuite:
        self.get_policy_version(version_id)
        if not name.strip():
            raise ValueError("test suite name is required")
        if not cases:
            raise ValueError("test suite requires at least one case")
        test_ids = [case.test_id for case in cases]
        if len(test_ids) != len(set(test_ids)):
            raise ValueError("test IDs must be unique within a suite")
        suite = PolicyTestSuite(
            suite_id=f"suite_{uuid.uuid4().hex}",
            version_id=version_id,
            name=name.strip(),
            mandatory=mandatory,
            status=(PolicyTestSuiteStatus.ACTIVE if activate else PolicyTestSuiteStatus.DRAFT),
            cases=cases,
            created_by=created_by,
            created_at=_utcnow(),
        )
        with self._lock, self._connection:
            self._bind_generated_resource_unlocked(
                resource_type="POLICY_TEST_SUITE", resource_id=suite.suite_id
            )
            self._connection.execute(
                """INSERT INTO policy_test_suites
                   (suite_id, version_id, name, mandatory, status, cases_json,
                    created_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    suite.suite_id,
                    suite.version_id,
                    suite.name,
                    int(suite.mandatory),
                    suite.status.value,
                    _canonical_json([case.model_dump(mode="json") for case in suite.cases]),
                    suite.created_by,
                    suite.created_at,
                ),
            )
            self._append_audit_unlocked(
                event_type="POLICY_TEST_SUITE_CREATED",
                actor=created_by,
                aggregate_type="POLICY_VERSION",
                aggregate_id=version_id,
                payload={
                    "suite_id": suite.suite_id,
                    "mandatory": mandatory,
                    "status": suite.status.value,
                    "case_count": len(cases),
                },
            )
        return suite

    @staticmethod
    def _policy_test_suite_from_row(row: sqlite3.Row) -> PolicyTestSuite:
        return PolicyTestSuite(
            suite_id=row["suite_id"],
            version_id=row["version_id"],
            name=row["name"],
            mandatory=bool(row["mandatory"]),
            status=PolicyTestSuiteStatus(row["status"]),
            cases=tuple(
                PolicyTestCase.model_validate(item) for item in json.loads(row["cases_json"])
            ),
            created_by=row["created_by"],
            created_at=row["created_at"],
        )

    def list_policy_test_suites(self, version_id: str) -> list[PolicyTestSuite]:
        self.get_policy_version(version_id)
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM policy_test_suites WHERE version_id = ? ORDER BY created_at",
                (version_id,),
            ).fetchall()
        return [self._policy_test_suite_from_row(row) for row in rows]

    def set_policy_test_suite_status(
        self,
        *,
        suite_id: str,
        status: PolicyTestSuiteStatus,
        actor: str,
    ) -> PolicyTestSuite:
        with self._lock, self._connection:
            result = self._connection.execute(
                "UPDATE policy_test_suites SET status = ? WHERE suite_id = ?",
                (status.value, suite_id),
            )
            if result.rowcount != 1:
                raise StorageNotFoundError(suite_id)
            row = self._connection.execute(
                "SELECT * FROM policy_test_suites WHERE suite_id = ?",
                (suite_id,),
            ).fetchone()
            assert row is not None
            self._append_audit_unlocked(
                event_type="POLICY_TEST_SUITE_STATUS_CHANGED",
                actor=actor,
                aggregate_type="POLICY_VERSION",
                aggregate_id=row["version_id"],
                payload={"suite_id": suite_id, "status": status.value},
            )
        return self._policy_test_suite_from_row(row)

    def run_policy_test_suite(
        self,
        *,
        suite_id: str,
        runner: str,
        timeout_ms: int = 2_000,
    ) -> PolicyTestSuiteRun:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM policy_test_suites WHERE suite_id = ?",
                (suite_id,),
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(suite_id)
        suite = self._policy_test_suite_from_row(row)
        version = self.get_policy_version(suite.version_id)
        results = run_policy_tests(version.module, list(suite.cases), timeout_ms=timeout_ms)
        run = PolicyTestSuiteRun(
            run_id=f"testrun_{uuid.uuid4().hex}",
            suite_id=suite_id,
            version_id=suite.version_id,
            results=results,
            passed=all(result.passed for result in results),
            runner=runner,
            created_at=_utcnow(),
        )
        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO policy_test_suite_runs
                   (run_id, suite_id, version_id, results_json, passed, runner, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    run.run_id,
                    run.suite_id,
                    run.version_id,
                    _canonical_json([item.model_dump(mode="json") for item in run.results]),
                    int(run.passed),
                    run.runner,
                    run.created_at,
                ),
            )
            self._append_audit_unlocked(
                event_type="POLICY_TEST_SUITE_RUN",
                actor=runner,
                aggregate_type="POLICY_VERSION",
                aggregate_id=suite.version_id,
                payload={
                    "suite_id": suite_id,
                    "run_id": run.run_id,
                    "passed": run.passed,
                    "case_count": len(run.results),
                },
            )
        return run

    @staticmethod
    def _policy_test_run_from_row(row: Any) -> PolicyTestSuiteRun:
        from app.policy_builder.testing import PolicyTestResult

        return PolicyTestSuiteRun(
            run_id=row["run_id"],
            suite_id=row["suite_id"],
            version_id=row["version_id"],
            results=tuple(
                PolicyTestResult.model_validate(item) for item in json.loads(row["results_json"])
            ),
            passed=bool(row["passed"]),
            runner=row["runner"],
            created_at=row["created_at"],
        )

    def get_latest_policy_test_run(self, suite_id: str) -> PolicyTestSuiteRun | None:
        return self.get_latest_policy_test_runs((suite_id,)).get(suite_id)

    def get_latest_policy_test_runs(
        self, suite_ids: tuple[str, ...]
    ) -> dict[str, PolicyTestSuiteRun]:
        if not suite_ids:
            return {}
        placeholders = ",".join("?" for _ in suite_ids)
        with self._lock:
            rows = self._connection.execute(
                f"""SELECT * FROM (
                        SELECT r.*, ROW_NUMBER() OVER (
                            PARTITION BY suite_id
                            ORDER BY created_at DESC, run_id DESC
                        ) AS row_rank
                        FROM policy_test_suite_runs AS r
                        WHERE suite_id IN ({placeholders})
                    ) AS ranked
                    WHERE row_rank = 1""",
                suite_ids,
            ).fetchall()
        return {row["suite_id"]: self._policy_test_run_from_row(row) for row in rows}

    def _lint_module_cached(self, module: PolicyModule) -> tuple[LintFinding, ...]:
        semantic_hash = module_semantic_hash(module)
        with self._lock:
            cached = self._lint_cache.get(semantic_hash)
        if cached is not None:
            return cached
        findings = tuple(lint_module(module))
        with self._lock:
            return self._lint_cache.setdefault(semantic_hash, findings)

    def assess_publication_readiness(
        self,
        version_id: str,
        *,
        require_review_decisions: bool = True,
        require_tests: bool = True,
        minimum_source_coverage: float = 0.95,
    ) -> PublicationReadiness:
        version = self.get_policy_version(version_id)
        lint_findings = self._lint_module_cached(version.module)
        blocking = [item.message for item in lint_findings if item.severity == Severity.ERROR]
        warnings = [item.message for item in lint_findings if item.severity != Severity.ERROR]
        try:
            validate_module(version.module, require_publishable=True)
        except DSLValidationError as error:
            blocking.append(str(error))
        review_summary = self.get_review_summary(version_id)
        if require_review_decisions and not review_summary.publishable:
            blocking.append("Persisted review approvals are incomplete.")

        coverage_reports = []
        for document_id in version.module.source_document_ids:
            try:
                document = self.get_document(document_id)
            except StorageNotFoundError:
                blocking.append(f"Source document {document_id} is not stored.")
                continue
            report = compute_source_coverage(
                document,
                version.module,
                minimum_accounted_ratio=minimum_source_coverage,
            )
            coverage_reports.append(report)
            if not report.default_publication_gate_passed:
                blocking.append(
                    f"Source coverage for {document_id} is {report.accounted_ratio:.3f}, below {minimum_source_coverage:.3f}."
                )

        mandatory_suites = [
            suite
            for suite in self.list_policy_test_suites(version_id)
            if suite.mandatory and suite.status == PolicyTestSuiteStatus.ACTIVE
        ]
        latest_runs = self.get_latest_policy_test_runs(
            tuple(suite.suite_id for suite in mandatory_suites)
        )
        passing = 0
        for suite in mandatory_suites:
            latest = latest_runs.get(suite.suite_id)
            if latest is not None and latest.passed:
                passing += 1
            else:
                blocking.append(f"Mandatory suite {suite.suite_id} lacks a passing latest run.")
        if require_tests and not mandatory_suites:
            blocking.append("No active mandatory policy test suite exists.")
        return PublicationReadiness(
            version_id=version_id,
            publishable=not blocking,
            blocking_reasons=tuple(dict.fromkeys(blocking)),
            warnings=tuple(dict.fromkeys(warnings)),
            lint_findings=lint_findings,
            review_summary=review_summary,
            source_coverage=tuple(coverage_reports),
            mandatory_suite_count=len(mandatory_suites),
            passing_mandatory_suite_count=passing,
        )

    def publish_policy_version(
        self,
        version_id: str,
        *,
        actor: str,
        require_review_decisions: bool = False,
        require_tests: bool = False,
    ) -> StoredPolicyVersion:
        version = self.get_policy_version(version_id)
        try:
            validate_module(version.module, require_publishable=True)
        except DSLValidationError as error:
            raise PublicationError(f"policy version cannot be published: {error}") from error
        blocking = [
            item
            for item in self._lint_module_cached(version.module)
            if item.severity == Severity.ERROR
        ]
        if blocking:
            raise PublicationError(
                "policy version cannot be published: "
                + "; ".join(item.message for item in blocking)
            )
        review_summary = self.get_review_summary(version_id)
        if require_review_decisions and not review_summary.publishable:
            raise PublicationError(
                "policy version cannot be published: persisted review approvals are incomplete"
            )
        mandatory_suites = [
            suite
            for suite in self.list_policy_test_suites(version_id)
            if suite.mandatory and suite.status == PolicyTestSuiteStatus.ACTIVE
        ]
        if require_tests and not mandatory_suites:
            raise PublicationError(
                "policy version cannot be published: no active mandatory policy test suite"
            )
        latest_runs = self.get_latest_policy_test_runs(
            tuple(suite.suite_id for suite in mandatory_suites)
        )
        for suite in mandatory_suites:
            latest_run = latest_runs.get(suite.suite_id)
            if latest_run is None or not latest_run.passed:
                raise PublicationError(
                    f"policy version cannot be published: mandatory suite {suite.suite_id} has no passing latest run"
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
                    "persisted_review_gate": require_review_decisions,
                    "review_approved_count": review_summary.approved_count,
                    "mandatory_suite_count": len(mandatory_suites),
                    "test_gate": require_tests,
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
            self._bind_generated_resource_unlocked(
                resource_type="POLICY_MODEL", resource_id=model_id
            )
            self._bind_generated_resource_unlocked(
                resource_type="POLICY_BUILD", resource_id=build_id
            )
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
                    proposal_json, diagnostics_json, attempts, max_attempts,
                    lease_owner, lease_expires_at, last_error, updated_at)
                   VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, 0, 3, NULL, NULL, NULL, ?)""",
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
                attempts=item["attempts"],
                max_attempts=item["max_attempts"],
                lease_owner=item["lease_owner"],
                lease_expires_at=item["lease_expires_at"],
                last_error=item["last_error"],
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

    @staticmethod
    def _span_job_from_row(row: sqlite3.Row) -> SpanBuildJob:
        return SpanBuildJob(
            job_id=row["job_id"],
            build_id=row["build_id"],
            span_id=row["span_id"],
            ordinal=row["ordinal"],
            status=SpanJobStatus(row["status"]),
            raw_output=row["raw_output"],
            proposal=None if row["proposal_json"] is None else json.loads(row["proposal_json"]),
            diagnostics=tuple(json.loads(row["diagnostics_json"])),
            attempts=row["attempts"],
            max_attempts=row["max_attempts"],
            lease_owner=row["lease_owner"],
            lease_expires_at=row["lease_expires_at"],
            last_error=row["last_error"],
            updated_at=row["updated_at"],
        )

    def get_span_job(self, job_id: str) -> SpanBuildJob:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM policy_build_span_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(job_id)
        return self._span_job_from_row(row)

    def lease_next_span_job(
        self,
        *,
        worker_id: str,
        lease_seconds: int = 60,
        build_id: str | None = None,
    ) -> SpanBuildJob | None:
        if not worker_id.strip():
            raise ValueError("worker_id is required")
        if lease_seconds < 5 or lease_seconds > 3_600:
            raise ValueError("lease_seconds must be between 5 and 3600")
        now = _utcnow()
        expires = (datetime.now(UTC) + timedelta(seconds=lease_seconds)).isoformat()
        with self._lock, self._connection:
            self._connection.execute(
                """UPDATE policy_build_span_jobs
                   SET status = ?, lease_owner = NULL, lease_expires_at = NULL,
                       last_error = COALESCE(last_error, 'lease expired'), updated_at = ?
                   WHERE status = ? AND lease_expires_at <= ? AND attempts < max_attempts""",
                (
                    SpanJobStatus.RETRY_PENDING.value,
                    now,
                    SpanJobStatus.LEASED.value,
                    now,
                ),
            )
            self._connection.execute(
                """UPDATE policy_build_span_jobs
                   SET status = ?, lease_owner = NULL, lease_expires_at = NULL,
                       last_error = COALESCE(last_error, 'maximum attempts exceeded'), updated_at = ?
                   WHERE status = ? AND lease_expires_at <= ? AND attempts >= max_attempts""",
                (
                    SpanJobStatus.DEAD_LETTER.value,
                    now,
                    SpanJobStatus.LEASED.value,
                    now,
                ),
            )
            self._connection.execute(
                """UPDATE policy_builds
                   SET status = ?, updated_at = ?
                   WHERE build_id IN (
                       SELECT DISTINCT build_id FROM policy_build_span_jobs WHERE status = ?
                   ) AND status != ?""",
                (
                    BuildStatus.FAILED.value,
                    now,
                    SpanJobStatus.DEAD_LETTER.value,
                    BuildStatus.FAILED.value,
                ),
            )
            parameters: list[Any] = [
                SpanJobStatus.PENDING.value,
                SpanJobStatus.RETRY_PENDING.value,
            ]
            where_build = ""
            if build_id is not None:
                where_build = " AND build_id = ?"
                parameters.append(build_id)
            row = self._connection.execute(
                f"""SELECT * FROM policy_build_span_jobs
                    WHERE status IN (?, ?) {where_build}
                      AND attempts < max_attempts
                    ORDER BY build_id, ordinal
                    LIMIT 1""",
                tuple(parameters),
            ).fetchone()
            if row is None:
                return None
            result = self._connection.execute(
                """UPDATE policy_build_span_jobs
                   SET status = ?, attempts = attempts + 1, lease_owner = ?,
                       lease_expires_at = ?, updated_at = ?
                   WHERE job_id = ? AND status IN (?, ?)""",
                (
                    SpanJobStatus.LEASED.value,
                    worker_id,
                    expires,
                    now,
                    row["job_id"],
                    SpanJobStatus.PENDING.value,
                    SpanJobStatus.RETRY_PENDING.value,
                ),
            )
            if result.rowcount != 1:
                return None
            self._connection.execute(
                "UPDATE policy_builds SET status = ?, updated_at = ? WHERE build_id = ?",
                (BuildStatus.IN_PROGRESS.value, now, row["build_id"]),
            )
            self._append_audit_unlocked(
                event_type="POLICY_BUILD_SPAN_LEASED",
                actor=worker_id,
                aggregate_type="POLICY_BUILD",
                aggregate_id=row["build_id"],
                payload={
                    "job_id": row["job_id"],
                    "span_id": row["span_id"],
                    "lease_expires_at": expires,
                },
            )
        return self.get_span_job(row["job_id"])

    def heartbeat_span_job(
        self,
        *,
        job_id: str,
        worker_id: str,
        lease_seconds: int = 60,
    ) -> SpanBuildJob:
        if lease_seconds < 5 or lease_seconds > 3_600:
            raise ValueError("lease_seconds must be between 5 and 3600")
        now = _utcnow()
        expires = (datetime.now(UTC) + timedelta(seconds=lease_seconds)).isoformat()
        with self._lock, self._connection:
            result = self._connection.execute(
                """UPDATE policy_build_span_jobs
                   SET lease_expires_at = ?, updated_at = ?
                   WHERE job_id = ? AND status = ? AND lease_owner = ? AND lease_expires_at > ?""",
                (
                    expires,
                    now,
                    job_id,
                    SpanJobStatus.LEASED.value,
                    worker_id,
                    now,
                ),
            )
            if result.rowcount != 1:
                raise StorageConflictError(
                    "span job lease is missing, expired, or owned by another worker"
                )
        return self.get_span_job(job_id)

    def fail_span_job(
        self,
        *,
        job_id: str,
        worker_id: str,
        error: str,
        actor: str,
    ) -> SpanBuildJob:
        now = _utcnow()
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT * FROM policy_build_span_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            if row is None:
                raise StorageNotFoundError(job_id)
            if row["status"] != SpanJobStatus.LEASED.value or row["lease_owner"] != worker_id:
                raise StorageConflictError("span job is not leased by this worker")
            next_status = (
                SpanJobStatus.DEAD_LETTER
                if row["attempts"] >= row["max_attempts"]
                else SpanJobStatus.RETRY_PENDING
            )
            self._connection.execute(
                """UPDATE policy_build_span_jobs
                   SET status = ?, lease_owner = NULL, lease_expires_at = NULL,
                       last_error = ?, updated_at = ? WHERE job_id = ?""",
                (next_status.value, error[:10_000], now, job_id),
            )
            if next_status == SpanJobStatus.DEAD_LETTER:
                self._connection.execute(
                    "UPDATE policy_builds SET status = ?, updated_at = ? WHERE build_id = ?",
                    (BuildStatus.FAILED.value, now, row["build_id"]),
                )
            self._append_audit_unlocked(
                event_type="POLICY_BUILD_SPAN_FAILED",
                actor=actor,
                aggregate_type="POLICY_BUILD",
                aggregate_id=row["build_id"],
                payload={
                    "job_id": job_id,
                    "span_id": row["span_id"],
                    "status": next_status.value,
                    "attempts": row["attempts"],
                    "error": error[:1_000],
                },
            )
        return self.get_span_job(job_id)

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
                       lease_owner = NULL, lease_expires_at = NULL, last_error = NULL,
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
            elif any(item == SpanJobStatus.DEAD_LETTER for item in statuses):
                build_status = BuildStatus.FAILED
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
        expected_hash = module_semantic_hash(module)
        if result.policy_model_id != module.module_id:
            raise StorageConflictError(
                "verification result does not match the supplied policy model"
            )
        if result.claim_id != claim.claim_id:
            raise StorageConflictError("verification result does not match the supplied claim")
        if result.policy_semantic_hash != expected_hash:
            raise StorageConflictError("verification result policy hash does not match the module")
        verification_id = f"ver_{uuid.uuid4().hex}"
        created_at = _utcnow()
        with self._lock, self._connection:
            self._bind_generated_resource_unlocked(
                resource_type="POLICY_MODEL", resource_id=module.module_id
            )
            self._bind_generated_resource_unlocked(
                resource_type="VERIFICATION", resource_id=verification_id
            )
            self._connection.execute(
                """INSERT INTO verifications
                   (verification_id, model_id, policy_semantic_hash, module_json,
                    claim_json, result_json, actor, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    verification_id,
                    module.module_id,
                    expected_hash,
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
        verification = self.get_verification(bundle.verification_id)
        if bundle.policy_model != verification.module:
            raise StorageConflictError("verification bundle policy model does not match the record")
        if bundle.claim != verification.claim:
            raise StorageConflictError("verification bundle claim does not match the record")
        if bundle.result != verification.result:
            raise StorageConflictError("verification bundle result does not match the record")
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
        if result.question != question:
            raise StorageConflictError("refinement result does not match the supplied question")
        if result.original_answer != initial_answer:
            raise StorageConflictError(
                "refinement result does not match the supplied initial answer"
            )
        refinement_id = f"ref_{uuid.uuid4().hex}"
        created_at = _utcnow()
        stored_result = result.model_copy(update={"refinement_id": refinement_id})
        policy_hash = module_semantic_hash(module)
        with self._lock, self._connection:
            self._bind_generated_resource_unlocked(
                resource_type="POLICY_MODEL", resource_id=module.module_id
            )
            self._bind_generated_resource_unlocked(
                resource_type="REFINEMENT", resource_id=refinement_id
            )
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
            self._bind_generated_resource_unlocked(
                resource_type="POLICY_MODEL", resource_id=model_id
            )
            self._bind_generated_resource_unlocked(
                resource_type="TRANSLATION_RUN", resource_id=run_id
            )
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

    @staticmethod
    def _audit_event_from_row(row: Any) -> dict[str, Any]:
        return {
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

    def list_audit_events_for_tenant(
        self,
        *,
        tenant_id: str,
        aggregate_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if limit < 1 or limit > 10_000:
            raise ValueError("limit must be between 1 and 10000")
        aggregate_filter = ""
        parameters: list[Any] = [tenant_id, tenant_id]
        if aggregate_id is not None:
            aggregate_filter = " AND a.aggregate_id = ?"
            parameters.append(aggregate_id)
        parameters.append(limit)
        with self._lock:
            rows = self._connection.execute(
                f"""SELECT DISTINCT a.*
                    FROM audit_events AS a
                    LEFT JOIN resource_tenants AS r
                      ON r.resource_id = a.aggregate_id
                     AND r.resource_type = a.aggregate_type
                    WHERE (
                        (a.aggregate_type = 'TENANT' AND a.aggregate_id = ?)
                        OR r.tenant_id = ?
                    ){aggregate_filter}
                    ORDER BY a.sequence DESC
                    LIMIT ?""",
                parameters,
            ).fetchall()
        return [self._audit_event_from_row(row) for row in rows]

    def tenant_owns_any_resource_id(self, *, tenant_id: str, resource_id: str) -> bool:
        with self._lock:
            row = self._connection.execute(
                """SELECT 1 FROM resource_tenants
                   WHERE tenant_id = ? AND resource_id = ? LIMIT 1""",
                (tenant_id, resource_id),
            ).fetchone()
        return row is not None

    def list_audit_events(
        self, *, aggregate_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        if limit < 1 or limit > 10_000:
            raise ValueError("limit must be between 1 and 10000")
        query = "SELECT * FROM audit_events"
        params: list[Any] = []
        if aggregate_id is not None:
            query += " WHERE aggregate_id = ?"
            params.append(aggregate_id)
        query += " ORDER BY sequence DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._connection.execute(query, params).fetchall()
        return [self._audit_event_from_row(row) for row in rows]

    def verify_audit_chain(self, *, force: bool = False, full: bool = False) -> bool:
        """Verify the append-only hash chain.

        Normal checks use the cached verified watermark and inspect only newly
        appended rows. ``force=True`` bypasses the Boolean result cache but still
        verifies incrementally. ``full=True`` performs an explicit genesis-to-head
        audit and should be reserved for offline or scheduled integrity jobs.
        """

        with self._lock:
            if self._audit_chain_cache is not None and not force and not full:
                return self._audit_chain_cache
            if full or self._audit_verified_sequence == 0:
                rows = self._connection.execute(
                    "SELECT * FROM audit_events ORDER BY sequence"
                ).fetchall()
                previous_hash: str | None = None
                last_sequence = 0
            else:
                rows = self._connection.execute(
                    "SELECT * FROM audit_events WHERE sequence > ? ORDER BY sequence",
                    (self._audit_verified_sequence,),
                ).fetchall()
                previous_hash = self._audit_verified_hash
                last_sequence = self._audit_verified_sequence
        for row in rows:
            if row["previous_hash"] != previous_hash:
                with self._lock:
                    self._audit_chain_cache = False
                    if full:
                        self._audit_verified_sequence = 0
                        self._audit_verified_hash = None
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
                    if full:
                        self._audit_verified_sequence = 0
                        self._audit_verified_hash = None
                return False
            previous_hash = str(row["event_hash"])
            last_sequence = int(row["sequence"])
        with self._lock:
            self._audit_verified_sequence = last_sequence
            self._audit_verified_hash = previous_hash
            self._audit_chain_cache = True
        return True

    def create_tenant(self, tenant_id: str, *, name: str, actor: str = "system") -> dict[str, str]:
        tenant_id = tenant_id.strip()
        name = name.strip()
        if not tenant_id or not name:
            raise ValueError("tenant_id and name are required")
        created_at = _utcnow()
        with self._lock, self._connection:
            existing = self._connection.execute(
                "SELECT name, created_at FROM tenants WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
            if existing is not None:
                if existing["name"] != name:
                    raise StorageConflictError("tenant already exists with a different name")
                return {
                    "tenant_id": tenant_id,
                    "name": existing["name"],
                    "created_at": existing["created_at"],
                }
            self._connection.execute(
                "INSERT INTO tenants (tenant_id, name, created_at) VALUES (?, ?, ?)",
                (tenant_id, name, created_at),
            )
            self._append_audit_unlocked(
                event_type="TENANT_CREATED",
                actor=actor,
                aggregate_type="TENANT",
                aggregate_id=tenant_id,
                payload={"name": name},
            )
        return {"tenant_id": tenant_id, "name": name, "created_at": created_at}

    def upsert_user(
        self,
        user_id: str,
        *,
        email: str | None = None,
        display_name: str | None = None,
        disabled: bool = False,
        actor: str = "system",
    ) -> dict[str, Any]:
        user_id = user_id.strip()
        if not user_id:
            raise ValueError("user_id is required")
        now = _utcnow()
        with self._lock, self._connection:
            existing = self._connection.execute(
                "SELECT created_at FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            created_at = now if existing is None else existing["created_at"]
            if existing is None:
                self._connection.execute(
                    """INSERT INTO users
                       (user_id, email, display_name, disabled, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (user_id, email, display_name, int(disabled), created_at, now),
                )
            else:
                self._connection.execute(
                    """UPDATE users SET email = ?, display_name = ?, disabled = ?, updated_at = ?
                       WHERE user_id = ?""",
                    (email, display_name, int(disabled), now, user_id),
                )
            self._append_audit_unlocked(
                event_type="USER_UPSERTED",
                actor=actor,
                aggregate_type="USER",
                aggregate_id=user_id,
                payload={"email": email, "display_name": display_name, "disabled": disabled},
            )
        return {
            "user_id": user_id,
            "email": email,
            "display_name": display_name,
            "disabled": disabled,
            "created_at": created_at,
            "updated_at": now,
        }

    def set_tenant_membership(
        self,
        *,
        tenant_id: str,
        user_id: str,
        roles: tuple[str, ...],
        actor: str,
    ) -> dict[str, Any]:
        if not roles:
            raise ValueError("at least one role is required")
        now = _utcnow()
        normalized_roles = tuple(
            sorted(dict.fromkeys(role.strip().upper() for role in roles if role.strip()))
        )
        if not normalized_roles:
            raise ValueError("at least one non-blank role is required")
        with self._lock, self._connection:
            tenant = self._connection.execute(
                "SELECT tenant_id FROM tenants WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
            user = self._connection.execute(
                "SELECT user_id FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if tenant is None:
                raise StorageNotFoundError(f"tenant not found: {tenant_id}")
            if user is None:
                raise StorageNotFoundError(f"user not found: {user_id}")
            existing = self._connection.execute(
                """SELECT created_at FROM tenant_memberships
                   WHERE tenant_id = ? AND user_id = ?""",
                (tenant_id, user_id),
            ).fetchone()
            created_at = now if existing is None else existing["created_at"]
            roles_json = _canonical_json(list(normalized_roles))
            if existing is None:
                self._connection.execute(
                    """INSERT INTO tenant_memberships
                       (tenant_id, user_id, roles_json, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (tenant_id, user_id, roles_json, created_at, now),
                )
            else:
                self._connection.execute(
                    """UPDATE tenant_memberships SET roles_json = ?, updated_at = ?
                       WHERE tenant_id = ? AND user_id = ?""",
                    (roles_json, now, tenant_id, user_id),
                )
            self._append_audit_unlocked(
                event_type="TENANT_MEMBERSHIP_SET",
                actor=actor,
                aggregate_type="TENANT",
                aggregate_id=tenant_id,
                payload={"user_id": user_id, "roles": list(normalized_roles)},
            )
        return {
            "tenant_id": tenant_id,
            "user_id": user_id,
            "roles": normalized_roles,
            "created_at": created_at,
            "updated_at": now,
        }

    def get_tenant_membership(self, *, tenant_id: str, user_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                """SELECT m.*, u.email, u.display_name, u.disabled
                   FROM tenant_memberships m JOIN users u ON u.user_id = m.user_id
                   WHERE m.tenant_id = ? AND m.user_id = ?""",
                (tenant_id, user_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "tenant_id": row["tenant_id"],
            "user_id": row["user_id"],
            "roles": tuple(json.loads(row["roles_json"])),
            "email": row["email"],
            "display_name": row["display_name"],
            "disabled": bool(row["disabled"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def revoke_token(
        self,
        *,
        token_id: str,
        tenant_id: str,
        user_id: str,
        expires_at: int,
        actor: str,
    ) -> None:
        if not token_id.strip():
            raise ValueError("token_id is required")
        now_epoch = int(datetime.now(UTC).timestamp())
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM revoked_tokens WHERE expires_at < ?",
                (now_epoch,),
            )
            self._connection.execute(
                """INSERT INTO revoked_tokens
                   (token_id, tenant_id, user_id, expires_at, revoked_at, actor)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(token_id) DO UPDATE SET
                       expires_at = excluded.expires_at,
                       revoked_at = excluded.revoked_at,
                       actor = excluded.actor""",
                (token_id, tenant_id, user_id, expires_at, _utcnow(), actor),
            )
            self._append_audit_unlocked(
                event_type="TOKEN_REVOKED",
                actor=actor,
                aggregate_type="TOKEN",
                aggregate_id=token_id,
                payload={
                    "token_id": token_id,
                    "tenant_id": tenant_id,
                    "expires_at": expires_at,
                },
            )

    def is_token_revoked(self, token_id: str, *, now: int | None = None) -> bool:
        current = int(datetime.now(UTC).timestamp()) if now is None else now
        with self._lock:
            row = self._connection.execute(
                "SELECT 1 FROM revoked_tokens WHERE token_id = ? AND expires_at >= ?",
                (token_id, current),
            ).fetchone()
        return row is not None

    def bind_resource_tenant(
        self,
        *,
        resource_type: str,
        resource_id: str,
        tenant_id: str,
    ) -> None:
        normalized_type = resource_type.strip().upper()
        if not normalized_type or not resource_id.strip() or not tenant_id.strip():
            raise ValueError("resource_type, resource_id, and tenant_id are required")
        with self._lock, self._connection:
            tenant = self._connection.execute(
                "SELECT tenant_id FROM tenants WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
            if tenant is None:
                raise StorageNotFoundError(f"tenant not found: {tenant_id}")
            existing = self._connection.execute(
                """SELECT tenant_id FROM resource_tenants
                   WHERE resource_type = ? AND resource_id = ?""",
                (normalized_type, resource_id),
            ).fetchone()
            if existing is not None and existing["tenant_id"] != tenant_id:
                raise StorageConflictError("resource is already owned by another tenant")
            if existing is None:
                self._connection.execute(
                    """INSERT INTO resource_tenants
                       (resource_type, resource_id, tenant_id, created_at)
                       VALUES (?, ?, ?, ?)""",
                    (normalized_type, resource_id, tenant_id, _utcnow()),
                )

    def resource_tenant(self, *, resource_type: str, resource_id: str) -> str | None:
        with self._lock:
            row = self._connection.execute(
                """SELECT tenant_id FROM resource_tenants
                   WHERE resource_type = ? AND resource_id = ?""",
                (resource_type.strip().upper(), resource_id),
            ).fetchone()
        return None if row is None else str(row["tenant_id"])

    def assert_resource_tenant(
        self,
        *,
        resource_type: str,
        resource_id: str,
        tenant_id: str,
    ) -> None:
        owner = self.resource_tenant(resource_type=resource_type, resource_id=resource_id)
        if owner is None:
            raise StorageNotFoundError(f"resource not found: {resource_type}/{resource_id}")
        if owner != tenant_id:
            # Deliberately use not-found semantics to avoid cross-tenant enumeration.
            raise StorageNotFoundError(f"resource not found: {resource_type}/{resource_id}")

    def list_tenant_resource_ids(self, *, tenant_id: str, resource_type: str) -> tuple[str, ...]:
        with self._lock:
            rows = self._connection.execute(
                """SELECT resource_id FROM resource_tenants
                   WHERE tenant_id = ? AND resource_type = ? ORDER BY resource_id""",
                (tenant_id, resource_type.strip().upper()),
            ).fetchall()
        return tuple(str(row["resource_id"]) for row in rows)

    def save_symbol_embeddings(
        self,
        *,
        model_id: str,
        policy_semantic_hash: str,
        records: tuple[Any, ...],
    ) -> int:
        now = _utcnow()
        with self._lock, self._connection:
            for record in records:
                vector = tuple(float(value) for value in record.vector)
                text_hash = hashlib.sha256(record.text.encode("utf-8")).hexdigest()
                self._connection.execute(
                    """INSERT INTO symbol_embeddings
                       (model_id, policy_semantic_hash, symbol_id, embedding_model,
                        dimensions, vector_json, text_sha256, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(model_id, policy_semantic_hash, symbol_id, embedding_model)
                       DO UPDATE SET dimensions = excluded.dimensions,
                                     vector_json = excluded.vector_json,
                                     text_sha256 = excluded.text_sha256,
                                     created_at = excluded.created_at""",
                    (
                        model_id,
                        policy_semantic_hash,
                        record.symbol_id,
                        record.embedding_model,
                        len(vector),
                        _canonical_json(list(vector)),
                        text_hash,
                        now,
                    ),
                )
        return len(records)

    def load_symbol_embeddings(
        self,
        *,
        model_id: str,
        policy_semantic_hash: str,
        embedding_model: str,
    ) -> tuple[dict[str, Any], ...]:
        with self._lock:
            rows = self._connection.execute(
                """SELECT symbol_id, embedding_model, vector_json
                   FROM symbol_embeddings
                   WHERE model_id = ? AND policy_semantic_hash = ? AND embedding_model = ?
                   ORDER BY symbol_id""",
                (model_id, policy_semantic_hash, embedding_model),
            ).fetchall()
        return tuple(
            {
                "symbol_id": row["symbol_id"],
                "embedding_model": row["embedding_model"],
                "vector": tuple(float(value) for value in json.loads(row["vector_json"])),
            }
            for row in rows
        )

    def create_annotation_project(
        self,
        project: AnnotationProject,
        cases: tuple[BenchmarkCaseRef, ...],
        *,
        actor: str,
    ) -> AnnotationProject:
        if len(cases) != project.case_count:
            raise ValueError("annotation project case count mismatch")
        if len({item.case_id for item in cases}) != len(cases):
            raise ValueError("annotation project contains duplicate case IDs")
        with self._lock, self._connection:
            self._bind_generated_resource_unlocked(
                resource_type="ANNOTATION_PROJECT", resource_id=project.project_id
            )
            existing = self._connection.execute(
                "SELECT project_id FROM annotation_projects WHERE project_id = ?",
                (project.project_id,),
            ).fetchone()
            if existing is not None:
                raise StorageConflictError(
                    f"annotation project already exists: {project.project_id}"
                )
            self._connection.execute(
                """INSERT INTO annotation_projects
                   (project_id, name, benchmark_root, corpus_root, benchmark_manifest_sha256,
                    source_corpus_manifest_sha256, required_annotations_per_case, status,
                    case_count, created_by, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    project.project_id,
                    project.name,
                    project.benchmark_root,
                    project.corpus_root,
                    project.benchmark_manifest_sha256,
                    project.source_corpus_manifest_sha256,
                    project.required_annotations_per_case,
                    project.status.value,
                    project.case_count,
                    project.created_by,
                    project.created_at,
                    project.updated_at,
                ),
            )
            self._connection.executemany(
                """INSERT INTO annotation_project_cases
                   (project_id, case_id, source_case_id, split, domain_id, payload_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                [
                    (
                        project.project_id,
                        item.case_id,
                        item.source_case_id,
                        item.split.value,
                        item.domain_id,
                        item.model_dump_json(),
                    )
                    for item in cases
                ],
            )
            self._append_audit_unlocked(
                event_type="ANNOTATION_PROJECT_CREATED",
                actor=actor,
                aggregate_type="ANNOTATION_PROJECT",
                aggregate_id=project.project_id,
                payload={
                    "case_count": project.case_count,
                    "required_annotations_per_case": project.required_annotations_per_case,
                    "benchmark_manifest_sha256": project.benchmark_manifest_sha256,
                },
            )
        return project

    def _annotation_project_from_row(self, row: Any) -> AnnotationProject:
        return AnnotationProject(
            project_id=str(row["project_id"]),
            name=str(row["name"]),
            benchmark_root=str(row["benchmark_root"]),
            corpus_root=str(row["corpus_root"]),
            benchmark_manifest_sha256=str(row["benchmark_manifest_sha256"]),
            source_corpus_manifest_sha256=str(row["source_corpus_manifest_sha256"]),
            required_annotations_per_case=int(row["required_annotations_per_case"]),
            status=AnnotationProjectStatus(str(row["status"])),
            case_count=int(row["case_count"]),
            created_by=str(row["created_by"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def get_annotation_project(self, project_id: str) -> AnnotationProject:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM annotation_projects WHERE project_id = ?", (project_id,)
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(project_id)
        return self._annotation_project_from_row(row)

    def list_annotation_projects(self, *, limit: int = 100) -> tuple[AnnotationProject, ...]:
        if limit < 1 or limit > 10_000:
            raise ValueError("limit must be between 1 and 10000")
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM annotation_projects ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return tuple(self._annotation_project_from_row(row) for row in rows)

    def list_annotation_projects_for_ids(
        self, project_ids: tuple[str, ...], *, limit: int = 100
    ) -> tuple[AnnotationProject, ...]:
        if limit < 1 or limit > 10_000:
            raise ValueError("limit must be between 1 and 10000")
        if not project_ids:
            return ()
        placeholders = ",".join("?" for _ in project_ids)
        with self._lock:
            rows = self._connection.execute(
                f"""SELECT * FROM annotation_projects
                    WHERE project_id IN ({placeholders})
                    ORDER BY created_at DESC LIMIT ?""",
                (*project_ids, limit),
            ).fetchall()
        return tuple(self._annotation_project_from_row(row) for row in rows)

    def list_annotation_project_cases(self, project_id: str) -> tuple[BenchmarkCaseRef, ...]:
        self.get_annotation_project(project_id)
        with self._lock:
            rows = self._connection.execute(
                """SELECT payload_json FROM annotation_project_cases
                   WHERE project_id = ? ORDER BY case_id""",
                (project_id,),
            ).fetchall()
        return tuple(BenchmarkCaseRef.model_validate_json(row["payload_json"]) for row in rows)

    def get_annotation_project_case(self, project_id: str, case_id: str) -> BenchmarkCaseRef:
        with self._lock:
            row = self._connection.execute(
                """SELECT payload_json FROM annotation_project_cases
                   WHERE project_id = ? AND case_id = ?""",
                (project_id, case_id),
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(f"{project_id}:{case_id}")
        return BenchmarkCaseRef.model_validate_json(row["payload_json"])

    def get_annotation_case_context(
        self, project_id: str, case_id: str
    ) -> tuple[AnnotationProject, BenchmarkCaseRef]:
        with self._lock:
            row = self._connection.execute(
                """SELECT p.*, c.payload_json AS case_payload_json
                   FROM annotation_projects p
                   JOIN annotation_project_cases c ON c.project_id = p.project_id
                   WHERE p.project_id = ? AND c.case_id = ?""",
                (project_id, case_id),
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(f"{project_id}:{case_id}")
        return (
            self._annotation_project_from_row(row),
            BenchmarkCaseRef.model_validate_json(row["case_payload_json"]),
        )

    def set_annotation_project_status(
        self,
        project_id: str,
        status: AnnotationProjectStatus,
        *,
        actor: str,
    ) -> AnnotationProject:
        current = self.get_annotation_project(project_id)
        allowed: dict[AnnotationProjectStatus, set[AnnotationProjectStatus]] = {
            AnnotationProjectStatus.DRAFT: {AnnotationProjectStatus.ACTIVE},
            AnnotationProjectStatus.ACTIVE: {AnnotationProjectStatus.FROZEN},
            AnnotationProjectStatus.FROZEN: {
                AnnotationProjectStatus.ACTIVE,
                AnnotationProjectStatus.SEALED,
            },
            AnnotationProjectStatus.SEALED: set(),
        }
        if status == current.status:
            return current
        if status not in allowed[current.status]:
            raise StorageConflictError(
                f"invalid annotation project transition {current.status.value} -> {status.value}"
            )
        if status == AnnotationProjectStatus.SEALED:
            progress = self.get_annotation_project_progress(project_id)
            if progress.unresolved_count:
                raise StorageConflictError(
                    f"cannot seal project with {progress.unresolved_count} unresolved case(s)"
                )
        updated_at = _utcnow()
        with self._lock, self._connection:
            result = self._connection.execute(
                """UPDATE annotation_projects SET status = ?, updated_at = ?
                   WHERE project_id = ? AND status = ?""",
                (status.value, updated_at, project_id, current.status.value),
            )
            if result.rowcount != 1:
                raise StorageConflictError("annotation project changed concurrently")
            self._append_audit_unlocked(
                event_type="ANNOTATION_PROJECT_STATUS_CHANGED",
                actor=actor,
                aggregate_type="ANNOTATION_PROJECT",
                aggregate_id=project_id,
                payload={"before": current.status.value, "after": status.value},
            )
        return self.get_annotation_project(project_id)

    def _annotation_assignment_from_row(self, row: Any) -> AnnotationAssignment:
        return AnnotationAssignment(
            assignment_id=str(row["assignment_id"]),
            project_id=str(row["project_id"]),
            case_id=str(row["case_id"]),
            annotator_id=str(row["annotator_id"]),
            status=AnnotationAssignmentStatus(str(row["status"])),
            assigned_at=str(row["assigned_at"]),
            completed_at=None if row["completed_at"] is None else str(row["completed_at"]),
        )

    def claim_annotation_assignment(
        self,
        *,
        project_id: str,
        annotator_id: str,
        split: str | None = None,
        actor: str,
    ) -> AnnotationAssignment | None:
        if not annotator_id.strip():
            raise ValueError("annotator_id is required")
        project = self.get_annotation_project(project_id)
        if project.status != AnnotationProjectStatus.ACTIVE:
            raise StorageConflictError("annotation project is not active")
        with self._lock, self._connection:
            existing = self._connection.execute(
                """SELECT * FROM annotation_assignments
                   WHERE project_id = ? AND annotator_id = ? AND status = ?
                   ORDER BY assigned_at LIMIT 1""",
                (project_id, annotator_id, AnnotationAssignmentStatus.ASSIGNED.value),
            ).fetchone()
            if existing is not None:
                return self._annotation_assignment_from_row(existing)
            split_clause = ""
            parameters: list[Any] = [
                project_id,
                AnnotationAssignmentStatus.RELEASED.value,
                project.required_annotations_per_case,
                project_id,
                annotator_id,
            ]
            if split is not None:
                split_clause = " AND c.split = ?"
                parameters.append(split)
            parameters.append(AnnotationAssignmentStatus.RELEASED.value)
            row = self._connection.execute(
                f"""SELECT c.*
                    FROM annotation_project_cases c
                    WHERE c.project_id = ?
                      AND (SELECT COUNT(*) FROM annotation_assignments a
                           WHERE a.project_id = c.project_id AND a.case_id = c.case_id
                             AND a.status != ?) < ?
                      AND NOT EXISTS (
                           SELECT 1 FROM annotation_assignments own
                           WHERE own.project_id = ? AND own.case_id = c.case_id
                             AND own.annotator_id = ?)
                      {split_clause}
                    ORDER BY
                      (SELECT COUNT(*) FROM benchmark_case_annotations ba
                       WHERE ba.project_id = c.project_id AND ba.case_id = c.case_id),
                      (SELECT COUNT(*) FROM annotation_assignments aa
                       WHERE aa.project_id = c.project_id AND aa.case_id = c.case_id
                         AND aa.status != ?),
                      c.case_id
                    LIMIT 1""",
                tuple(parameters),
            ).fetchone()
            if row is None:
                return None
            assignment = AnnotationAssignment(
                assignment_id=f"assign_{uuid.uuid4().hex}",
                project_id=project_id,
                case_id=str(row["case_id"]),
                annotator_id=annotator_id,
                status=AnnotationAssignmentStatus.ASSIGNED,
                assigned_at=_utcnow(),
            )
            self._connection.execute(
                """INSERT INTO annotation_assignments
                   (assignment_id, project_id, case_id, annotator_id, status,
                    assigned_at, completed_at)
                   VALUES (?, ?, ?, ?, ?, ?, NULL)""",
                (
                    assignment.assignment_id,
                    assignment.project_id,
                    assignment.case_id,
                    assignment.annotator_id,
                    assignment.status.value,
                    assignment.assigned_at,
                ),
            )
            self._append_audit_unlocked(
                event_type="ANNOTATION_CASE_ASSIGNED",
                actor=actor,
                aggregate_type="ANNOTATION_PROJECT",
                aggregate_id=project_id,
                payload={
                    "assignment_id": assignment.assignment_id,
                    "case_id": assignment.case_id,
                    "annotator_id": annotator_id,
                },
            )
        return assignment

    def get_annotation_assignment(self, assignment_id: str) -> AnnotationAssignment:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM annotation_assignments WHERE assignment_id = ?", (assignment_id,)
            ).fetchone()
        if row is None:
            raise StorageNotFoundError(assignment_id)
        return self._annotation_assignment_from_row(row)

    def list_annotation_assignments(self, project_id: str) -> tuple[AnnotationAssignment, ...]:
        with self._lock:
            rows = self._connection.execute(
                """SELECT * FROM annotation_assignments
                   WHERE project_id = ? ORDER BY assigned_at, assignment_id""",
                (project_id,),
            ).fetchall()
        return tuple(self._annotation_assignment_from_row(row) for row in rows)

    def release_annotation_assignment(
        self,
        assignment_id: str,
        *,
        annotator_id: str,
        actor: str,
    ) -> AnnotationAssignment:
        assignment = self.get_annotation_assignment(assignment_id)
        if assignment.annotator_id != annotator_id:
            raise StorageNotFoundError(assignment_id)
        if assignment.status != AnnotationAssignmentStatus.ASSIGNED:
            raise StorageConflictError("only assigned work may be released")
        with self._lock, self._connection:
            result = self._connection.execute(
                """UPDATE annotation_assignments SET status = ?
                   WHERE assignment_id = ? AND status = ?""",
                (
                    AnnotationAssignmentStatus.RELEASED.value,
                    assignment_id,
                    AnnotationAssignmentStatus.ASSIGNED.value,
                ),
            )
            if result.rowcount != 1:
                raise StorageConflictError(
                    "annotation assignment already released or changed concurrently"
                )
            self._append_audit_unlocked(
                event_type="ANNOTATION_ASSIGNMENT_RELEASED",
                actor=actor,
                aggregate_type="ANNOTATION_PROJECT",
                aggregate_id=assignment.project_id,
                payload={"assignment_id": assignment_id, "case_id": assignment.case_id},
            )
        return self.get_annotation_assignment(assignment_id)

    def submit_case_annotation(
        self,
        *,
        assignment_id: str,
        annotation: CaseAnnotation,
        actor: str,
    ) -> CaseAnnotation:
        assignment = self.get_annotation_assignment(assignment_id)
        project = self.get_annotation_project(assignment.project_id)
        if project.status != AnnotationProjectStatus.ACTIVE:
            raise StorageConflictError("annotation project is not active")
        if assignment.status != AnnotationAssignmentStatus.ASSIGNED:
            raise StorageConflictError("annotation assignment is not open")
        if annotation.case_id != assignment.case_id:
            raise ValueError("annotation case_id does not match assignment")
        if annotation.annotator_id != assignment.annotator_id:
            raise ValueError("annotation annotator_id does not match assignment")
        if annotation.fixture_annotation:
            raise ValueError("human annotation workflow cannot submit fixture annotations")
        completed_at = _utcnow()
        with self._lock, self._connection:
            try:
                self._connection.execute(
                    """INSERT INTO benchmark_case_annotations
                       (annotation_id, project_id, assignment_id, case_id, annotator_id,
                        disposition, label_fingerprint, payload_json, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        annotation.annotation_id,
                        assignment.project_id,
                        assignment_id,
                        annotation.case_id,
                        annotation.annotator_id,
                        annotation.disposition.value,
                        annotation.label_fingerprint(),
                        annotation.model_dump_json(),
                        annotation.created_at,
                    ),
                )
            except Exception as error:
                if _is_unique_constraint_error(error):
                    raise StorageConflictError(
                        "annotation already submitted for this project case"
                    ) from error
                raise
            result = self._connection.execute(
                """UPDATE annotation_assignments
                   SET status = ?, completed_at = ?
                   WHERE assignment_id = ? AND status = ?""",
                (
                    AnnotationAssignmentStatus.COMPLETED.value,
                    completed_at,
                    assignment_id,
                    AnnotationAssignmentStatus.ASSIGNED.value,
                ),
            )
            if result.rowcount != 1:
                raise StorageConflictError("annotation assignment changed concurrently")
            self._append_audit_unlocked(
                event_type="BENCHMARK_CASE_ANNOTATED",
                actor=actor,
                aggregate_type="ANNOTATION_PROJECT",
                aggregate_id=assignment.project_id,
                payload={
                    "annotation_id": annotation.annotation_id,
                    "case_id": annotation.case_id,
                    "annotator_id": annotation.annotator_id,
                    "disposition": annotation.disposition.value,
                },
            )
        return annotation

    def list_case_annotations(
        self,
        project_id: str,
        *,
        case_id: str | None = None,
    ) -> tuple[CaseAnnotation, ...]:
        parameters: tuple[Any, ...]
        condition = "project_id = ?"
        parameters = (project_id,)
        if case_id is not None:
            condition += " AND case_id = ?"
            parameters = (project_id, case_id)
        with self._lock:
            rows = self._connection.execute(
                f"""SELECT payload_json FROM benchmark_case_annotations
                    WHERE {condition} ORDER BY created_at, annotation_id""",
                parameters,
            ).fetchall()
        return tuple(CaseAnnotation.model_validate_json(row["payload_json"]) for row in rows)

    def submit_case_adjudication(
        self,
        *,
        project_id: str,
        adjudication: CaseAdjudication,
        actor: str,
    ) -> CaseAdjudication:
        project = self.get_annotation_project(project_id)
        if project.status not in {AnnotationProjectStatus.ACTIVE, AnnotationProjectStatus.FROZEN}:
            raise StorageConflictError("annotation project cannot accept adjudications")
        self.get_annotation_project_case(project_id, adjudication.case_id)
        annotations = self.list_case_annotations(project_id, case_id=adjudication.case_id)
        known_ids = {item.annotation_id for item in annotations}
        if len({item.annotator_id for item in annotations}) < project.required_annotations_per_case:
            raise StorageConflictError("case does not have enough independent annotations")
        if not set(adjudication.resolved_annotation_ids).issubset(known_ids):
            raise ValueError("adjudication references unknown project annotations")
        with self._lock, self._connection:
            try:
                self._connection.execute(
                    """INSERT INTO benchmark_case_adjudications
                       (adjudication_id, project_id, case_id, adjudicator_id, disposition,
                        payload_json, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        adjudication.adjudication_id,
                        project_id,
                        adjudication.case_id,
                        adjudication.adjudicator_id,
                        adjudication.disposition.value,
                        adjudication.model_dump_json(),
                        adjudication.created_at,
                    ),
                )
            except Exception as error:
                if _is_unique_constraint_error(error):
                    raise StorageConflictError(
                        "adjudication already submitted for this project case"
                    ) from error
                raise
            self._append_audit_unlocked(
                event_type="BENCHMARK_CASE_ADJUDICATED",
                actor=actor,
                aggregate_type="ANNOTATION_PROJECT",
                aggregate_id=project_id,
                payload={
                    "adjudication_id": adjudication.adjudication_id,
                    "case_id": adjudication.case_id,
                    "disposition": adjudication.disposition.value,
                },
            )
        return adjudication

    def list_case_adjudications(self, project_id: str) -> tuple[CaseAdjudication, ...]:
        with self._lock:
            rows = self._connection.execute(
                """SELECT payload_json FROM benchmark_case_adjudications
                   WHERE project_id = ? ORDER BY created_at, adjudication_id""",
                (project_id,),
            ).fetchall()
        return tuple(CaseAdjudication.model_validate_json(row["payload_json"]) for row in rows)

    def get_annotation_project_progress(self, project_id: str) -> AnnotationProjectProgress:
        project = self.get_annotation_project(project_id)
        with self._lock:
            rows = self._connection.execute(
                """WITH annotation_summary AS (
                       SELECT case_id, COUNT(DISTINCT annotator_id) AS annotator_count,
                              COUNT(DISTINCT disposition) AS disposition_count,
                              COUNT(DISTINCT label_fingerprint) AS fingerprint_count,
                              MIN(disposition) AS disposition
                       FROM benchmark_case_annotations
                       WHERE project_id = ?
                       GROUP BY case_id
                   ), adjudication_summary AS (
                       SELECT case_id, MIN(disposition) AS disposition
                       FROM benchmark_case_adjudications
                       WHERE project_id = ?
                       GROUP BY case_id
                   )
                   SELECT c.case_id, c.split, c.domain_id,
                          COALESCE(a.annotator_count, 0) AS annotator_count,
                          COALESCE(a.disposition_count, 0) AS disposition_count,
                          COALESCE(a.fingerprint_count, 0) AS fingerprint_count,
                          a.disposition AS annotation_disposition,
                          d.case_id IS NOT NULL AS adjudicated,
                          d.disposition AS adjudication_disposition,
                          (SELECT COUNT(*) FROM annotation_assignments
                           WHERE project_id = ? AND status = ?) AS assigned_count,
                          (SELECT COUNT(*) FROM annotation_assignments
                           WHERE project_id = ? AND status = ?) AS completed_assignment_count,
                          (SELECT COUNT(*) FROM benchmark_case_annotations
                           WHERE project_id = ?) AS annotation_count
                   FROM annotation_project_cases c
                   LEFT JOIN annotation_summary a ON a.case_id = c.case_id
                   LEFT JOIN adjudication_summary d ON d.case_id = c.case_id
                   WHERE c.project_id = ?
                   ORDER BY c.case_id""",
                (
                    project_id,
                    project_id,
                    project_id,
                    AnnotationAssignmentStatus.ASSIGNED.value,
                    project_id,
                    AnnotationAssignmentStatus.COMPLETED.value,
                    project_id,
                    project_id,
                ),
            ).fetchall()
        if not rows:
            raise StorageNotFoundError(project_id)
        consensus_count = 0
        adjudicated_count = 0
        unresolved_count = 0
        excluded_count = 0
        counts_by_split: dict[str, int] = {}
        counts_by_domain: dict[str, int] = {}
        for row in rows:
            split = str(row["split"])
            domain = str(row["domain_id"])
            counts_by_split[split] = counts_by_split.get(split, 0) + 1
            counts_by_domain[domain] = counts_by_domain.get(domain, 0) + 1
            if bool(row["adjudicated"]):
                resolved = True
                adjudicated_count += 1
                disposition = row["adjudication_disposition"]
            else:
                enough = int(row["annotator_count"]) >= project.required_annotations_per_case
                same_disposition = int(row["disposition_count"]) == 1
                disposition = row["annotation_disposition"]
                same_label = disposition != "ACCEPT" or int(row["fingerprint_count"]) == 1
                resolved = enough and same_disposition and same_label
                if resolved:
                    consensus_count += 1
            if not resolved:
                unresolved_count += 1
            elif disposition == "EXCLUDE":
                excluded_count += 1
        annotation_count = int(rows[0]["annotation_count"])
        target = len(rows) * project.required_annotations_per_case
        return AnnotationProjectProgress(
            project_id=project.project_id,
            status=project.status,
            case_count=len(rows),
            required_annotations_per_case=project.required_annotations_per_case,
            assigned_count=int(rows[0]["assigned_count"]),
            completed_assignment_count=int(rows[0]["completed_assignment_count"]),
            annotation_count=annotation_count,
            consensus_count=consensus_count,
            adjudicated_count=adjudicated_count,
            unresolved_count=unresolved_count,
            excluded_count=excluded_count,
            completion_ratio=min(1.0, annotation_count / target) if target else 0.0,
            counts_by_split=counts_by_split,
            counts_by_domain=counts_by_domain,
        )

    def get_adjudication_queue(self, project_id: str) -> tuple[Any, ...]:
        project = self.get_annotation_project(project_id)
        return build_adjudication_queue(
            project,
            self.list_annotation_project_cases(project_id),
            self.list_case_annotations(project_id),
            self.list_case_adjudications(project_id),
        )
