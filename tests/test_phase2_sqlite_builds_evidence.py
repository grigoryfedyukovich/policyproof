from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from app.policy_builder.builds import BuildStatus, SpanJobStatus
from app.policy_builder.retrieval import SymbolEmbeddingRecord
from app.storage.sqlite import (
    SQLiteRepository,
    StorageConflictError,
    StorageNotFoundError,
)
from phase2_storage_support import (
    make_bundle,
    make_claim,
    make_composition,
    make_document,
    make_module,
    make_refinement_result,
    make_verification_result,
)


@pytest.fixture
def repository() -> Iterator[SQLiteRepository]:
    value = SQLiteRepository(":memory:")
    try:
        yield value
    finally:
        value.close()


def _stored_build(
    repository: SQLiteRepository,
    *,
    text: str = "First rule.\n\nSecond rule.",
    model_id: str = "phase2_build",
):
    document = make_document(text)
    repository.save_document(document)
    return document, repository.create_policy_build(
        model_id=model_id,
        document_id=document.document_id,
        actor="builder@example.com",
    )


def test_create_build_requires_existing_document(repository: SQLiteRepository) -> None:
    with pytest.raises(StorageNotFoundError):
        repository.create_policy_build(
            model_id="missing-document-build",
            document_id="doc_missing",
            actor="builder",
        )


def test_create_build_rejects_base_version_from_other_model(
    repository: SQLiteRepository,
) -> None:
    document = make_document()
    repository.save_document(document)
    version = repository.create_policy_version(
        make_module(document.document_id, module_id="base-model"),
        actor="alice",
    )

    with pytest.raises(StorageConflictError, match="different policy model"):
        repository.create_policy_build(
            model_id="other-model",
            document_id=document.document_id,
            actor="builder",
            base_version_id=version.version_id,
        )


def test_create_build_materializes_ordered_span_jobs(repository: SQLiteRepository) -> None:
    document, build = _stored_build(repository)

    assert build.status == BuildStatus.PENDING
    assert len(build.jobs) == len(document.spans) == 2
    assert [job.ordinal for job in build.jobs] == [0, 1]
    assert [job.span_id for job in build.jobs] == [span.span_id for span in document.spans]
    assert all(job.status == SpanJobStatus.PENDING for job in build.jobs)


def test_missing_build_and_job_raise_not_found(repository: SQLiteRepository) -> None:
    with pytest.raises(StorageNotFoundError):
        repository.get_policy_build("build_missing")
    with pytest.raises(StorageNotFoundError):
        repository.get_span_job("job_missing")


@pytest.mark.parametrize("worker_id", ["", "   "])
def test_lease_requires_worker_id(repository: SQLiteRepository, worker_id: str) -> None:
    _stored_build(repository)
    with pytest.raises(ValueError, match="worker_id"):
        repository.lease_next_span_job(worker_id=worker_id)


@pytest.mark.parametrize("lease_seconds", [0, 4, 3_601, 10_000])
def test_lease_rejects_out_of_range_duration(
    repository: SQLiteRepository,
    lease_seconds: int,
) -> None:
    _stored_build(repository)
    with pytest.raises(ValueError, match="between 5 and 3600"):
        repository.lease_next_span_job(
            worker_id="worker",
            lease_seconds=lease_seconds,
        )


def test_lease_can_be_filtered_to_one_build(repository: SQLiteRepository) -> None:
    _, first = _stored_build(repository, text="First.", model_id="first")
    _, second = _stored_build(repository, text="Second.", model_id="second")

    leased = repository.lease_next_span_job(
        worker_id="worker",
        build_id=second.build_id,
    )

    assert leased is not None
    assert leased.build_id == second.build_id
    assert repository.get_policy_build(first.build_id).status == BuildStatus.PENDING
    assert repository.get_policy_build(second.build_id).status == BuildStatus.IN_PROGRESS


def test_lease_returns_none_when_no_runnable_job(repository: SQLiteRepository) -> None:
    _, build = _stored_build(repository, text="One.")
    leased = repository.lease_next_span_job(worker_id="worker", build_id=build.build_id)
    assert leased is not None
    assert repository.lease_next_span_job(worker_id="other", build_id=build.build_id) is None


def test_heartbeat_rejects_wrong_owner_and_expired_lease(repository: SQLiteRepository) -> None:
    _, build = _stored_build(repository, text="One.")
    leased = repository.lease_next_span_job(worker_id="worker-a", build_id=build.build_id)
    assert leased is not None

    with pytest.raises(StorageConflictError, match="another worker"):
        repository.heartbeat_span_job(
            job_id=leased.job_id,
            worker_id="worker-b",
        )

    past = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
    with repository._lock, repository._connection:
        repository._connection.execute(
            "UPDATE policy_build_span_jobs SET lease_expires_at = ? WHERE job_id = ?",
            (past, leased.job_id),
        )
    with pytest.raises(StorageConflictError, match="expired"):
        repository.heartbeat_span_job(
            job_id=leased.job_id,
            worker_id="worker-a",
        )


