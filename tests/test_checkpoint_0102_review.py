from __future__ import annotations

import base64
import inspect
import uuid
from io import BytesIO
from pathlib import Path
from typing import Any

import jwt
import pytest
from app.documents.structure import FixtureOCRProvider, OCRPageResult, parse_pdf_bytes
from app.evaluation import annotation_ops
from app.evaluation.annotation_ops import (
    AnnotationProject,
    AnnotationProjectStatus,
    build_blind_case_view,
    sha256_file,
    utcnow,
    verify_project_source_bindings,
)
from app.evaluation.corpus import CorpusStore
from app.evaluation.governance import (
    AnnotationConfidence,
    AnnotationDisposition,
    BenchmarkCaseRef,
    BenchmarkFile,
    CaseAdjudication,
    CaseAnnotation,
    _query_sha256,
    create_benchmark_manifest,
)
from app.evaluation.paths import EvaluationPathError, EvaluationPathSandbox
from app.main import create_app
from app.security.auth import AuthError
from app.security.oidc import OIDCSettings, OIDCTokenVerifier, StaticJWKSProvider
from app.storage.sqlite import SQLiteRepository, StorageConflictError
from app.verifier.alignment import AlignmentStatus
from app.verifier.models import Finding
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pypdf import PdfWriter

CORPUS_ROOT = Path("evals/corpus/v0.1").resolve()


def _rsa_material() -> tuple[Any, dict[str, Any]]:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = private.public_key().public_numbers()

    def encoded(value: int) -> str:
        raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    return private, {
        "kty": "RSA",
        "kid": "key-a",
        "use": "sig",
        "alg": "RS256",
        "n": encoded(numbers.n),
        "e": encoded(numbers.e),
    }


def _oidc_token(private: Any, *, issued_at: int, expires_at: int) -> str:
    return jwt.encode(
        {
            "iss": "https://issuer.example.test",
            "aud": "policyproof-api",
            "sub": "user-1",
            "tenant_id": "tenant-1",
            "roles": ["VIEWER"],
            "iat": issued_at,
            "exp": expires_at,
        },
        private,
        algorithm="RS256",
        headers={"kid": "key-a"},
    )


def _oidc_verifier() -> tuple[OIDCTokenVerifier, Any]:
    private, jwk = _rsa_material()
    settings = OIDCSettings(
        issuer="https://issuer.example.test",
        audience="policyproof-api",
    )
    return OIDCTokenVerifier(settings, StaticJWKSProvider({"keys": [jwk]})), private


def _blank_pdf(page_count: int = 2) -> bytes:
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=612, height=792)
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


def _project_case() -> tuple[AnnotationProject, BenchmarkCaseRef]:
    source = next(iter(CorpusStore(CORPUS_ROOT).iter_cases()))
    ref = BenchmarkCaseRef(
        case_id=f"bench_{source.case_id}",
        source_case_id=source.case_id,
        domain_id=source.domain_id,
        split="TEST",
        query_sha256=_query_sha256(source.query_text),
        policy_semantic_hash=source.policy_semantic_hash,
        expected_alignment_status=source.expected_alignment_status,
        gold_claim_count=len(source.gold_claims),
        tags=source.tags,
    )
    now = utcnow()
    return (
        AnnotationProject(
            project_id=f"aproject_{uuid.uuid4().hex}",
            name="Review remediation",
            benchmark_root="fixture://review",
            corpus_root=str(CORPUS_ROOT),
            benchmark_manifest_sha256="b" * 64,
            source_corpus_manifest_sha256=sha256_file(CORPUS_ROOT / "manifest.json"),
            required_annotations_per_case=2,
            case_count=1,
            created_by="admin",
            created_at=now,
            updated_at=now,
        ),
        ref,
    )


