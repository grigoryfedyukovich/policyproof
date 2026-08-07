from __future__ import annotations

import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, RLock
from typing import Any

import pytest
from app.storage.postgres import (
    PostgresRepository,
    _PsycopgCompatConnection,
    _split_postgres_statements,
    _translate_sql,
)
from app.storage.sqlite import StorageConflictError, StorageNotFoundError
from phase2_storage_support import make_document


class _Result:
    def __init__(self, *, rowcount: int = 0, row: dict[str, Any] | None = None) -> None:
        self.rowcount = rowcount
        self._row = row

    def fetchone(self) -> dict[str, Any] | None:
        return self._row


class _Transaction:
    def __init__(self, events: list[tuple[str, Any]]) -> None:
        self.events = events

    def __enter__(self) -> _Transaction:
        self.events.append(("transaction-enter", None))
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool:
        self.events.append(("transaction-exit", exc_type))
        return False


class _Cursor:
    def __init__(self, events: list[tuple[str, Any]]) -> None:
        self.events = events

    def executemany(self, sql: str, params: Any) -> _Result:
        values = tuple(params)
        self.events.append((sql, values))
        return _Result(rowcount=len(values))


class _RawConnection:
    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []
        self.closed = False

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _Result:
        self.events.append((sql, params))
        return _Result()

    def cursor(self) -> _Cursor:
        return _Cursor(self.events)

    def transaction(self) -> _Transaction:
        return _Transaction(self.events)

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT * FROM items WHERE id = ?", "SELECT * FROM items WHERE id = %s"),
        (
            "SELECT '?' AS literal, value FROM items WHERE id = ?",
            "SELECT '?' AS literal, value FROM items WHERE id = %s",
        ),
        ('SELECT "?" FROM items WHERE id = ?', 'SELECT "?" FROM items WHERE id = %s'),
        (
            "SELECT $$?$$, value FROM items WHERE id = ?",
            "SELECT $$?$$, value FROM items WHERE id = %s",
        ),
        (
            "SELECT $body$?$body$, value FROM items WHERE id = ?",
            "SELECT $body$?$body$, value FROM items WHERE id = %s",
        ),
        ("SELECT 1 -- ?\nWHERE value = ?", "SELECT 1 -- ?\nWHERE value = %s"),
        (
            "SELECT /* ? */ value FROM items WHERE id = ?",
            "SELECT /* ? */ value FROM items WHERE id = %s",
        ),
        (
            "INSERT OR IGNORE INTO items (id, value) VALUES (?, ?);",
            "INSERT INTO items (id, value) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        ),
        (
            "  insert   or   ignore   into items (id) values (?)",
            "  INSERT INTO items (id) values (%s) ON CONFLICT DO NOTHING",
        ),
    ],
)
def test_translate_sql_preserves_quoted_question_marks(sql: str, expected: str) -> None:
    assert _translate_sql(sql) == expected


def test_translate_sql_does_not_rewrite_insert_or_ignore_inside_literal() -> None:
    sql = "SELECT 'INSERT OR IGNORE INTO x VALUES (?)' WHERE id = ?"
    assert _translate_sql(sql) == "SELECT 'INSERT OR IGNORE INTO x VALUES (?)' WHERE id = %s"


def test_split_postgres_statements_handles_function_bodies_and_comments() -> None:
    script = """
    -- preamble with a semicolon ;
    CREATE TABLE sample (value TEXT);
    CREATE FUNCTION sample_fn() RETURNS void AS $$
    BEGIN
        PERFORM ';';
        /* nested ; comment /* still nested ; */ complete */
    END;
    $$ LANGUAGE plpgsql;
    INSERT INTO sample(value) VALUES ('a;''b');
    """
    statements = _split_postgres_statements(script)
    assert len(statements) == 3
    assert statements[0].endswith("CREATE TABLE sample (value TEXT)")
    assert "PERFORM ';';" in statements[1]
    assert "END;" in statements[1]
    assert statements[2] == "INSERT INTO sample(value) VALUES ('a;''b')"


