from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from app.evaluation.annotation_ops import (
    AnnotationAssignmentStatus,
    AnnotationProjectStatus,
)
from app.evaluation.governance import (
    AnnotationConfidence,
    AnnotationDisposition,
    CaseAnnotation,
)
from app.policy_builder.builds import SpanJobStatus
from app.storage.sqlite import (
    SQLiteRepository,
    StorageConflictError,
    StorageNotFoundError,
)
from app.storage.tenant import TenantScopedRepository
from app.verifier.alignment import AlignmentStatus
from app.verifier.models import Finding
from phase2_storage_support import (
    make_annotation_project,
    make_benchmark_cases,
    make_document,
    make_module,
)


@pytest.fixture
def repository() -> Iterator[SQLiteRepository]:
    value = SQLiteRepository(":memory:")
    value.create_tenant("tenant-a", name="Tenant A", actor="bootstrap")
    value.create_tenant("tenant-b", name="Tenant B", actor="bootstrap")
    try:
        yield value
    finally:
        value.close()


def _scoped(repository: SQLiteRepository, tenant_id: str) -> TenantScopedRepository:
    return TenantScopedRepository(repository, tenant_id)


def _active_project(repository: SQLiteRepository, *, project_id: str = "project-a"):
    project = make_annotation_project(project_id=project_id)
    cases = make_benchmark_cases(project.case_count)
    repository.create_annotation_project(project, cases, actor="admin")
    active = repository.set_annotation_project_status(
        project.project_id,
        AnnotationProjectStatus.ACTIVE,
        actor="admin",
    )
    return active, cases


def _annotation(
    assignment,
    *,
    annotation_id: str = "annotation-1",
    case_id: str | None = None,
    annotator_id: str | None = None,
    fixture: bool = False,
) -> CaseAnnotation:
    return CaseAnnotation(
        annotation_id=annotation_id,
        case_id=case_id or assignment.case_id,
        annotator_id=annotator_id or assignment.annotator_id,
        disposition=AnnotationDisposition.ACCEPT,
        expected_alignment_status=AlignmentStatus.ALIGNED,
        expected_findings=(Finding.VALID,),
        confidence=AnnotationConfidence.HIGH,
        rationale="Reviewed independently against the supplied policy evidence.",
        created_at="2026-07-22T00:00:00+00:00",
        fixture_annotation=fixture,
    )


def test_tenant_scoped_repository_requires_tenant_id(repository: SQLiteRepository) -> None:
    with pytest.raises(ValueError, match="tenant_id"):
        TenantScopedRepository(repository, "   ")


@pytest.mark.parametrize(
    ("tenant_id", "name"),
    [("", "Name"), ("tenant", ""), ("   ", "Name"), ("tenant", "   ")],
)
def test_create_tenant_requires_non_blank_values(
    repository: SQLiteRepository,
    tenant_id: str,
    name: str,
) -> None:
    with pytest.raises(ValueError, match="required"):
        repository.create_tenant(tenant_id, name=name)


def test_create_tenant_is_idempotent_but_name_is_immutable(
    repository: SQLiteRepository,
) -> None:
    first = repository.create_tenant("tenant-a", name="Tenant A")
    second = repository.create_tenant("tenant-a", name="Tenant A")
    assert second == first
    with pytest.raises(StorageConflictError, match="different name"):
        repository.create_tenant("tenant-a", name="Renamed")


def test_user_upsert_preserves_created_at_and_updates_fields(
    repository: SQLiteRepository,
) -> None:
    first = repository.upsert_user(
        "alice",
        email="old@example.com",
        display_name="Old",
        actor="admin",
    )
    second = repository.upsert_user(
        "alice",
        email="new@example.com",
        display_name="New",
        disabled=True,
        actor="admin",
    )
    assert second["created_at"] == first["created_at"]
    assert second["email"] == "new@example.com"
    assert second["display_name"] == "New"
    assert second["disabled"] is True


@pytest.mark.parametrize("user_id", ["", "   "])
def test_user_upsert_requires_user_id(repository: SQLiteRepository, user_id: str) -> None:
    with pytest.raises(ValueError, match="user_id"):
        repository.upsert_user(user_id)


