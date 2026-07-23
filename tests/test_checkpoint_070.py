from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from app.dsl.hashes import module_semantic_hash
from app.evaluation.harness import EvaluationCase, run_evaluation
from app.evaluation.pilot import load_pilot_manifest, run_pilot_benchmark
from app.examples import demo_claims, park_policy
from app.llm.schemas import TranslationEnvelope
from app.main import create_app
from app.policy_builder.builds import BuildStatus, PolicyBuild, compose_build
from app.policy_builder.retrieval import preview_symbol_merge
from app.runtime.isolation import IsolatedExecutionTimeout, IsolatedTaskRunner
from app.security.auth import AuthSettings, Role, TokenService
from app.storage.sqlite import SQLiteRepository
from app.storage.tenant import TenantScopedRepository
from app.verifier.models import Finding
from fastapi.testclient import TestClient

ROOT = Path(__file__).parents[1]
CORPUS_ROOT = ROOT / "evals" / "corpus" / "v0.1"
PILOT_MANIFEST = ROOT / "evals" / "pilot" / "v0.1" / "manifest.json"


def _translation(translator_id: str = "t1") -> str:
    module = park_policy()
    return TranslationEnvelope(
        claims=(demo_claims()["valid"].model_copy(update={"claim_id": translator_id}),),
        translator_id=translator_id,
        policy_model_id=module.module_id,
        policy_semantic_hash=module_semantic_hash(module),
    ).model_dump_json()


def _authenticated_app(role: Role) -> tuple[object, str]:
    secret = "s" * 48
    app = create_app(db_path=":memory:", auth_required=True, auth_secret=secret)
    repository = app.state.repository
    repository.create_tenant("tenant-a", name="Tenant A", actor="bootstrap")
    repository.upsert_user("user-a", email="a@example.test", actor="bootstrap")
    repository.set_tenant_membership(
        tenant_id="tenant-a",
        user_id="user-a",
        roles=(role.value,),
        actor="bootstrap",
    )
    token = TokenService(AuthSettings(required=True, secret=secret)).issue(
        user_id="user-a",
        tenant_id="tenant-a",
        roles=(role,),
    )
    return app, token


def test_route_level_permissions_allow_verifier_translation_but_not_edit() -> None:
    app, token = _authenticated_app(Role.VERIFIER)
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(app) as client:
        response = client.post(
            "/api/translations/validate",
            headers=headers,
            json={
                "policy_model": park_policy().model_dump(mode="json"),
                "raw_output": _translation(),
            },
        )
        assert response.status_code == 200
        denied = client.post(
            "/api/documents",
            headers=headers,
            json={
                "source_name": "x.txt",
                "media_type": "text/plain",
                "text": "policy",
                "actor": "user-a",
            },
        )
        assert denied.status_code == 403
        assert denied.json()["detail"] == "Permission EDIT_POLICY is required."


def test_metrics_requires_view_metrics_and_session_token_can_be_revoked() -> None:
    app, token = _authenticated_app(Role.VERIFIER)
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(app) as client:
        assert client.get("/metrics", headers=headers).status_code == 403
        revoked = client.post("/api/session/revoke", headers=headers)
        assert revoked.status_code == 200
        assert revoked.json()["revoked"] is True
        rejected = client.get("/api/session", headers=headers)
        assert rejected.status_code == 401
        assert rejected.json()["error_code"] == "TOKEN_REVOKED"