def test_split_postgres_statements_handles_tagged_dollar_quotes() -> None:
    statements = _split_postgres_statements(
        "CREATE FUNCTION f() RETURNS text AS $body$ SELECT ';'; $body$ LANGUAGE SQL; SELECT 2;"
    )
    assert len(statements) == 2
    assert "$body$ SELECT ';'; $body$" in statements[0]
    assert statements[1] == "SELECT 2"


@pytest.mark.parametrize(
    "script",
    [
        "SELECT 'unterminated",
        'SELECT "unterminated',
        "SELECT $$unterminated",
        "SELECT /* unterminated",
    ],
)
def test_split_postgres_statements_rejects_unterminated_constructs(script: str) -> None:
    with pytest.raises(ValueError, match="unterminated"):
        _split_postgres_statements(script)


def test_packaged_migrations_split_without_breaking_procedural_blocks() -> None:
    migration_root = Path("backend/app/storage/migrations/postgres")
    migrations = sorted(migration_root.glob("*.sql"))
    assert [item.name for item in migrations] == [
        "0001_initial.sql",
        "0002_annotation_projects.sql",
        "0003_tenant_rls.sql",
        "0004_annotation_progress.sql",
    ]
    statements = {
        path.name: _split_postgres_statements(path.read_text(encoding="utf-8"))
        for path in migrations
    }
    rls_statements = statements["0003_tenant_rls.sql"]
    assert any("DO $$" in statement and "FOR item IN" in statement for statement in rls_statements)
    assert any(
        "CREATE OR REPLACE FUNCTION policyproof_owns" in statement for statement in rls_statements
    )
    assert all(statement.strip() for values in statements.values() for statement in values)


def test_rls_migration_references_real_annotation_table_names() -> None:
    migration = Path("backend/app/storage/migrations/postgres/0003_tenant_rls.sql").read_text(
        encoding="utf-8"
    )
    assert "ON benchmark_case_annotations" in migration
    assert "ON benchmark_case_adjudications" in migration
    assert "ON case_annotations" not in migration
    assert "ON case_adjudications" not in migration


def test_compat_connection_translates_executes_and_manages_nested_transactions() -> None:
    raw = _RawConnection()
    connection = _PsycopgCompatConnection(raw)

    connection.execute("SELECT ?", (1,))
    connection.executemany("INSERT OR IGNORE INTO x VALUES (?)", [(1,), (2,)])
    connection.executescript("SELECT ';'; SELECT 2;")
    with connection:
        with connection:
            pass
    connection.close()

    assert raw.events[0] == ("SELECT %s", (1,))
    assert raw.events[1][0] == "INSERT INTO x VALUES (%s) ON CONFLICT DO NOTHING"
    assert raw.events[2] == ("SELECT ';'", ())
    assert raw.events[3] == ("SELECT 2", ())
    assert [event[0] for event in raw.events].count("transaction-enter") == 2
    assert [event[0] for event in raw.events].count("transaction-exit") == 2
    assert raw.closed


def test_compat_connection_rejects_unbalanced_transaction_exit() -> None:
    connection = _PsycopgCompatConnection(_RawConnection())
    with pytest.raises(RuntimeError, match="not entered"):
        connection.__exit__(None, None, None)


class _ScopeConnection:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.depth = 0

    def __enter__(self) -> _ScopeConnection:
        self.depth += 1
        return self

    def __exit__(self, *args: Any) -> None:
        self.depth -= 1

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _Result:
        self.calls.append((sql, params))
        return _Result()


def _repository_with_scope_connection() -> tuple[PostgresRepository, _ScopeConnection]:
    repository = object.__new__(PostgresRepository)
    repository._lock = RLock()
    connection = _ScopeConnection()
    repository._connection = connection
    repository._request_tenant_id = None
    return repository, connection


def test_request_scope_sets_transaction_local_tenant_and_restores_nested_state() -> None:
    repository, connection = _repository_with_scope_connection()
    with repository.request_scope("tenant-a"):
        assert repository._request_tenant_id == "tenant-a"
        with repository.request_scope("tenant-b", bypass_rls=True):
            assert repository._request_tenant_id == "tenant-b"
        assert repository._request_tenant_id == "tenant-a"
    assert repository._request_tenant_id is None
    assert [params for _, params in connection.calls] == [
        ("tenant-a",),
        ("off",),
        ("tenant-b",),
        ("on",),
    ]
    assert connection.depth == 0


