from __future__ import annotations

import base64

import pytest
from app.dsl.ast import BOOL, Expr, PolicyModule, Rule, SymbolDecl
from app.examples import demo_claims, park_policy
from app.llm.provider import FixtureStructuredOutputProvider
from app.llm.schemas import AnswerRevisionEnvelope
from app.main import create_app
from app.observability.telemetry import MetricRegistry
from app.policy_builder.retrieval import (
    DeterministicHashEmbedder,
    build_symbol_embedding_records,
    preview_symbol_merge,
    search_symbols,
)
from app.runtime.isolation import IsolatedTaskRunner, IsolationLimits
from app.security.auth import AuthError, AuthSettings, Permission, Role, TokenService
from app.storage.postgres import _translate_sql
from app.storage.sqlite import SQLiteRepository, StorageNotFoundError
from app.storage.tenant import TenantScopedRepository
from app.verifier.models import Finding
from fastapi.testclient import TestClient


def _bootstrap(
    app: object,
    *,
    tenant_id: str,
    user_id: str,
    roles: tuple[Role, ...],
) -> str:
    repository = app.state.repository  # type: ignore[attr-defined]
    repository.create_tenant(tenant_id, name=f"Tenant {tenant_id}", actor="bootstrap")
    repository.upsert_user(
        user_id,
        email=f"{user_id}@example.test",
        display_name=user_id,
        actor="bootstrap",
    )
    repository.set_tenant_membership(
        tenant_id=tenant_id,
        user_id=user_id,
        roles=tuple(role.value for role in roles),
        actor="bootstrap",
    )
    return app.state.token_service.issue(  # type: ignore[attr-defined]
        user_id=user_id,
        tenant_id=tenant_id,
        roles=roles,
        email=f"{user_id}@example.test",
    )


def test_hmac_tokens_enforce_expiry_signature_and_permissions() -> None:
    service = TokenService(
        AuthSettings(required=True, secret="x" * 32, issuer="tests", clock_skew_seconds=0)
    )
    token = service.issue(
        user_id="alice",
        tenant_id="tenant-a",
        roles=(Role.REVIEWER,),
        now=1_000,
        ttl_seconds=60,
    )
    principal = service.verify(token, now=1_030)
    assert principal.allows(Permission.REVIEW_POLICY)
    assert not principal.allows(Permission.PUBLISH_POLICY)
    with pytest.raises(AuthError, match="expired"):
        service.verify(token, now=1_061)
    header, payload, signature = token.split(".")
    raw_signature = bytearray(base64.urlsafe_b64decode(signature + "=="))
    raw_signature[0] ^= 1
    tampered_signature = base64.urlsafe_b64encode(raw_signature).rstrip(b"=").decode("ascii")
    with pytest.raises(AuthError, match="signature"):
        service.verify(f"{header}.{payload}.{tampered_signature}", now=1_030)


def test_auth_rbac_and_tenant_isolation_through_api() -> None:
    app = create_app(auth_required=True, auth_secret="s" * 32)
    editor_token = _bootstrap(
        app,
        tenant_id="tenant-a",
        user_id="editor-a",
        roles=(Role.EDITOR,),
    )
    viewer_a = _bootstrap(
        app,
        tenant_id="tenant-a",
        user_id="viewer-a",
        roles=(Role.VIEWER,),
    )
    viewer_b = _bootstrap(
        app,
        tenant_id="tenant-b",
        user_id="viewer-b",
        roles=(Role.VIEWER,),
    )
    with TestClient(app) as client:
        assert client.get("/api/session").status_code == 401
        denied = client.post(
            "/api/documents",
            headers={"Authorization": f"Bearer {viewer_a}"},
            json={"source_name": "policy.txt", "text": "A rule."},
        )
        assert denied.status_code == 403
        created = client.post(
            "/api/documents",
            headers={"Authorization": f"Bearer {editor_token}"},
            json={"source_name": "policy.txt", "text": "A rule."},
        )
        assert created.status_code == 201, created.text
        document_id = created.json()["document_id"]
        own_read = client.get(
            f"/api/documents/{document_id}",
            headers={"Authorization": f"Bearer {viewer_a}"},
        )
        assert own_read.status_code == 200
        cross_tenant = client.get(
            f"/api/documents/{document_id}",
            headers={"Authorization": f"Bearer {viewer_b}"},
        )
        assert cross_tenant.status_code == 404