def test_tenant_audit_query_does_not_use_a_global_recent_window() -> None:
    repository = SQLiteRepository(":memory:")
    try:
        repository.create_tenant("a", name="A", actor="system")
        repository.create_tenant("b", name="B", actor="system")
        repository.bind_resource_tenant(
            resource_type="DOCUMENT", resource_id="doc-a", tenant_id="a"
        )
        repository.bind_resource_tenant(
            resource_type="DOCUMENT", resource_id="doc-b", tenant_id="b"
        )
        with repository._lock, repository._connection:  # noqa: SLF001
            repository._append_audit_unlocked(  # noqa: SLF001
                event_type="A_EVENT",
                actor="a",
                aggregate_type="DOCUMENT",
                aggregate_id="doc-a",
                payload={},
            )
            for index in range(550):
                repository._append_audit_unlocked(  # noqa: SLF001
                    event_type="B_EVENT",
                    actor="b",
                    aggregate_type="DOCUMENT",
                    aggregate_id="doc-b",
                    payload={"index": index},
                )
        scoped = TenantScopedRepository(repository, "a")
        events = scoped.list_audit_events(limit=10)
        assert any(item["event_type"] == "A_EVENT" for item in events)
        assert all(
            (item["aggregate_type"], item["aggregate_id"])
            in {("DOCUMENT", "doc-a"), ("TENANT", "a")}
            for item in events
        )
        assert all(item["event_type"] != "B_EVENT" for item in events)
    finally:
        repository.close()


def test_isolation_receiver_is_closed_when_wait_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = IsolatedTaskRunner()
    receiver = SimpleNamespace(closed=False, close=lambda: setattr(receiver, "closed", True))
    sender = SimpleNamespace()
    process = SimpleNamespace()
    monkeypatch.setattr(runner.context, "Pipe", lambda duplex=False: (receiver, sender))
    monkeypatch.setattr(runner.context, "Process", lambda **kwargs: process)

    def fail_wait(*args, **kwargs):
        raise IsolatedExecutionTimeout("timeout")

    monkeypatch.setattr(runner, "_wait", fail_wait)
    with pytest.raises(IsolatedExecutionTimeout):
        runner.verify_claim(park_policy(), demo_claims()["valid"])
    assert receiver.closed


def test_not_reference_is_included_in_merge_preview() -> None:
    module = park_policy()
    preview = preview_symbol_merge(
        module,
        source_symbol_id="is_low_season",
        target_symbol_id="is_entry_allowed",
    )
    assert "regular_fee" in preview.affected_rule_ids


def test_zero_span_build_cannot_be_composed() -> None:
    empty = PolicyBuild(
        build_id="build-empty",
        model_id="model-empty",
        document_id="doc-empty",
        status=BuildStatus.READY_TO_COMPOSE,
        actor="alice",
        jobs=(),
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
    )

    class Repository:
        def get_policy_build(self, build_id):
            return empty

    with pytest.raises(ValueError, match="at least one accepted span job"):
        compose_build(Repository(), build_id="build-empty", actor="alice")


def test_evaluation_reports_exact_finding_confusion() -> None:
    module = park_policy()
    cases = [
        EvaluationCase(
            case_id=name,
            policy_model=module,
            claim=claim,
            expected_finding={
                "valid": Finding.VALID,
                "invalid": Finding.INVALID,
                "satisfiable": Finding.SATISFIABLE_BUT_NOT_ENTAILED,
                "impossible": Finding.IMPOSSIBLE_PREMISES,
            }[name],
        )
        for name, claim in demo_claims().items()
    ]
    report = run_evaluation(cases)
    assert report.exact_match_accuracy == 1.0
    assert report.per_finding_accuracy[Finding.INVALID.value] == 1.0
    assert report.finding_confusion[Finding.INVALID.value][Finding.INVALID.value] == 1


def test_pilot_manifest_and_sample_regression() -> None:
    manifest = load_pilot_manifest(PILOT_MANIFEST)
    assert manifest.case_count == 600
    assert manifest.gold_claim_count == 720
    report = run_pilot_benchmark(CORPUS_ROOT, PILOT_MANIFEST, limit=12)
    assert report.intake_contract_rate == 1.0
    assert report.alignment_exact_rate == 1.0
    assert report.evaluation.exact_match_accuracy == 1.0
    # Small samples cannot meet the 99% Wilson lower-bound release gate.
    assert not report.release_gate_passed