@pytest.mark.parametrize("tenant_id", ["", "   "])
def test_request_scope_rejects_blank_tenant_id(tenant_id: str) -> None:
    repository, _ = _repository_with_scope_connection()
    with pytest.raises(ValueError, match="blank"):
        with repository.request_scope(tenant_id):
            pass


class _BindingConnection(_ScopeConnection):
    def __init__(
        self,
        *,
        inserted: int,
        existing_tenant: str | None = None,
    ) -> None:
        super().__init__()
        self.inserted = inserted
        self.existing_tenant = existing_tenant

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _Result:
        self.calls.append((sql, params))
        if sql.lstrip().startswith("INSERT INTO resource_tenants"):
            return _Result(rowcount=self.inserted)
        if sql.lstrip().startswith("SELECT tenant_id FROM resource_tenants"):
            row = None if self.existing_tenant is None else {"tenant_id": self.existing_tenant}
            return _Result(row=row)
        return _Result()


@pytest.mark.parametrize(
    ("inserted", "existing_tenant"),
    [(1, None), (0, "tenant-a")],
)
def test_generated_resource_binding_accepts_insert_or_same_tenant(
    inserted: int,
    existing_tenant: str | None,
) -> None:
    repository = object.__new__(PostgresRepository)
    repository._request_tenant_id = "tenant-a"
    repository._connection = _BindingConnection(
        inserted=inserted,
        existing_tenant=existing_tenant,
    )
    repository._bind_generated_resource_unlocked(
        resource_type="document",
        resource_id="doc-1",
    )
    assert repository._connection.calls[0][1][:3] == ("DOCUMENT", "doc-1", "tenant-a")


def test_generated_resource_binding_is_noop_outside_request_scope() -> None:
    repository = object.__new__(PostgresRepository)
    repository._request_tenant_id = None
    connection = _BindingConnection(inserted=1)
    repository._connection = connection
    repository._bind_generated_resource_unlocked(
        resource_type="DOCUMENT",
        resource_id="doc-1",
    )
    assert connection.calls == []


@pytest.mark.parametrize("existing_tenant", [None, "tenant-b"])
def test_generated_resource_binding_rejects_hidden_or_other_tenant(
    existing_tenant: str | None,
) -> None:
    repository = object.__new__(PostgresRepository)
    repository._request_tenant_id = "tenant-a"
    repository._connection = _BindingConnection(
        inserted=0,
        existing_tenant=existing_tenant,
    )
    with pytest.raises(StorageConflictError, match="another tenant"):
        repository._bind_generated_resource_unlocked(
            resource_type="DOCUMENT",
            resource_id="doc-1",
        )


def _live_postgres_dsn() -> str:
    dsn = os.getenv("POLICYPROOF_TEST_POSTGRES_DSN", "").strip()
    if not dsn:
        pytest.skip("POLICYPROOF_TEST_POSTGRES_DSN is not configured")
    if os.getenv("POLICYPROOF_ALLOW_POSTGRES_TEST_RESET") != "1":
        pytest.skip("destructive PostgreSQL reset was not explicitly enabled")
    return dsn


@pytest.fixture(scope="module")
def live_postgres_repository() -> Iterator[PostgresRepository]:
    dsn = _live_postgres_dsn()
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(dsn, autocommit=True, connect_timeout=10) as connection:
        database_name = connection.execute("SELECT current_database()").fetchone()[0]
        if "test" not in str(database_name).lower():
            pytest.fail("refusing to reset a PostgreSQL database whose name lacks 'test'")
        connection.execute("DROP SCHEMA public CASCADE")
        connection.execute("CREATE SCHEMA public")

    repository = PostgresRepository(dsn)
    repository.create_tenant("tenant-a", name="Tenant A", actor="phase2")
    repository.create_tenant("tenant-b", name="Tenant B", actor="phase2")
    try:
        yield repository
    finally:
        repository.close()