@pytest.mark.parametrize("lease_seconds", [0, 4, 3_601])
def test_heartbeat_rejects_invalid_duration(
    repository: SQLiteRepository,
    lease_seconds: int,
) -> None:
    _, build = _stored_build(repository, text="One.")
    leased = repository.lease_next_span_job(worker_id="worker", build_id=build.build_id)
    assert leased is not None
    with pytest.raises(ValueError, match="between 5 and 3600"):
        repository.heartbeat_span_job(
            job_id=leased.job_id,
            worker_id="worker",
            lease_seconds=lease_seconds,
        )


def test_expired_lease_returns_to_retry_queue(repository: SQLiteRepository) -> None:
    _, build = _stored_build(repository, text="One.")
    leased = repository.lease_next_span_job(worker_id="worker-a", build_id=build.build_id)
    assert leased is not None
    past = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
    with repository._lock, repository._connection:
        repository._connection.execute(
            "UPDATE policy_build_span_jobs SET lease_expires_at = ? WHERE job_id = ?",
            (past, leased.job_id),
        )

    replacement = repository.lease_next_span_job(
        worker_id="worker-b",
        build_id=build.build_id,
    )

    assert replacement is not None
    assert replacement.job_id == leased.job_id
    assert replacement.lease_owner == "worker-b"
    assert replacement.attempts == 2


def test_expired_final_attempt_dead_letters_job_and_fails_build(
    repository: SQLiteRepository,
) -> None:
    _, build = _stored_build(repository, text="One.")
    leased = repository.lease_next_span_job(worker_id="worker", build_id=build.build_id)
    assert leased is not None
    past = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
    with repository._lock, repository._connection:
        repository._connection.execute(
            """UPDATE policy_build_span_jobs
               SET attempts = max_attempts, lease_expires_at = ?
               WHERE job_id = ?""",
            (past, leased.job_id),
        )

    assert repository.lease_next_span_job(worker_id="other", build_id=build.build_id) is None
    assert repository.get_span_job(leased.job_id).status == SpanJobStatus.DEAD_LETTER
    assert repository.get_policy_build(build.build_id).status == BuildStatus.FAILED


def test_fail_job_requires_current_lease_owner(repository: SQLiteRepository) -> None:
    _, build = _stored_build(repository, text="One.")
    pending = build.jobs[0]
    with pytest.raises(StorageConflictError, match="not leased"):
        repository.fail_span_job(
            job_id=pending.job_id,
            worker_id="worker",
            error="failed",
            actor="worker",
        )

    leased = repository.lease_next_span_job(worker_id="worker-a", build_id=build.build_id)
    assert leased is not None
    with pytest.raises(StorageConflictError, match="not leased"):
        repository.fail_span_job(
            job_id=leased.job_id,
            worker_id="worker-b",
            error="failed",
            actor="worker-b",
        )


def test_fail_missing_job_raises_not_found(repository: SQLiteRepository) -> None:
    with pytest.raises(StorageNotFoundError):
        repository.fail_span_job(
            job_id="missing",
            worker_id="worker",
            error="failed",
            actor="worker",
        )


def test_fail_job_truncates_persisted_and_audited_error(repository: SQLiteRepository) -> None:
    _, build = _stored_build(repository, text="One.")
    leased = repository.lease_next_span_job(worker_id="worker", build_id=build.build_id)
    assert leased is not None
    error = "x" * 20_000

    failed = repository.fail_span_job(
        job_id=leased.job_id,
        worker_id="worker",
        error=error,
        actor="worker",
    )

    assert failed.last_error == "x" * 10_000
    event = next(
        event
        for event in repository.list_audit_events(aggregate_id=build.build_id)
        if event["event_type"] == "POLICY_BUILD_SPAN_FAILED"
    )
    assert event["payload"]["error"] == "x" * 1_000


def test_update_missing_build_span_raises_not_found(repository: SQLiteRepository) -> None:
    with pytest.raises(StorageNotFoundError):
        repository.update_policy_build_span(
            build_id="missing",
            span_id="missing",
            status=SpanJobStatus.ACCEPTED,
            raw_output="{}",
            proposal={},
            diagnostics=[],
            actor="worker",
        )