def test_tenant_facade_hides_cross_tenant_resources() -> None:
    repository = SQLiteRepository(":memory:")
    try:
        repository.create_tenant("a", name="A")
        repository.create_tenant("b", name="B")
        a = TenantScopedRepository(repository, "a")
        b = TenantScopedRepository(repository, "b")
        from app.documents.normalization import normalize_document

        document = normalize_document("Policy text", source_name="policy.txt")
        a.save_document(document, actor="alice")
        assert a.get_document(document.document_id) == document
        with pytest.raises(StorageNotFoundError):
            b.get_document(document.document_id)
    finally:
        repository.close()


def test_embedding_retrieval_persistence_and_merge_preview() -> None:
    module = PolicyModule(
        module_id="retrieval_policy",
        declarations=(
            SymbolDecl(
                symbol_id="available_budget",
                name="available budget",
                aliases=("funds",),
                sort=BOOL,
                description="Whether sufficient money is available",
            ),
            SymbolDecl(
                symbol_id="enough_money",
                name="enough money",
                aliases=("sufficient funds",),
                sort=BOOL,
                description="Whether the customer has enough budget",
            ),
            SymbolDecl(
                symbol_id="approved",
                name="approved",
                sort=BOOL,
                description="Whether the request is approved",
            ),
        ),
        rules=(
            Rule(
                rule_id="budget_approval",
                name="Budget permits approval",
                guard=Expr.ref("available_budget"),
                assertion=Expr.ref("approved"),
                author="reviewer",
            ),
        ),
    )
    embedder = DeterministicHashEmbedder(dimensions=64)
    hits = search_symbols(module, "customer budget funds", embedder=embedder)
    assert hits[0].symbol_id in {"available_budget", "enough_money"}
    preview = preview_symbol_merge(
        module,
        source_symbol_id="available_budget",
        target_symbol_id="enough_money",
    )
    assert preview.compatible
    assert preview.affected_rule_ids == ("budget_approval",)

    repository = SQLiteRepository(":memory:")
    try:
        records = build_symbol_embedding_records(module, embedder=embedder)
        assert (
            repository.save_symbol_embeddings(
                model_id=module.module_id,
                policy_semantic_hash="hash",
                records=records,
            )
            == 3
        )
        loaded = repository.load_symbol_embeddings(
            model_id=module.module_id,
            policy_semantic_hash="hash",
            embedding_model=embedder.model_id,
        )
        assert len(loaded) == 3
        assert len(loaded[0]["vector"]) == 64
    finally:
        repository.close()


def test_isolated_solver_returns_checked_result() -> None:
    runner = IsolatedTaskRunner(
        limits=IsolationLimits(
            wall_timeout_seconds=15,
            memory_limit_mb=2_048,
            cpu_limit_seconds=10,
        )
    )
    result = runner.verify_claim(park_policy(), demo_claims()["valid"])
    assert result.finding == Finding.VALID


def test_isolated_provider_returns_schema_validated_result() -> None:
    envelope = AnswerRevisionEnvelope(
        revision_id="revision_1",
        reviser_id="fixture",
        revised_answer="The revised answer.",
        change_summary=("Corrected the conclusion.",),
    )
    runner = IsolatedTaskRunner(
        limits=IsolationLimits(
            wall_timeout_seconds=15,
            memory_limit_mb=2_048,
            cpu_limit_seconds=10,
        )
    )
    result = runner.provider_generate(
        FixtureStructuredOutputProvider([envelope]),
        schema=AnswerRevisionEnvelope,
        system_prompt="Return a revision.",
        payload={"answer": "original"},
    )
    assert result.parsed == envelope
    assert result.provider == "fixture"


def test_metrics_registry_and_postgres_sql_adapter() -> None:
    registry = MetricRegistry()
    registry.increment(
        "policyproof_test_events",
        labels={"operation": "test", "result": "OK"},
    )
    registry.observe(
        "policyproof_test_seconds",
        0.02,
        labels={"operation": "test", "result": "OK"},
    )
    output = registry.render_prometheus()
    assert "policyproof_test_events_total" in output
    assert "policyproof_test_seconds_bucket" in output
    assert _translate_sql("SELECT * FROM jobs WHERE id = ? LIMIT ?") == (
        "SELECT * FROM jobs WHERE id = %s LIMIT %s"
    )
    translated = _translate_sql("INSERT OR IGNORE INTO models (id) VALUES (?)")
    assert translated == "INSERT INTO models (id) VALUES (%s) ON CONFLICT DO NOTHING"