def test_membership_normalizes_roles_and_preserves_created_at(
    repository: SQLiteRepository,
) -> None:
    repository.upsert_user("alice")
    first = repository.set_tenant_membership(
        tenant_id="tenant-a",
        user_id="alice",
        roles=("viewer", "ADMIN", "viewer"),
        actor="admin",
    )
    second = repository.set_tenant_membership(
        tenant_id="tenant-a",
        user_id="alice",
        roles=("reviewer",),
        actor="admin",
    )
    assert first["roles"] == ("ADMIN", "VIEWER")
    assert second["roles"] == ("REVIEWER",)
    assert second["created_at"] == first["created_at"]
    assert repository.get_tenant_membership(tenant_id="tenant-a", user_id="alice") is not None


@pytest.mark.parametrize("roles", [(), ("",), ("   ",), ("", "   ")])
def test_membership_requires_non_blank_role(
    repository: SQLiteRepository,
    roles: tuple[str, ...],
) -> None:
    repository.upsert_user("alice")
    with pytest.raises(ValueError, match="role"):
        repository.set_tenant_membership(
            tenant_id="tenant-a",
            user_id="alice",
            roles=roles,
            actor="admin",
        )


def test_membership_requires_existing_tenant_and_user(repository: SQLiteRepository) -> None:
    repository.upsert_user("alice")
    with pytest.raises(StorageNotFoundError, match="tenant"):
        repository.set_tenant_membership(
            tenant_id="missing",
            user_id="alice",
            roles=("VIEWER",),
            actor="admin",
        )
    with pytest.raises(StorageNotFoundError, match="user"):
        repository.set_tenant_membership(
            tenant_id="tenant-a",
            user_id="missing",
            roles=("VIEWER",),
            actor="admin",
        )
    assert repository.get_tenant_membership(tenant_id="tenant-a", user_id="missing") is None


@pytest.mark.parametrize(
    ("resource_type", "resource_id", "tenant_id"),
    [("", "id", "tenant-a"), ("DOCUMENT", "", "tenant-a"), ("DOCUMENT", "id", "")],
)
def test_resource_binding_requires_complete_identifiers(
    repository: SQLiteRepository,
    resource_type: str,
    resource_id: str,
    tenant_id: str,
) -> None:
    with pytest.raises(ValueError, match="required"):
        repository.bind_resource_tenant(
            resource_type=resource_type,
            resource_id=resource_id,
            tenant_id=tenant_id,
        )


def test_resource_binding_is_normalized_idempotent_and_immutable(
    repository: SQLiteRepository,
) -> None:
    repository.bind_resource_tenant(
        resource_type="document",
        resource_id="doc-1",
        tenant_id="tenant-a",
    )
    repository.bind_resource_tenant(
        resource_type="DOCUMENT",
        resource_id="doc-1",
        tenant_id="tenant-a",
    )
    assert repository.resource_tenant(resource_type="Document", resource_id="doc-1") == "tenant-a"
    assert repository.list_tenant_resource_ids(
        tenant_id="tenant-a",
        resource_type="document",
    ) == ("doc-1",)
    with pytest.raises(StorageConflictError, match="another tenant"):
        repository.bind_resource_tenant(
            resource_type="DOCUMENT",
            resource_id="doc-1",
            tenant_id="tenant-b",
        )
    with pytest.raises(StorageNotFoundError):
        repository.assert_resource_tenant(
            resource_type="DOCUMENT",
            resource_id="doc-1",
            tenant_id="tenant-b",
        )


def test_resource_binding_requires_existing_tenant(repository: SQLiteRepository) -> None:
    with pytest.raises(StorageNotFoundError, match="tenant"):
        repository.bind_resource_tenant(
            resource_type="DOCUMENT",
            resource_id="doc-1",
            tenant_id="missing",
        )


def test_scoped_document_listing_and_reads_are_isolated(repository: SQLiteRepository) -> None:
    tenant_a = _scoped(repository, "tenant-a")
    tenant_b = _scoped(repository, "tenant-b")
    documents_a = [
        make_document(f"A rule {index}.", source_name=f"a-{index}.txt") for index in range(2)
    ]
    document_b = make_document("B rule.", source_name="b.txt")
    for document in documents_a:
        tenant_a.save_document(document, actor="alice")
    tenant_b.save_document(document_b, actor="bob")

    assert {item["document_id"] for item in tenant_a.list_documents()} == {
        item.document_id for item in documents_a
    }
    assert [item["document_id"] for item in tenant_a.list_documents(limit=1)] in (
        [documents_a[0].document_id],
        [documents_a[1].document_id],
    )
    assert tenant_b.get_document(document_b.document_id) == document_b
    with pytest.raises(StorageNotFoundError):
        tenant_b.get_document(documents_a[0].document_id)


