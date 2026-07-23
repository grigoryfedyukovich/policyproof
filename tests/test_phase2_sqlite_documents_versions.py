from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from app.policy_builder.review import ReviewDecisionKind, ReviewTargetKind
from app.policy_builder.testing import PolicyTestSuiteStatus
from app.storage import sqlite as sqlite_module
from app.storage.sqlite import (
    SQLiteRepository,
    StorageConflictError,
    StorageNotFoundError,
)
from pydantic import ValidationError

from phase2_storage_support import (
    make_document,
    make_module,
    make_policy_test_case,
    make_policy_test_result,
)


@pytest.fixture
def repository() -> Iterator[SQLiteRepository]:
    value = SQLiteRepository(":memory:")
    try:
        yield value
    finally:
        value.close()


def test_document_round_trip_preserves_metadata_and_spans(repository: SQLiteRepository) -> None:
    document = make_document("First rule.\n\nSecond rule.", source_name="rules.txt")
    document = document.model_copy(update={"metadata": {"owner": "legal", "revision": 2}})

    repository.save_document(document, actor="alice")

    assert repository.get_document(document.document_id) == document
    listed = repository.list_documents()
    assert listed == [
        {
            "document_id": document.document_id,
            "source_name": "rules.txt",
            "media_type": "text/plain",
            "normalized_sha256": document.normalized_sha256,
            "created_at": listed[0]["created_at"],
            "span_count": 2,
            "parser_version": None,
        }
    ]


def test_document_save_is_idempotent_without_duplicate_audit_event(
    repository: SQLiteRepository,
) -> None:
    document = make_document()

    repository.save_document(document, actor="alice")
    repository.save_document(document, actor="bob")

    events = [
        event
        for event in repository.list_audit_events(aggregate_id=document.document_id)
        if event["event_type"] == "DOCUMENT_INGESTED"
    ]
    assert len(events) == 1
    assert events[0]["actor"] == "alice"


def test_document_id_collision_with_different_content_rolls_back(
    repository: SQLiteRepository,
) -> None:
    document = make_document()
    repository.save_document(document)
    conflicting = document.model_copy(update={"normalized_sha256": "f" * 64})

    with pytest.raises(StorageConflictError, match="different content"):
        repository.save_document(conflicting)

    assert repository.get_document(document.document_id) == document
    assert repository.verify_audit_chain(full=True)