def _active_repository(
    tmp_path: Path,
) -> tuple[SQLiteRepository, AnnotationProject, BenchmarkCaseRef]:
    project, case = _project_case()
    repository = SQLiteRepository(tmp_path / f"{project.project_id}.db")
    repository.create_annotation_project(project, (case,), actor="admin")
    project = repository.set_annotation_project_status(
        project.project_id, AnnotationProjectStatus.ACTIVE, actor="admin"
    )
    return repository, project, case


def _annotation(assignment: Any, *, annotation_id: str) -> CaseAnnotation:
    return CaseAnnotation(
        annotation_id=annotation_id,
        case_id=assignment.case_id,
        annotator_id=assignment.annotator_id,
        disposition=AnnotationDisposition.ACCEPT,
        expected_alignment_status=AlignmentStatus.ALIGNED,
        expected_findings=(Finding.VALID,),
        confidence=AnnotationConfidence.HIGH,
        rationale="Independent review of the policy and claim.",
        created_at="2026-07-20T00:00:00Z",
    )


def test_evaluation_path_sandbox_rejects_traversal_and_root_deletion(tmp_path: Path) -> None:
    sandbox = EvaluationPathSandbox(tmp_path / "eval-root")
    with pytest.raises(EvaluationPathError, match="outside"):
        sandbox.input_directory("../outside")
    with pytest.raises(EvaluationPathError, match="root itself"):
        sandbox.output_directory(".")
    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(EvaluationPathError, match="outside"):
        sandbox.output_directory(outside)


def test_evaluation_api_sandboxes_and_sanitizes_paths(tmp_path: Path) -> None:
    app = create_app(
        db_path=str(tmp_path / "app.db"),
        auth_required=False,
        evaluation_root=tmp_path / "eval-root",
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/evaluations/pilot",
            json={"corpus_root": "../../etc", "manifest_path": "../../etc/passwd"},
        )
    assert response.status_code == 422
    assert response.json()["detail"] == "evaluation path is invalid or unavailable"
    assert "/etc" not in response.text


def test_oidc_explicit_clock_overrides_process_wall_clock() -> None:
    verifier, private = _oidc_verifier()
    # These timestamps are long expired under wall time but valid under the supplied clock.
    principal = verifier.verify(_oidc_token(private, issued_at=100, expires_at=1_000), now=500)
    assert principal.user_id == "user-1"
    with pytest.raises(AuthError, match="expired"):
        verifier.verify(_oidc_token(private, issued_at=100, expires_at=1_000), now=1_100)


def test_oidc_signing_keys_are_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier, private = _oidc_verifier()
    original = jwt.PyJWK.from_dict
    calls = 0

    def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(jwt.PyJWK, "from_dict", counted)
    token = _oidc_token(private, issued_at=100, expires_at=1_000)
    verifier.verify(token, now=500)
    verifier.verify(token, now=500)
    assert calls == 1


def test_oidc_rejects_non_signature_algorithms() -> None:
    with pytest.raises(ValueError, match="signature algorithms"):
        OIDCSettings(
            issuer="https://issuer.example.test",
            audience="policyproof-api",
            allowed_algorithms=("ECDH-ES",),
        )


def test_pdf_page_ranges_are_based_on_normalized_text() -> None:
    provider = FixtureOCRProvider(
        {
            1: OCRPageResult(page_number=1, text="A ﬁle", confidence=0.99, provider="fixture"),
            2: OCRPageResult(page_number=2, text="Ｂ", confidence=0.99, provider="fixture"),
        }
    )
    document = parse_pdf_bytes(_blank_pdf(), source_name="unicode.pdf", ocr_provider=provider)
    assert document.document.normalized_text == "A file\n\nB"
    assert tuple(
        document.document.normalized_text[start:end] for _, start, end in document.page_ranges
    ) == ("A file", "B")