@pytest.mark.parametrize("limit", [0, -1, 10_001])
def test_scoped_document_listing_rejects_invalid_limit(
    repository: SQLiteRepository,
    limit: int,
) -> None:
    with pytest.raises(ValueError, match="between 1 and 10000"):
        _scoped(repository, "tenant-a").list_documents(limit=limit)


def test_scoped_policy_models_are_immutable_between_tenants(
    repository: SQLiteRepository,
) -> None:
    tenant_a = _scoped(repository, "tenant-a")
    tenant_b = _scoped(repository, "tenant-b")
    document_a = make_document("Eligible applicants are approved.", source_name="a.txt")
    document_b = make_document("Eligible applicants receive approval.", source_name="b.txt")
    tenant_a.save_document(document_a)
    tenant_b.save_document(document_b)
    first = tenant_a.create_policy_version(
        make_module(document_a.document_id, module_id="shared-model"),
        actor="alice",
    )
    assert tenant_a.get_policy_version(first.version_id) == first

    with pytest.raises(StorageNotFoundError, match="policy model"):
        tenant_b.create_policy_version(
            make_module(document_b.document_id, module_id="shared-model"),
            actor="bob",
        )
    with pytest.raises(StorageNotFoundError):
        tenant_b.get_policy_version(first.version_id)


def test_scoped_version_requires_owned_source_document(repository: SQLiteRepository) -> None:
    tenant_a = _scoped(repository, "tenant-a")
    tenant_b = _scoped(repository, "tenant-b")
    document = make_document()
    tenant_a.save_document(document)
    with pytest.raises(StorageNotFoundError):
        tenant_b.create_policy_version(make_module(document.document_id), actor="bob")


def test_unfiltered_scoped_lease_only_claims_owned_build(repository: SQLiteRepository) -> None:
    tenant_a = _scoped(repository, "tenant-a")
    tenant_b = _scoped(repository, "tenant-b")
    document_a = make_document("A build.", source_name="a.txt")
    document_b = make_document("B build.", source_name="b.txt")
    tenant_a.save_document(document_a)
    tenant_b.save_document(document_b)
    build_a = tenant_a.create_policy_build(
        model_id="model-a",
        document_id=document_a.document_id,
        actor="alice",
    )
    build_b = tenant_b.create_policy_build(
        model_id="model-b",
        document_id=document_b.document_id,
        actor="bob",
    )

    leased = tenant_a.lease_next_span_job(worker_id="worker-a")
    assert leased is not None
    assert leased.build_id == build_a.build_id
    assert leased.status == SpanJobStatus.LEASED
    assert repository.get_policy_build(build_b.build_id).jobs[0].status == SpanJobStatus.PENDING
    with pytest.raises(StorageNotFoundError):
        tenant_b.get_span_job(leased.job_id)


def test_scoped_token_revocation_requires_self_and_tracks_expiry(
    repository: SQLiteRepository,
) -> None:
    repository.upsert_user("alice")
    repository.set_tenant_membership(
        tenant_id="tenant-a",
        user_id="alice",
        roles=("VIEWER",),
        actor="admin",
    )
    scoped = _scoped(repository, "tenant-a")
    future = int(datetime.now(UTC).timestamp()) + 3600
    with pytest.raises(ValueError, match="own token"):
        scoped.revoke_token(
            token_id="token-1",
            user_id="alice",
            expires_at=future,
            actor="admin",
        )

    scoped.revoke_token(
        token_id="token-1",
        user_id="alice",
        expires_at=future,
        actor="alice",
    )
    assert repository.is_token_revoked("token-1", now=future - 1)
    assert not repository.is_token_revoked("token-1", now=future + 1)
    with pytest.raises(ValueError, match="token_id"):
        repository.revoke_token(
            token_id=" ",
            tenant_id="tenant-a",
            user_id="alice",
            expires_at=future,
            actor="alice",
        )


