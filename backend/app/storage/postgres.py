from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app.policy_builder.builds import BuildStatus, SpanBuildJob, SpanJobStatus
from app.storage.sqlite import SQLiteRepository, StorageConflictError, _utcnow


class PostgresUnavailableError(RuntimeError):
    pass


def _replace_qmark_parameters(sql: str) -> str:
    """Translate DB-API qmark placeholders without changing quoted SQL text."""

    output: list[str] = []
    index = 0
    length = len(sql)
    single_quote = False
    double_quote = False
    line_comment = False
    block_comment_depth = 0
    dollar_tag: str | None = None

    while index < length:
        if line_comment:
            char = sql[index]
            output.append(char)
            index += 1
            if char == "\n":
                line_comment = False
            continue

        if block_comment_depth:
            if sql.startswith("/*", index):
                output.append("/*")
                block_comment_depth += 1
                index += 2
            elif sql.startswith("*/", index):
                output.append("*/")
                block_comment_depth -= 1
                index += 2
            else:
                output.append(sql[index])
                index += 1
            continue

        if dollar_tag is not None:
            if sql.startswith(dollar_tag, index):
                output.append(dollar_tag)
                index += len(dollar_tag)
                dollar_tag = None
            else:
                output.append(sql[index])
                index += 1
            continue

        char = sql[index]
        if single_quote:
            output.append(char)
            index += 1
            if char == "'":
                if index < length and sql[index] == "'":
                    output.append("'")
                    index += 1
                else:
                    single_quote = False
            continue

        if double_quote:
            output.append(char)
            index += 1
            if char == '"':
                if index < length and sql[index] == '"':
                    output.append('"')
                    index += 1
                else:
                    double_quote = False
            continue

        if sql.startswith("--", index):
            output.append("--")
            line_comment = True
            index += 2
            continue
        if sql.startswith("/*", index):
            output.append("/*")
            block_comment_depth = 1
            index += 2
            continue
        if char == "'":
            output.append(char)
            single_quote = True
            index += 1
            continue
        if char == '"':
            output.append(char)
            double_quote = True
            index += 1
            continue
        if char == "$":
            match = re.match(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$", sql[index:])
            if match is not None:
                dollar_tag = match.group(0)
                output.append(dollar_tag)
                index += len(dollar_tag)
                continue
        if char == "?":
            output.append("%s")
            index += 1
            continue

        output.append(char)
        index += 1

    return "".join(output)


def _translate_sql(sql: str) -> str:
    translated = _replace_qmark_parameters(sql)
    if re.match(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b", translated, flags=re.IGNORECASE):
        translated = re.sub(
            r"^(\s*)INSERT\s+OR\s+IGNORE\s+INTO\b",
            r"\1INSERT INTO",
            translated,
            count=1,
            flags=re.IGNORECASE,
        )
        translated = translated.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    return translated


def _split_postgres_statements(script: str) -> tuple[str, ...]:
    """Split a PostgreSQL migration without breaking quoted or dollar-quoted bodies."""

    statements: list[str] = []
    buffer: list[str] = []
    index = 0
    length = len(script)
    single_quote = False
    double_quote = False
    line_comment = False
    block_comment_depth = 0
    dollar_tag: str | None = None

    while index < length:
        if line_comment:
            char = script[index]
            buffer.append(char)
            index += 1
            if char == "\n":
                line_comment = False
            continue

        if block_comment_depth:
            if script.startswith("/*", index):
                buffer.append("/*")
                block_comment_depth += 1
                index += 2
            elif script.startswith("*/", index):
                buffer.append("*/")
                block_comment_depth -= 1
                index += 2
            else:
                buffer.append(script[index])
                index += 1
            continue

        if dollar_tag is not None:
            if script.startswith(dollar_tag, index):
                buffer.append(dollar_tag)
                index += len(dollar_tag)
                dollar_tag = None
            else:
                buffer.append(script[index])
                index += 1
            continue

        char = script[index]

        if single_quote:
            buffer.append(char)
            index += 1
            if char == "'":
                if index < length and script[index] == "'":
                    buffer.append("'")
                    index += 1
                else:
                    single_quote = False
            continue

        if double_quote:
            buffer.append(char)
            index += 1
            if char == '"':
                if index < length and script[index] == '"':
                    buffer.append('"')
                    index += 1
                else:
                    double_quote = False
            continue

        if script.startswith("--", index):
            buffer.append("--")
            line_comment = True
            index += 2
            continue
        if script.startswith("/*", index):
            buffer.append("/*")
            block_comment_depth = 1
            index += 2
            continue
        if char == "'":
            buffer.append(char)
            single_quote = True
            index += 1
            continue
        if char == '"':
            buffer.append(char)
            double_quote = True
            index += 1
            continue
        if char == "$":
            match = re.match(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$", script[index:])
            if match is not None:
                dollar_tag = match.group(0)
                buffer.append(dollar_tag)
                index += len(dollar_tag)
                continue
        if char == ";":
            statement = "".join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer.clear()
            index += 1
            continue

        buffer.append(char)
        index += 1

    if single_quote or double_quote or dollar_tag is not None or block_comment_depth:
        raise ValueError("unterminated quoted or commented PostgreSQL migration")
    statement = "".join(buffer).strip()
    if statement:
        statements.append(statement)
    return tuple(statements)


class _PsycopgCompatConnection:
    """DB-API compatibility layer for the repository's conservative SQL subset."""

    def __init__(self, connection: Any) -> None:
        self.raw = connection
        self._transactions: list[Any] = []

    def execute(self, sql: str, params: Any = None) -> Any:
        return self.raw.execute(_translate_sql(sql), () if params is None else params)

    def executemany(self, sql: str, params: Any) -> Any:
        cursor = self.raw.cursor()
        cursor.executemany(_translate_sql(sql), params)
        return cursor

    def executescript(self, script: str) -> None:
        for statement in _split_postgres_statements(script):
            self.raw.execute(statement)

    def close(self) -> None:
        self.raw.close()

    def __enter__(self) -> _PsycopgCompatConnection:
        transaction = self.raw.transaction()
        transaction.__enter__()
        self._transactions.append(transaction)
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> Any:
        if not self._transactions:
            raise RuntimeError("PostgreSQL transaction context was not entered")
        transaction = self._transactions.pop()
        return transaction.__exit__(exc_type, exc, traceback)


class PostgresRepository(SQLiteRepository):
    """PostgreSQL implementation of the full PolicyProof repository contract.

    Domain methods are inherited from the extensively tested repository kernel. A
    small compatibility connection translates parameter markers while PostgreSQL's
    transaction manager supplies commit/rollback semantics. The lease method is
    overridden to use `FOR UPDATE SKIP LOCKED` for multi-process workers.
    """

    def __init__(self, dsn: str, *, auto_migrate: bool = True) -> None:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as error:
            raise PostgresUnavailableError(
                "PostgreSQL support requires `pip install policyproof[postgres]`"
            ) from error
        self.path = dsn
        self._lock = threading.RLock()
        raw = psycopg.connect(dsn, row_factory=dict_row, connect_timeout=10)
        self._connection = _PsycopgCompatConnection(raw)  # type: ignore[assignment]
        self._audit_chain_cache = None
        self._audit_verified_sequence = 0
        self._audit_verified_hash = None
        self._request_tenant_id: str | None = None
        if auto_migrate:
            self._init_schema()
            with self._lock, self._connection:
                self._backfill_annotation_label_columns_unlocked()
        # Direct repository operations are privileged maintenance operations.
        # Request handling overrides this transaction-locally with a tenant ID.
        # Commit the session-level setting immediately so initialization never
        # leaves the connection idle in a transaction.
        with self._connection:
            self._connection.execute(
                "SELECT set_config('policyproof.bypass_rls', 'on', false)"
            )

    def _init_schema(self) -> None:
        migration_root = Path(__file__).parent / "migrations" / "postgres"
        migrations = tuple(sorted(migration_root.glob("*.sql")))
        if not migrations:
            raise RuntimeError("no PostgreSQL migrations were packaged")
        with self._lock, self._connection:
            for path in migrations:
                self._connection.executescript(path.read_text(encoding="utf-8"))

    def _ensure_column_unlocked(self, table: str, column: str, definition: str) -> None:
        # PostgreSQL migrations are additive and idempotent; runtime ALTERs are not used.
        return None

    @contextmanager
    def request_scope(
        self,
        tenant_id: str | None,
        *,
        bypass_rls: bool = False,
    ) -> Iterator[None]:
        """Serialize one request on the single compatibility connection.

        ``set_config(..., true)`` is transaction-local, so nested repository
        savepoints inherit the tenant while the connection returns to privileged
        maintenance mode after commit/rollback. A future pooled adapter can retain
        this contract while assigning one connection per request.
        """

        if tenant_id is not None and not tenant_id.strip():
            raise ValueError("tenant_id cannot be blank")
        with self._lock, self._connection:
            previous_tenant_id = getattr(self, "_request_tenant_id", None)
            self._request_tenant_id = tenant_id
            try:
                self._connection.execute(
                    "SELECT set_config('policyproof.tenant_id', ?, true)",
                    (tenant_id or "",),
                )
                self._connection.execute(
                    "SELECT set_config('policyproof.bypass_rls', ?, true)",
                    ("on" if bypass_rls else "off",),
                )
                yield
            finally:
                self._request_tenant_id = previous_tenant_id

    def _bind_generated_resource_unlocked(
        self,
        *,
        resource_type: str,
        resource_id: str,
    ) -> None:
        tenant_id = self._request_tenant_id
        if tenant_id is None:
            return
        normalized_type = resource_type.strip().upper()
        result = self._connection.execute(
            """INSERT INTO resource_tenants
               (resource_type, resource_id, tenant_id, created_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(resource_type, resource_id) DO NOTHING""",
            (normalized_type, resource_id, tenant_id, _utcnow()),
        )
        if result.rowcount == 1:
            return
        row = self._connection.execute(
            """SELECT tenant_id FROM resource_tenants
               WHERE resource_type = ? AND resource_id = ?""",
            (normalized_type, resource_id),
        ).fetchone()
        if row is None or str(row["tenant_id"]) != tenant_id:
            raise StorageConflictError("resource is already owned by another tenant")

    def _append_audit_unlocked(
        self,
        *,
        event_type: str,
        actor: str,
        aggregate_type: str,
        aggregate_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        # The SQLite implementation relies on a process-local lock. PostgreSQL
        # deployments can have many API/worker processes, so serialize the global
        # append-only hash chain with a transaction-scoped advisory lock.
        self._connection.execute(
            "SELECT pg_advisory_xact_lock(hashtext('policyproof_audit_chain'))"
        )
        return super()._append_audit_unlocked(
            event_type=event_type,
            actor=actor,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            payload=payload,
        )

    def create_policy_version(self, module: Any, **kwargs: Any) -> Any:
        # Version numbers are allocated from MAX(version_number). Serialize each
        # policy model's allocator across processes to preserve monotonic versions.
        from app.dsl.typecheck import validate_module

        validate_module(module)
        with self._lock, self._connection:
            self._connection.execute(
                "SELECT pg_advisory_xact_lock(hashtext(?))",
                (f"policyproof_version:{module.module_id}",),
            )
            version_id = self._create_policy_version_unlocked(module, **kwargs)
        return self.get_policy_version(version_id)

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
        from datetime import UTC, datetime, timedelta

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
            params: list[Any] = [
                SpanJobStatus.PENDING.value,
                SpanJobStatus.RETRY_PENDING.value,
            ]
            build_clause = ""
            if build_id is not None:
                build_clause = " AND build_id = ?"
                params.append(build_id)
            row = self._connection.execute(
                f"""SELECT * FROM policy_build_span_jobs
                    WHERE status IN (?, ?) {build_clause}
                      AND attempts < max_attempts
                    ORDER BY build_id, ordinal
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED""",
                tuple(params),
            ).fetchone()
            if row is None:
                return None
            self._connection.execute(
                """UPDATE policy_build_span_jobs
                   SET status = ?, attempts = attempts + 1, lease_owner = ?,
                       lease_expires_at = ?, updated_at = ?
                   WHERE job_id = ?""",
                (
                    SpanJobStatus.LEASED.value,
                    worker_id,
                    expires,
                    now,
                    row["job_id"],
                ),
            )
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

    def _with_annotation_project_lock(self, project_id: str) -> None:
        self._connection.execute(
            "SELECT pg_advisory_xact_lock(hashtext(?))",
            (f"policyproof_annotation_project:{project_id}",),
        )

    def claim_annotation_assignment(self, **kwargs: Any) -> Any:
        project_id = str(kwargs["project_id"])
        with self._lock, self._connection:
            self._with_annotation_project_lock(project_id)
            return super().claim_annotation_assignment(**kwargs)

    def submit_case_annotation(self, **kwargs: Any) -> Any:
        assignment = self.get_annotation_assignment(str(kwargs["assignment_id"]))
        with self._lock, self._connection:
            self._with_annotation_project_lock(assignment.project_id)
            return super().submit_case_annotation(**kwargs)

    def submit_case_adjudication(self, **kwargs: Any) -> Any:
        project_id = str(kwargs["project_id"])
        with self._lock, self._connection:
            self._with_annotation_project_lock(project_id)
            return super().submit_case_adjudication(**kwargs)

    def set_annotation_project_status(self, project_id: str, status: Any, **kwargs: Any) -> Any:
        with self._lock, self._connection:
            self._with_annotation_project_lock(project_id)
            return super().set_annotation_project_status(project_id, status, **kwargs)