@pytest.mark.postgres
def test_live_postgres_migrations_are_complete_and_idempotent(
    live_postgres_repository: PostgresRepository,
) -> None:
    rows = live_postgres_repository._connection.execute(
        "SELECT version FROM schema_migrations ORDER BY version"
    ).fetchall()
    assert [row["version"] for row in rows] == [
        "0001_initial",
        "0002_annotation_projects",
        "0003_tenant_rls",
        "0004_annotation_progress",
    ]
    live_postgres_repository._init_schema()
    rows_after = live_postgres_repository._connection.execute(
        "SELECT version FROM schema_migrations ORDER BY version"
    ).fetchall()
    assert [row["version"] for row in rows_after] == [row["version"] for row in rows]


def _install_rls_test_role(repository: PostgresRepository) -> str:
    role = "policyproof_phase2_rls_test"
    raw = repository._connection.raw
    with raw.transaction():
        raw.execute(
            f"""DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                    CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS;
                END IF;
            END $$"""
        )
        raw.execute(f"GRANT USAGE ON SCHEMA public TO {role}")
        raw.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}"
        )
        raw.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}")
        raw.execute(f"GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO {role}")
    return role


@pytest.mark.postgres
def test_live_postgres_rls_prebinding_and_cross_tenant_isolation(
    live_postgres_repository: PostgresRepository,
) -> None:
    repository = live_postgres_repository
    role = _install_rls_test_role(repository)
    raw = repository._connection.raw
    raw.execute(f"SET ROLE {role}")
    try:
        document_a = make_document(
            "Phase two tenant A policy.",
            source_name="phase2-a.txt",
        )
        document_b = make_document(
            "Phase two tenant B policy.",
            source_name="phase2-b.txt",
        )
        with repository.request_scope("tenant-a"):
            repository.save_document(document_a, actor="tenant-a-user")
            assert repository.get_document(document_a.document_id) == document_a
        with repository.request_scope("tenant-b"):
            repository.save_document(document_b, actor="tenant-b-user")
            assert repository.get_document(document_b.document_id) == document_b
            with pytest.raises(StorageNotFoundError):
                repository.get_document(document_a.document_id)
        with repository.request_scope("tenant-a"):
            with pytest.raises(StorageNotFoundError):
                repository.get_document(document_b.document_id)
            assert [item["document_id"] for item in repository.list_documents()] == [
                document_a.document_id
            ]
    finally:
        raw.execute("RESET ROLE")
        raw.commit()


@pytest.mark.postgres
def test_live_postgres_transaction_rolls_back_partial_document_write(
    live_postgres_repository: PostgresRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = live_postgres_repository
    document = make_document(
        "Phase two rollback policy.",
        source_name="phase2-rollback.txt",
    )

    original = repository._append_audit_unlocked

    def fail_audit(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("forced audit failure")

    monkeypatch.setattr(repository, "_append_audit_unlocked", fail_audit)
    with pytest.raises(RuntimeError, match="forced audit failure"):
        repository.save_document(document, actor="phase2")
    monkeypatch.setattr(repository, "_append_audit_unlocked", original)
    with pytest.raises(StorageNotFoundError):
        repository.get_document(document.document_id)


@pytest.mark.postgres
def test_live_postgres_concurrent_lease_returns_one_unique_job(
    live_postgres_repository: PostgresRepository,
) -> None:
    dsn = _live_postgres_dsn()
    document = make_document(
        "Phase two concurrent lease policy.",
        source_name="phase2-lease.txt",
    )
    live_postgres_repository.save_document(document, actor="phase2")
    build = live_postgres_repository.create_policy_build(
        model_id="phase2-concurrent-model",
        document_id=document.document_id,
        actor="phase2",
    )

    first = PostgresRepository(dsn)
    second = PostgresRepository(dsn)
    barrier = Barrier(2)

    def lease(repository: PostgresRepository, worker: str) -> str | None:
        barrier.wait(timeout=5)
        job = repository.lease_next_span_job(
            worker_id=worker,
            build_id=build.build_id,
        )
        return None if job is None else job.job_id

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(
                    lambda pair: lease(*pair),
                    ((first, "worker-a"), (second, "worker-b")),
                    timeout=15,
                )
            )
    finally:
        first.close()
        second.close()

    claimed = [result for result in results if result is not None]
    assert claimed == [build.jobs[0].job_id]