def test_tenant_audit_includes_tenant_and_owned_resource_events(
    repository: SQLiteRepository,
) -> None:
    scoped = _scoped(repository, "tenant-a")
    document = make_document("Tenant audit document.")
    scoped.save_document(document, actor="alice")

    events = scoped.list_audit_events(limit=50)
    event_types = {event["event_type"] for event in events}
    assert "TENANT_CREATED" in event_types
    assert "DOCUMENT_INGESTED" in event_types
    assert all(event["aggregate_id"] in {"tenant-a", document.document_id} for event in events)
    assert repository.tenant_owns_any_resource_id(
        tenant_id="tenant-a",
        resource_id=document.document_id,
    )
    assert not repository.tenant_owns_any_resource_id(
        tenant_id="tenant-b",
        resource_id=document.document_id,
    )


def test_scoped_audit_aggregate_lookup_hides_other_tenant(repository: SQLiteRepository) -> None:
    tenant_a = _scoped(repository, "tenant-a")
    tenant_b = _scoped(repository, "tenant-b")
    document = make_document()
    tenant_a.save_document(document)
    assert tenant_a.list_audit_events(aggregate_id=document.document_id)
    with pytest.raises(StorageNotFoundError):
        tenant_b.list_audit_events(aggregate_id=document.document_id)


def test_tenant_audit_joins_resource_type_and_id(repository: SQLiteRepository) -> None:
    repository.bind_resource_tenant(
        resource_type="DOCUMENT",
        resource_id="shared-id",
        tenant_id="tenant-a",
    )
    repository.bind_resource_tenant(
        resource_type="POLICY_MODEL",
        resource_id="shared-id",
        tenant_id="tenant-b",
    )
    with repository._lock, repository._connection:
        repository._append_audit_unlocked(
            event_type="A_DOCUMENT_EVENT",
            actor="a",
            aggregate_type="DOCUMENT",
            aggregate_id="shared-id",
            payload={},
        )
        repository._append_audit_unlocked(
            event_type="B_MODEL_EVENT",
            actor="b",
            aggregate_type="POLICY_MODEL",
            aggregate_id="shared-id",
            payload={},
        )

    tenant_a_events = _scoped(repository, "tenant-a").list_audit_events(aggregate_id="shared-id")
    assert [event["event_type"] for event in tenant_a_events] == ["A_DOCUMENT_EVENT"]
    assert "B_MODEL_EVENT" not in {
        event["event_type"] for event in _scoped(repository, "tenant-a").list_audit_events(limit=50)
    }


def test_tenant_audit_can_filter_tenant_lifecycle_events(
    repository: SQLiteRepository,
) -> None:
    events = _scoped(repository, "tenant-a").list_audit_events(aggregate_id="tenant-a")
    assert events
    assert all(event["aggregate_type"] == "TENANT" for event in events)
    assert all(event["aggregate_id"] == "tenant-a" for event in events)


def test_annotation_project_validates_case_count_and_duplicates(
    repository: SQLiteRepository,
) -> None:
    project = make_annotation_project(case_count=2)
    cases = make_benchmark_cases(2)
    with pytest.raises(ValueError, match="case count"):
        repository.create_annotation_project(project, cases[:1], actor="admin")
    with pytest.raises(ValueError, match="duplicate"):
        repository.create_annotation_project(project, (cases[0], cases[0]), actor="admin")


def test_annotation_project_round_trip_context_and_duplicate_rejection(
    repository: SQLiteRepository,
) -> None:
    project = make_annotation_project()
    cases = make_benchmark_cases(project.case_count)
    assert repository.create_annotation_project(project, cases, actor="admin") == project
    assert repository.get_annotation_project(project.project_id) == project
    assert repository.list_annotation_project_cases(project.project_id) == cases
    assert repository.get_annotation_project_case(project.project_id, cases[0].case_id) == cases[0]
    assert repository.get_annotation_case_context(project.project_id, cases[0].case_id) == (
        project,
        cases[0],
    )
    with pytest.raises(StorageConflictError, match="already exists"):
        repository.create_annotation_project(project, cases, actor="admin")
    with pytest.raises(StorageNotFoundError):
        repository.get_annotation_project_case(project.project_id, "missing")


@pytest.mark.parametrize("limit", [0, -1, 10_001])
def test_annotation_project_lists_reject_invalid_limits(
    repository: SQLiteRepository,
    limit: int,
) -> None:
    with pytest.raises(ValueError, match="between 1 and 10000"):
        repository.list_annotation_projects(limit=limit)
    with pytest.raises(ValueError, match="between 1 and 10000"):
        repository.list_annotation_projects_for_ids(("project",), limit=limit)