def test_duplicate_annotation_is_reported_as_storage_conflict(tmp_path: Path) -> None:
    repository, project, _ = _active_repository(tmp_path)
    try:
        assignment = repository.claim_annotation_assignment(
            project_id=project.project_id, annotator_id="reviewer", actor="reviewer"
        )
        assert assignment is not None
        repository.submit_case_annotation(
            assignment_id=assignment.assignment_id,
            annotation=_annotation(assignment, annotation_id="ann-first"),
            actor="reviewer",
        )
        # Simulate a concurrent stale assignment view so the duplicate reaches the
        # database uniqueness constraint rather than the early status guard.
        with repository._lock, repository._connection:
            repository._connection.execute(
                "UPDATE annotation_assignments SET status = ? WHERE assignment_id = ?",
                ("ASSIGNED", assignment.assignment_id),
            )
        with pytest.raises(StorageConflictError, match="already submitted"):
            repository.submit_case_annotation(
                assignment_id=assignment.assignment_id,
                annotation=_annotation(assignment, annotation_id="ann-second"),
                actor="reviewer",
            )
    finally:
        repository.close()


def test_duplicate_adjudication_is_reported_as_storage_conflict(tmp_path: Path) -> None:
    repository, project, _ = _active_repository(tmp_path)
    try:
        assignments = []
        annotations = []
        for reviewer in ("left", "right"):
            assignment = repository.claim_annotation_assignment(
                project_id=project.project_id, annotator_id=reviewer, actor=reviewer
            )
            assert assignment is not None
            annotation = _annotation(assignment, annotation_id=f"ann-{reviewer}")
            repository.submit_case_annotation(
                assignment_id=assignment.assignment_id, annotation=annotation, actor=reviewer
            )
            assignments.append(assignment)
            annotations.append(annotation)
        first = CaseAdjudication(
            adjudication_id="adj-first",
            case_id=assignments[0].case_id,
            adjudicator_id="admin",
            disposition=AnnotationDisposition.ACCEPT,
            expected_alignment_status=AlignmentStatus.ALIGNED,
            expected_findings=(Finding.VALID,),
            rationale="Resolve the independently reviewed case.",
            resolved_annotation_ids=tuple(item.annotation_id for item in annotations),
            created_at="2026-07-20T00:00:00Z",
        )
        repository.submit_case_adjudication(
            project_id=project.project_id, adjudication=first, actor="admin"
        )
        second = first.model_copy(update={"adjudication_id": "adj-second"})
        with pytest.raises(StorageConflictError, match="already submitted"):
            repository.submit_case_adjudication(
                project_id=project.project_id, adjudication=second, actor="admin"
            )
    finally:
        repository.close()


def test_release_assignment_detects_concurrent_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, project, _ = _active_repository(tmp_path)
    try:
        assignment = repository.claim_annotation_assignment(
            project_id=project.project_id, annotator_id="reviewer", actor="reviewer"
        )
        assert assignment is not None
        with repository._lock, repository._connection:
            repository._connection.execute(
                "UPDATE annotation_assignments SET status = ? WHERE assignment_id = ?",
                ("RELEASED", assignment.assignment_id),
            )
        monkeypatch.setattr(repository, "get_annotation_assignment", lambda _: assignment)
        with pytest.raises(StorageConflictError, match="concurrently"):
            repository.release_annotation_assignment(
                assignment.assignment_id, annotator_id="reviewer", actor="reviewer"
            )
        events = repository.list_audit_events(aggregate_id=project.project_id, limit=50)
        assert not any(item["event_type"] == "ANNOTATION_ASSIGNMENT_RELEASED" for item in events)
    finally:
        repository.close()


def test_progress_uses_one_aggregate_query_after_project_lookup(tmp_path: Path) -> None:
    repository, project, _ = _active_repository(tmp_path)
    statements: list[str] = []
    repository._connection.set_trace_callback(statements.append)
    try:
        progress = repository.get_annotation_project_progress(project.project_id)
        assert progress.case_count == 1
    finally:
        repository._connection.set_trace_callback(None)
        repository.close()
    reads = [
        statement
        for statement in statements
        if statement.lstrip().upper().startswith(("SELECT", "WITH"))
    ]
    assert len(reads) <= 2
    assert any(
        statement.lstrip().upper().startswith("WITH ANNOTATION_SUMMARY") for statement in reads
    )