def test_build_status_transitions_from_span_updates(repository: SQLiteRepository) -> None:
    document, build = _stored_build(repository)
    first, second = document.spans

    in_progress = repository.update_policy_build_span(
        build_id=build.build_id,
        span_id=first.span_id,
        status=SpanJobStatus.ACCEPTED,
        raw_output="{}",
        proposal={"span_ids": [first.span_id]},
        diagnostics=[],
        actor="worker",
    )
    assert in_progress.status == BuildStatus.IN_PROGRESS

    review = repository.update_policy_build_span(
        build_id=build.build_id,
        span_id=second.span_id,
        status=SpanJobStatus.REPAIR_REQUIRED,
        raw_output="invalid",
        proposal=None,
        diagnostics=[{"code": "INVALID"}],
        actor="worker",
    )
    assert review.status == BuildStatus.REVIEW_REQUIRED

    ready = repository.update_policy_build_span(
        build_id=build.build_id,
        span_id=second.span_id,
        status=SpanJobStatus.ACCEPTED,
        raw_output="{}",
        proposal={"span_ids": [second.span_id]},
        diagnostics=[],
        actor="worker",
    )
    assert ready.status == BuildStatus.READY_TO_COMPOSE


def test_dead_letter_span_update_fails_build(repository: SQLiteRepository) -> None:
    document, build = _stored_build(repository, text="One.")
    updated = repository.update_policy_build_span(
        build_id=build.build_id,
        span_id=document.spans[0].span_id,
        status=SpanJobStatus.DEAD_LETTER,
        raw_output="",
        proposal=None,
        diagnostics=[],
        actor="worker",
    )
    assert updated.status == BuildStatus.FAILED


def test_save_build_composition_round_trip_and_missing_build(
    repository: SQLiteRepository,
) -> None:
    document, build = _stored_build(repository, text="One.")
    module = make_module(document.document_id, module_id=build.model_id)
    composition = make_composition(module)

    stored = repository.save_policy_build_composition(
        build_id=build.build_id,
        composition=composition,
        status=BuildStatus.COMPOSED,
        actor="reviewer",
    )
    assert stored.status == BuildStatus.COMPOSED
    assert stored.composition == composition

    with pytest.raises(StorageNotFoundError):
        repository.save_policy_build_composition(
            build_id="missing",
            composition=composition,
            status=BuildStatus.COMPOSED,
            actor="reviewer",
        )


def test_verification_round_trip_and_missing_record(repository: SQLiteRepository) -> None:
    module = make_module(make_document().document_id)
    claim = make_claim()
    result = make_verification_result(module, claim)

    stored = repository.record_verification(
        module=module,
        claim=claim,
        result=result,
        actor="verifier",
    )
    assert repository.get_verification(stored.verification_id) == stored

    with pytest.raises(StorageNotFoundError):
        repository.get_verification("ver_missing")


@pytest.mark.parametrize(
    ("result_update", "message"),
    [
        ({"policy_model_id": "other"}, "policy model"),
        ({"claim_id": "other"}, "claim"),
        ({"policy_semantic_hash": "f" * 64}, "policy hash"),
    ],
)
def test_verification_record_rejects_mismatched_result(
    repository: SQLiteRepository,
    result_update: dict[str, object],
    message: str,
) -> None:
    module = make_module(make_document().document_id)
    claim = make_claim()
    result = make_verification_result(module, claim).model_copy(update=result_update)

    with pytest.raises(StorageConflictError, match=message):
        repository.record_verification(
            module=module,
            claim=claim,
            result=result,
            actor="verifier",
        )


def test_verification_bundle_is_idempotent_and_immutable(
    repository: SQLiteRepository,
) -> None:
    module = make_module(make_document().document_id)
    claim = make_claim()
    result = make_verification_result(module, claim)
    verification = repository.record_verification(
        module=module,
        claim=claim,
        result=result,
        actor="verifier",
    )
    bundle = make_bundle(
        verification_id=verification.verification_id,
        module=module,
        claim=claim,
        result=result,
    )

    assert repository.save_verification_bundle(bundle, actor="verifier") == bundle
    assert repository.save_verification_bundle(bundle, actor="verifier") == bundle
    assert repository.get_verification_bundle(verification.verification_id) == bundle
    bundle_events = [
        event
        for event in repository.list_audit_events(aggregate_id=verification.verification_id)
        if event["event_type"] == "VERIFICATION_BUNDLE_CREATED"
    ]
    assert len(bundle_events) == 1

    changed = make_bundle(
        verification_id=verification.verification_id,
        module=module,
        claim=claim,
        result=result,
        query_text="(set-logic ALL)\n(check-sat)",
    )
    with pytest.raises(StorageConflictError, match="different immutable bundle"):
        repository.save_verification_bundle(changed, actor="verifier")