def test_annotation_status_transition_matrix_and_seal_gate(
    repository: SQLiteRepository,
) -> None:
    project = make_annotation_project()
    repository.create_annotation_project(project, make_benchmark_cases(2), actor="admin")
    with pytest.raises(StorageConflictError, match="DRAFT -> FROZEN"):
        repository.set_annotation_project_status(
            project.project_id,
            AnnotationProjectStatus.FROZEN,
            actor="admin",
        )
    active = repository.set_annotation_project_status(
        project.project_id,
        AnnotationProjectStatus.ACTIVE,
        actor="admin",
    )
    assert (
        repository.set_annotation_project_status(
            project.project_id,
            AnnotationProjectStatus.ACTIVE,
            actor="admin",
        )
        == active
    )
    frozen = repository.set_annotation_project_status(
        project.project_id,
        AnnotationProjectStatus.FROZEN,
        actor="admin",
    )
    with pytest.raises(StorageConflictError, match="unresolved"):
        repository.set_annotation_project_status(
            project.project_id,
            AnnotationProjectStatus.SEALED,
            actor="admin",
        )
    assert (
        repository.set_annotation_project_status(
            project.project_id,
            AnnotationProjectStatus.ACTIVE,
            actor="admin",
        ).status
        == AnnotationProjectStatus.ACTIVE
    )
    assert frozen.status == AnnotationProjectStatus.FROZEN


def test_assignment_requires_active_project_and_annotator(repository: SQLiteRepository) -> None:
    project = make_annotation_project()
    repository.create_annotation_project(project, make_benchmark_cases(2), actor="admin")
    with pytest.raises(ValueError, match="annotator_id"):
        repository.claim_annotation_assignment(
            project_id=project.project_id,
            annotator_id=" ",
            actor="reviewer",
        )
    with pytest.raises(StorageConflictError, match="not active"):
        repository.claim_annotation_assignment(
            project_id=project.project_id,
            annotator_id="reviewer",
            actor="reviewer",
        )


def test_assignment_is_idempotent_and_split_filter_can_exhaust(
    repository: SQLiteRepository,
) -> None:
    project, _ = _active_project(repository)
    first = repository.claim_annotation_assignment(
        project_id=project.project_id,
        annotator_id="reviewer",
        actor="reviewer",
    )
    assert first is not None
    assert (
        repository.claim_annotation_assignment(
            project_id=project.project_id,
            annotator_id="reviewer",
            actor="reviewer",
        )
        == first
    )
    assert (
        repository.claim_annotation_assignment(
            project_id=project.project_id,
            annotator_id="other",
            split="DEVELOPMENT",
            actor="other",
        )
        is None
    )


def test_annotation_submission_binding_and_fixture_guards(repository: SQLiteRepository) -> None:
    project, _ = _active_project(repository)
    assignment = repository.claim_annotation_assignment(
        project_id=project.project_id,
        annotator_id="reviewer",
        actor="reviewer",
    )
    assert assignment is not None

    with pytest.raises(ValueError, match="case_id"):
        repository.submit_case_annotation(
            assignment_id=assignment.assignment_id,
            annotation=_annotation(assignment, case_id="other-case"),
            actor="reviewer",
        )
    with pytest.raises(ValueError, match="annotator_id"):
        repository.submit_case_annotation(
            assignment_id=assignment.assignment_id,
            annotation=_annotation(assignment, annotator_id="other-reviewer"),
            actor="reviewer",
        )
    with pytest.raises(ValueError, match="fixture"):
        repository.submit_case_annotation(
            assignment_id=assignment.assignment_id,
            annotation=_annotation(assignment, fixture=True),
            actor="reviewer",
        )

    accepted = _annotation(assignment)
    assert (
        repository.submit_case_annotation(
            assignment_id=assignment.assignment_id,
            annotation=accepted,
            actor="reviewer",
        )
        == accepted
    )
    assert repository.get_annotation_assignment(assignment.assignment_id).status == (
        AnnotationAssignmentStatus.COMPLETED
    )
    with pytest.raises(StorageConflictError, match="not open"):
        repository.submit_case_annotation(
            assignment_id=assignment.assignment_id,
            annotation=accepted.model_copy(update={"annotation_id": "annotation-2"}),
            actor="reviewer",
        )