def test_corpus_store_is_cached_for_blind_case_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project, case = _project_case()
    assignment = type(
        "Assignment",
        (),
        {
            "project_id": project.project_id,
            "case_id": case.case_id,
        },
    )()
    # Use the actual model expected by the view.
    from app.evaluation.annotation_ops import AnnotationAssignment, AnnotationAssignmentStatus

    model_assignment = AnnotationAssignment(
        assignment_id="assignment-cache",
        project_id=project.project_id,
        case_id=case.case_id,
        annotator_id="reviewer",
        status=AnnotationAssignmentStatus.ASSIGNED,
        assigned_at="2026-07-20T00:00:00Z",
    )
    del assignment
    annotation_ops._cached_corpus_store.cache_clear()
    original = CorpusStore.__init__
    calls = 0

    def counted(self: CorpusStore, root: str | Path) -> None:
        nonlocal calls
        calls += 1
        original(self, root)

    monkeypatch.setattr(CorpusStore, "__init__", counted)
    build_blind_case_view(project, model_assignment, case)
    build_blind_case_view(project, model_assignment, case)
    assert calls == 1


def test_project_source_manifest_change_is_detected(tmp_path: Path) -> None:
    corpus_root = tmp_path / "corpus"
    corpus_root.mkdir()
    manifest = corpus_root / "manifest.json"
    manifest.write_text('{"version": 1}', encoding="utf-8")
    now = utcnow()
    project = AnnotationProject(
        project_id="project-binding",
        name="Binding",
        benchmark_root="fixture://binding",
        corpus_root=str(corpus_root),
        benchmark_manifest_sha256="b" * 64,
        source_corpus_manifest_sha256=sha256_file(manifest),
        required_annotations_per_case=2,
        case_count=1,
        created_by="admin",
        created_at=now,
        updated_at=now,
    )
    verify_project_source_bindings(project)
    manifest.write_text('{"version": 2}', encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        verify_project_source_bindings(project)


def test_benchmark_manifest_is_sealed_without_invalid_intermediate_state() -> None:
    file = BenchmarkFile(
        relative_path="cases.jsonl",
        record_type="cases",
        record_count=1,
        byte_count=10,
        sha256="a" * 64,
    )
    manifest = create_benchmark_manifest(
        seed=1,
        source_corpus_manifest_sha256="b" * 64,
        case_count=1,
        annotation_count=2,
        adjudication_count=0,
        required_annotations_per_case=2,
        counts_by_split={"TEST": 1},
        counts_by_domain={"domain": 1},
        counts_by_expected_finding={"VALID": 1},
        fixture_annotation_count=2,
        independently_human_adjudicated=False,
        files=(file,),
    )
    assert manifest.content_sha256 != "0" * 64
    assert len(manifest.content_sha256) == 64


def test_audit_chain_force_check_is_incremental_by_default(tmp_path: Path) -> None:
    repository = SQLiteRepository(tmp_path / "audit.db")
    try:
        repository.create_tenant("tenant-a", name="A", actor="admin")
        assert repository.verify_audit_chain(full=True)
        repository.create_tenant("tenant-b", name="B", actor="admin")
        statements: list[str] = []
        repository._connection.set_trace_callback(statements.append)
        assert repository.verify_audit_chain(force=True)
        repository._connection.set_trace_callback(None)
        assert any("WHERE sequence >" in statement for statement in statements)
        assert not any(
            statement.strip() == "SELECT * FROM audit_events ORDER BY sequence"
            for statement in statements
        )
    finally:
        repository.close()


def test_assignment_query_uses_parameterized_released_status() -> None:
    source = inspect.getsource(SQLiteRepository.claim_annotation_assignment)
    assert "aa.status != ?" in source
    assert "AnnotationAssignmentStatus.RELEASED.value}'" not in source