def test_document_insert_rolls_back_when_audit_append_fails(
    repository: SQLiteRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = make_document("Rollback this document.")

    def fail_audit(**_: object) -> dict[str, object]:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(repository, "_append_audit_unlocked", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        repository.save_document(document)

    with pytest.raises(StorageNotFoundError):
        repository.get_document(document.document_id)


def test_missing_document_and_structure_raise_not_found(repository: SQLiteRepository) -> None:
    with pytest.raises(StorageNotFoundError):
        repository.get_document("missing")
    with pytest.raises(StorageNotFoundError):
        repository.get_structured_document("missing")


def test_list_documents_honors_order_and_limit(
    repository: SQLiteRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    counter = iter(range(100))

    def deterministic_now() -> str:
        return f"2026-07-22T00:00:{next(counter):02d}+00:00"

    monkeypatch.setattr(sqlite_module, "_utcnow", deterministic_now)
    documents = [
        make_document(f"Rule {index}.", source_name=f"policy-{index}.txt")
        for index in range(3)
    ]
    for document in documents:
        repository.save_document(document)

    assert [item["document_id"] for item in repository.list_documents(limit=2)] == [
        documents[2].document_id,
        documents[1].document_id,
    ]


@pytest.mark.parametrize("limit", [0, -1, 10_001])
def test_list_documents_rejects_invalid_limits(
    repository: SQLiteRepository,
    limit: int,
) -> None:
    with pytest.raises(ValueError, match="between 1 and 10000"):
        repository.list_documents(limit=limit)


def test_policy_versions_are_monotonic_and_listed_newest_first(
    repository: SQLiteRepository,
) -> None:
    document = make_document()
    module = make_module(document.document_id)

    first = repository.create_policy_version(module, actor="alice", note="first")
    second = repository.create_policy_version(
        module,
        actor="bob",
        note="second",
        parent_version_id=first.version_id,
    )

    assert first.version_number == 1
    assert second.version_number == 2
    assert second.parent_version_id == first.version_id
    assert [item.version_id for item in repository.list_policy_versions(module.module_id)] == [
        second.version_id,
        first.version_id,
    ]


def test_policy_version_rejects_missing_parent(repository: SQLiteRepository) -> None:
    module = make_module(make_document().document_id)
    with pytest.raises(StorageNotFoundError):
        repository.create_policy_version(
            module,
            actor="alice",
            parent_version_id="pv_missing",
        )


def test_policy_version_rejects_parent_from_different_model(
    repository: SQLiteRepository,
) -> None:
    document = make_document()
    first = repository.create_policy_version(
        make_module(document.document_id, module_id="model-a"),
        actor="alice",
    )
    with pytest.raises(StorageConflictError, match="different policy model"):
        repository.create_policy_version(
            make_module(document.document_id, module_id="model-b"),
            actor="alice",
            parent_version_id=first.version_id,
        )


def test_missing_policy_version_raises_not_found(repository: SQLiteRepository) -> None:
    with pytest.raises(StorageNotFoundError):
        repository.get_policy_version("pv_missing")
    assert repository.list_policy_versions("missing-model") == []


def test_corrupt_policy_version_payload_is_detected_on_read(
    repository: SQLiteRepository,
) -> None:
    module = make_module(make_document().document_id)
    version = repository.create_policy_version(module, actor="alice")
    with repository._lock, repository._connection:
        repository._connection.execute(
            "UPDATE policy_versions SET payload_json = ? WHERE version_id = ?",
            (json.dumps({"module_id": module.module_id, "unexpected": True}), version.version_id),
        )

    with pytest.raises(ValidationError):
        repository.get_policy_version(version.version_id)


def test_review_rejects_unknown_target(repository: SQLiteRepository) -> None:
    version = repository.create_policy_version(
        make_module(make_document().document_id),
        actor="alice",
    )
    with pytest.raises(StorageNotFoundError, match="review target"):
        repository.record_review_decision(
            version_id=version.version_id,
            target_kind=ReviewTargetKind.RULE,
            target_id="missing-rule",
            decision=ReviewDecisionKind.APPROVE,
            reviewer="reviewer@example.com",
            rationale="Checked the source.",
        )


def test_policy_version_review_target_must_match_version_id(
    repository: SQLiteRepository,
) -> None:
    version = repository.create_policy_version(
        make_module(make_document().document_id),
        actor="alice",
    )
    with pytest.raises(StorageConflictError, match="must equal version_id"):
        repository.record_review_decision(
            version_id=version.version_id,
            target_kind=ReviewTargetKind.POLICY_VERSION,
            target_id="different-version",
            decision=ReviewDecisionKind.APPROVE,
            reviewer="reviewer@example.com",
            rationale="Checked the complete version.",
        )


@pytest.mark.parametrize("reviewer", ["", "   ", "UNKNOWN", "system", " System "])
def test_review_requires_accountable_reviewer(
    repository: SQLiteRepository,
    reviewer: str,
) -> None:
    version = repository.create_policy_version(
        make_module(make_document().document_id),
        actor="alice",
    )
    with pytest.raises(ValueError, match="reviewer"):
        repository.record_review_decision(
            version_id=version.version_id,
            target_kind=ReviewTargetKind.RULE,
            target_id="eligible_implies_approved",
            decision=ReviewDecisionKind.APPROVE,
            reviewer=reviewer,
            rationale="Checked the source.",
        )


@pytest.mark.parametrize("rationale", ["", "   "])
def test_review_requires_rationale(
    repository: SQLiteRepository,
    rationale: str,
) -> None:
    version = repository.create_policy_version(
        make_module(make_document().document_id),
        actor="alice",
    )
    with pytest.raises(ValueError, match="rationale"):
        repository.record_review_decision(
            version_id=version.version_id,
            target_kind=ReviewTargetKind.RULE,
            target_id="eligible_implies_approved",
            decision=ReviewDecisionKind.APPROVE,
            reviewer="reviewer@example.com",
            rationale=rationale,
        )


def test_latest_review_decisions_drive_summary(repository: SQLiteRepository) -> None:
    version = repository.create_policy_version(
        make_module(make_document().document_id),
        actor="alice",
    )
    targets = (
        (ReviewTargetKind.SYMBOL, "eligible"),
        (ReviewTargetKind.SYMBOL, "approved"),
        (ReviewTargetKind.RULE, "eligible_implies_approved"),
    )
    for kind, target_id in targets:
        repository.record_review_decision(
            version_id=version.version_id,
            target_kind=kind,
            target_id=target_id,
            decision=ReviewDecisionKind.APPROVE,
            reviewer="reviewer@example.com",
            rationale="Matches the source.",
        )
    repository.record_review_decision(
        version_id=version.version_id,
        target_kind=ReviewTargetKind.RULE,
        target_id="eligible_implies_approved",
        decision=ReviewDecisionKind.REQUEST_CHANGES,
        reviewer="senior@example.com",
        rationale="Clarify the approval condition.",
    )

    summary = repository.get_review_summary(version.version_id)
    assert summary.approved_count == 2
    assert summary.changes_requested_count == 1
    assert summary.pending_count == 0
    assert not summary.publishable
    assert len(repository.list_review_decisions(version.version_id)) == 4


@pytest.mark.parametrize(
    ("name", "cases", "message"),
    [
        ("", (make_policy_test_case(),), "name"),
        ("   ", (make_policy_test_case(),), "name"),
        ("Suite", (), "at least one"),
        (
            "Suite",
            (make_policy_test_case(test_id="same"), make_policy_test_case(test_id="same")),
            "unique",
        ),
    ],
)
def test_policy_test_suite_validates_input(
    repository: SQLiteRepository,
    name: str,
    cases: tuple[object, ...],
    message: str,
) -> None:
    version = repository.create_policy_version(
        make_module(make_document().document_id),
        actor="alice",
    )
    with pytest.raises(ValueError, match=message):
        repository.create_policy_test_suite(
            version_id=version.version_id,
            name=name,
            cases=cases,  # type: ignore[arg-type]
            created_by="reviewer@example.com",
        )


def test_policy_test_suite_lifecycle_and_missing_suite(repository: SQLiteRepository) -> None:
    version = repository.create_policy_version(
        make_module(make_document().document_id),
        actor="alice",
    )
    suite = repository.create_policy_test_suite(
        version_id=version.version_id,
        name="Eligibility",
        cases=(make_policy_test_case(),),
        created_by="reviewer@example.com",
    )
    assert suite.status == PolicyTestSuiteStatus.DRAFT
    active = repository.set_policy_test_suite_status(
        suite_id=suite.suite_id,
        status=PolicyTestSuiteStatus.ACTIVE,
        actor="reviewer@example.com",
    )
    assert active.status == PolicyTestSuiteStatus.ACTIVE
    assert repository.list_policy_test_suites(version.version_id) == [active]
    with pytest.raises(StorageNotFoundError):
        repository.set_policy_test_suite_status(
            suite_id="missing",
            status=PolicyTestSuiteStatus.ARCHIVED,
            actor="reviewer@example.com",
        )


def test_latest_test_run_selection_is_deterministic(repository: SQLiteRepository) -> None:
    module = make_module(make_document().document_id)
    version = repository.create_policy_version(module, actor="alice")
    case = make_policy_test_case()
    suite = repository.create_policy_test_suite(
        version_id=version.version_id,
        name="Eligibility",
        cases=(case,),
        created_by="reviewer@example.com",
    )
    assert repository.get_latest_policy_test_run(suite.suite_id) is None
    assert repository.get_latest_policy_test_runs(()) == {}

    older = make_policy_test_result(module, case, passed=True)
    newer = make_policy_test_result(module, case, passed=False)
    with repository._lock, repository._connection:
        for run_id, result, passed in (
            ("testrun_a", older, True),
            ("testrun_b", newer, False),
        ):
            repository._connection.execute(
                """INSERT INTO policy_test_suite_runs
                   (run_id, suite_id, version_id, results_json, passed, runner, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    suite.suite_id,
                    version.version_id,
                    json.dumps([result.model_dump(mode="json")]),
                    int(passed),
                    "runner",
                    "2026-07-22T00:00:00+00:00",
                ),
            )

    latest = repository.get_latest_policy_test_run(suite.suite_id)
    assert latest is not None
    assert latest.run_id == "testrun_b"
    assert not latest.passed


@pytest.mark.parametrize("limit", [0, -1, 10_001])
def test_audit_listing_rejects_invalid_limits(
    repository: SQLiteRepository,
    limit: int,
) -> None:
    with pytest.raises(ValueError, match="between 1 and 10000"):
        repository.list_audit_events(limit=limit)
    with pytest.raises(ValueError, match="between 1 and 10000"):
        repository.list_audit_events_for_tenant(tenant_id="tenant", limit=limit)


def test_audit_chain_detects_payload_and_link_tampering(repository: SQLiteRepository) -> None:
    first = make_document("First.")
    second = make_document("Second.")
    repository.save_document(first)
    repository.save_document(second)
    assert repository.verify_audit_chain(full=True)

    with repository._lock, repository._connection:
        repository._connection.execute(
            "UPDATE audit_events SET payload_json = ? WHERE sequence = 1",
            ('{"tampered":true}',),
        )
    assert not repository.verify_audit_chain(force=True, full=True)