def test_verification_bundle_must_match_stored_verification(
    repository: SQLiteRepository,
) -> None:
    module = make_module(make_document().document_id)
    claim = make_claim()
    result = make_verification_result(module, claim)
    verification = repository.record_verification(
        module=module,
        claim=claim,
        result=result,
        actor="verifier",
    )
    other_claim = make_claim(claim_id="other_claim")
    other_result = make_verification_result(module, other_claim)
    bundle = make_bundle(
        verification_id=verification.verification_id,
        module=module,
        claim=other_claim,
        result=other_result,
    )

    with pytest.raises(StorageConflictError, match="claim"):
        repository.save_verification_bundle(bundle, actor="verifier")

    with pytest.raises(StorageNotFoundError):
        repository.get_verification_bundle("ver_missing")


def test_refinement_round_trip_and_binding_validation(repository: SQLiteRepository) -> None:
    module = make_module(make_document().document_id)
    result = make_refinement_result(module)

    stored = repository.record_refinement(
        module=module,
        question=result.question,
        initial_answer=result.original_answer,
        result=result,
        actor="reviewer",
    )
    assert stored.result.refinement_id == stored.refinement_id
    assert repository.get_refinement(stored.refinement_id) == stored

    with pytest.raises(StorageNotFoundError):
        repository.get_refinement("ref_missing")

    with pytest.raises(StorageConflictError, match="policy model"):
        repository.record_refinement(
            module=module,
            question=result.question,
            initial_answer=result.original_answer,
            result=result.model_copy(update={"policy_model_id": "other"}),
            actor="reviewer",
        )
    with pytest.raises(StorageConflictError, match="question"):
        repository.record_refinement(
            module=module,
            question="Different question",
            initial_answer=result.original_answer,
            result=result,
            actor="reviewer",
        )
    with pytest.raises(StorageConflictError, match="initial answer"):
        repository.record_refinement(
            module=module,
            question=result.question,
            initial_answer="Different answer",
            result=result,
            actor="reviewer",
        )


def test_translation_run_persists_canonical_payloads_and_audit(
    repository: SQLiteRepository,
) -> None:
    run_id = repository.record_translation_run(
        model_id="model-a",
        policy_semantic_hash="a" * 64,
        provider="fixture",
        model_name="fixture-model",
        prompt_version="prompt-v1",
        request_payload={"z": 2, "a": 1},
        response_payload={"result": [2, 1]},
        status="SUCCEEDED",
        actor="translator",
    )

    with repository._lock:
        row = repository._connection.execute(
            "SELECT * FROM translation_runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
    assert row is not None
    assert row["request_json"] == '{"a":1,"z":2}'
    assert row["response_json"] == '{"result":[2,1]}'
    assert row["status"] == "SUCCEEDED"
    assert any(
        event["event_type"] == "TRANSLATION_RUN_RECORDED"
        for event in repository.list_audit_events(aggregate_id=run_id)
    )


def test_symbol_embeddings_upsert_and_filter(repository: SQLiteRepository) -> None:
    first = SymbolEmbeddingRecord(
        symbol_id="eligible",
        text="eligible applicant",
        embedding_model="fixture-v1",
        vector=(0.0, 1.0),
    )
    replacement = first.model_copy(update={"text": "eligible person", "vector": (1.0, 0.0)})
    other = SymbolEmbeddingRecord(
        symbol_id="approved",
        text="approved request",
        embedding_model="fixture-v1",
        vector=(0.5, 0.5),
    )

    assert (
        repository.save_symbol_embeddings(
            model_id="model-a",
            policy_semantic_hash="a" * 64,
            records=(first, other),
        )
        == 2
    )
    assert (
        repository.save_symbol_embeddings(
            model_id="model-a",
            policy_semantic_hash="a" * 64,
            records=(replacement,),
        )
        == 1
    )

    loaded = repository.load_symbol_embeddings(
        model_id="model-a",
        policy_semantic_hash="a" * 64,
        embedding_model="fixture-v1",
    )
    assert loaded == (
        {
            "symbol_id": "approved",
            "embedding_model": "fixture-v1",
            "vector": (0.5, 0.5),
        },
        {
            "symbol_id": "eligible",
            "embedding_model": "fixture-v1",
            "vector": (1.0, 0.0),
        },
    )
    assert (
        repository.load_symbol_embeddings(
            model_id="model-a",
            policy_semantic_hash="b" * 64,
            embedding_model="fixture-v1",
        )
        == ()
    )


def test_audit_chain_head_tracks_latest_event(repository: SQLiteRepository) -> None:
    assert repository.audit_chain_head() is None
    document = make_document()
    repository.save_document(document)
    first_head = repository.audit_chain_head()
    assert first_head is not None

    repository.record_translation_run(
        model_id="model",
        policy_semantic_hash="a" * 64,
        provider="fixture",
        model_name="fixture",
        prompt_version="v1",
        request_payload={},
        response_payload=None,
        status="FAILED",
    )
    assert repository.audit_chain_head() != first_head
    assert repository.verify_audit_chain(force=True)
