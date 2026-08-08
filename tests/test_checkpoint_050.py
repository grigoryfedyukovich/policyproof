from __future__ import annotations

import base64
import io

import pytest
from app.documents.structure import (
    GapKind,
    StructureParser,
    parse_pdf_bytes,
    parse_text_source,
)
from app.dsl.ast import (
    BOOL,
    Claim,
    DeclarationStatus,
    Expr,
    ExprOp,
    PolicyModule,
    ReviewStatus,
    Rule,
    SourceRef,
    SymbolDecl,
)
from app.dsl.hashes import module_semantic_hash
from app.evaluation.certification import (
    CertificationReplayCase,
    run_translation_certification_replay,
)
from app.llm.provider import FixtureStructuredOutputProvider, ProviderResult
from app.llm.schemas import AtomEnvelope, PolicyUnitEnvelope, TranslationEnvelope
from app.llm.services import PolicyUnitFormalizationService
from app.main import create_app
from app.policy_builder.builds import BuildStatus, SpanJobStatus
from app.policy_builder.review import ReviewDecisionKind, ReviewTargetKind
from app.policy_builder.testing import PolicyTestCase
from app.policy_builder.workers import PolicyBuildWorker
from app.storage.sqlite import PublicationError, SQLiteRepository
from app.verifier.models import Finding
from fastapi.testclient import TestClient
from pypdf import PdfWriter


def _reviewable_document_and_module() -> tuple[object, PolicyModule, Claim]:
    structured = parse_text_source(
        "# 1 Eligibility\n\nEligible applicants are approved.",
        source_name="eligibility.md",
        media_type="text/markdown",
    )
    span = structured.document.spans[-1]
    ref = SourceRef(span_id=span.span_id, start=0, end=len(span.text))
    module = PolicyModule(
        module_id="eligibility_policy",
        source_document_ids=(structured.document.document_id,),
        declarations=(
            SymbolDecl(
                symbol_id="eligible",
                name="eligible",
                sort=BOOL,
                description="Whether the applicant is eligible",
                provenance=(ref,),
                status=DeclarationStatus.PUBLISHED,
            ),
            SymbolDecl(
                symbol_id="approved",
                name="approved",
                sort=BOOL,
                description="Whether the application is approved",
                provenance=(ref,),
                status=DeclarationStatus.PUBLISHED,
            ),
        ),
        rules=(
            Rule(
                rule_id="eligible_implies_approved",
                name="Eligible applicants are approved",
                guard=Expr.ref("eligible"),
                assertion=Expr.ref("approved"),
                provenance=(ref,),
                review_status=ReviewStatus.PUBLISHED,
                author="reviewer@example.com",
            ),
        ),
    )
    claim = Claim(
        claim_id="eligible_claim",
        premise=Expr.ref("eligible"),
        conclusion=Expr.ref("approved"),
        source_text="An eligible applicant is approved.",
    )
    return structured, module, claim


def test_markdown_structure_extracts_sections_tables_and_references() -> None:
    structured = parse_text_source(
        """# 1 Eligibility

See Section 2 for the fee.

| Tier | Fee |
| --- | --- |
| Standard | 50 |

## 2 Fees

The fee is listed above.
""",
        source_name="policy.md",
        media_type="text/markdown",
    )
    assert structured.parser == StructureParser.MARKDOWN
    assert [section.number for section in structured.sections] == ["1", "2"]
    assert len(structured.tables) == 1
    assert structured.tables[0].headers == ("Tier", "Fee")
    assert structured.tables[0].rows == (("Standard", "50"),)
    reference = structured.cross_references[0]
    assert reference.target == "2"
    assert reference.resolved_section_id == structured.sections[1].section_id
    assert not [gap for gap in structured.gaps if gap.kind == GapKind.UNRESOLVED_REFERENCE]


def test_pdf_empty_page_is_reported_as_extraction_gap() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = io.BytesIO()
    writer.write(output)
    structured = parse_pdf_bytes(output.getvalue(), source_name="empty.pdf")
    assert structured.parser == StructureParser.PDF_TEXT
    assert structured.document.media_type == "application/pdf"
    assert any(gap.kind == GapKind.EMPTY_PDF_PAGE for gap in structured.gaps)


def test_structured_document_round_trip_storage() -> None:
    repository = SQLiteRepository(":memory:")
    try:
        structured = parse_text_source("# Policy\n\nA rule.", source_name="policy.md")
        repository.save_structured_document(structured, actor="alice")
        assert repository.get_structured_document(structured.document.document_id) == structured
        listed = repository.list_documents()
        assert listed[0]["parser_version"] == "structure-v0.5"
        assert repository.verify_audit_chain()
    finally:
        repository.close()


def test_build_job_lease_heartbeat_retry_and_dead_letter() -> None:
    repository = SQLiteRepository(":memory:")
    try:
        structured = parse_text_source("One paragraph.", source_name="policy.txt")
        repository.save_structured_document(structured)
        build = repository.create_policy_build(
            model_id="lease_policy",
            document_id=structured.document.document_id,
            actor="alice",
        )
        job = repository.lease_next_span_job(worker_id="worker-1", build_id=build.build_id)
        assert job is not None and job.status == SpanJobStatus.LEASED
        heartbeat = repository.heartbeat_span_job(
            job_id=job.job_id,
            worker_id="worker-1",
            lease_seconds=120,
        )
        assert heartbeat.lease_owner == "worker-1"
        first = repository.fail_span_job(
            job_id=job.job_id,
            worker_id="worker-1",
            error="transient",
            actor="worker-1",
        )
        assert first.status == SpanJobStatus.RETRY_PENDING
        for expected in (SpanJobStatus.RETRY_PENDING, SpanJobStatus.DEAD_LETTER):
            leased = repository.lease_next_span_job(worker_id="worker-1", build_id=build.build_id)
            assert leased is not None
            failed = repository.fail_span_job(
                job_id=leased.job_id,
                worker_id="worker-1",
                error="still failing",
                actor="worker-1",
            )
            assert failed.status == expected
        assert repository.get_policy_build(build.build_id).status == BuildStatus.FAILED
    finally:
        repository.close()


def test_provider_driven_worker_accepts_source_bound_policy_unit() -> None:
    repository = SQLiteRepository(":memory:")
    try:
        structured = parse_text_source("Unsupported operational note.", source_name="note.txt")
        repository.save_structured_document(structured)
        build = repository.create_policy_build(
            model_id="worker_policy",
            document_id=structured.document.document_id,
            actor="alice",
        )
        span = structured.document.spans[0]
        # propose_via_discourse (used by PolicyBuildWorker since the discourse-
        # pipeline move) calls the provider once per discourse-tree leaf with
        # schema=AtomEnvelope, not once for the whole PolicyUnitEnvelope — this
        # span's text splits into exactly one leaf (a single plain sentence, no
        # discourse connectors), so one fixture response is still correct, but
        # its shape has to match what that one call actually requests.
        atom = AtomEnvelope(
            kind="procedure",
            unsupported={
                "text": span.text,
                "reason": "Operational note has no policy semantics.",
            },
        )
        worker = PolicyBuildWorker(
            repository=repository,
            formalization_service=PolicyUnitFormalizationService(
                FixtureStructuredOutputProvider([atom])
            ),
            worker_id="worker-1",
        )
        result = worker.run_once(build_id=build.build_id)
        assert result.status == SpanJobStatus.ACCEPTED.value
        assert repository.get_policy_build(build.build_id).status == BuildStatus.READY_TO_COMPOSE
    finally:
        repository.close()


class _RecordingProvider:
    """Like FixtureStructuredOutputProvider, but records (schema, payload)
    per call so a test can inspect what a later call was actually sent --
    FixtureStructuredOutputProvider deliberately discards its payload
    argument, so it can't be used for this.
    """

    provider_name = "recording-fixture"
    model_name = "recording-fixture-v1"

    def __init__(self, responses: list) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[type, dict]] = []

    def generate(self, *, schema, system_prompt, payload, max_output_tokens):
        del system_prompt, max_output_tokens
        self.calls.append((schema, payload))
        value = self._responses.pop(0)
        parsed = value if isinstance(value, schema) else schema.model_validate(value)
        return ProviderResult(parsed=parsed, provider=self.provider_name, model_name=self.model_name)


def test_worker_seeds_known_labels_from_sibling_spans_in_same_build() -> None:
    """A concept formalized in one span of a build should be offered as a
    known-label hint when a later span in the *same* build is formalized --
    this is what PolicyBuildWorker._known_labels_from_accepted_jobs feeds
    into propose_via_discourse, so that recurring wording in the same
    document is more likely to land on the same symbol_id outright instead
    of relying entirely on policy_builder.composition's after-the-fact
    Jaccard/exact-name symbol linking to catch it.
    """
    repository = SQLiteRepository(":memory:")
    try:
        # Two blank-line-separated paragraphs normalize to two spans/two jobs
        # (see app.documents.normalization._segment_blocks); each is a single
        # plain sentence with no discourse connectors, so each splits into
        # exactly one discourse-tree leaf/job -- one AtomEnvelope call per span.
        structured = parse_text_source(
            "You may sign the form.\n\nYou may enter the building.",
            source_name="policy.txt",
        )
        repository.save_structured_document(structured)
        build = repository.create_policy_build(
            model_id="known_labels_policy",
            document_id=structured.document.document_id,
            actor="alice",
        )
        atom_span_a = AtomEnvelope(kind="action", action={"label": "sign the form", "modality": "may"})
        atom_span_b = AtomEnvelope(kind="action", action={"label": "enter the building", "modality": "may"})
        provider = _RecordingProvider([atom_span_a, atom_span_b])
        worker = PolicyBuildWorker(
            repository=repository,
            formalization_service=PolicyUnitFormalizationService(provider),
            worker_id="worker-1",
        )

        first = worker.run_once(build_id=build.build_id)
        assert first.status == SpanJobStatus.ACCEPTED.value
        second = worker.run_once(build_id=build.build_id)
        assert second.status == SpanJobStatus.ACCEPTED.value

        assert len(provider.calls) == 2
        first_schema, first_payload = provider.calls[0]
        second_schema, second_payload = provider.calls[1]
        assert first_schema is AtomEnvelope
        assert second_schema is AtomEnvelope

        # First span's own call has no sibling proposals yet.
        assert first_payload["known_labels"]["actions"] == []
        # Second span's call was seeded with the first span's declared label.
        assert "sign the form" in second_payload["known_labels"]["actions"]
    finally:
        repository.close()


def test_persisted_reviews_and_mandatory_tests_gate_publication() -> None:
    structured, module, claim = _reviewable_document_and_module()
    repository = SQLiteRepository(":memory:")
    try:
        repository.save_structured_document(structured, actor="alice")
        version = repository.create_policy_version(module, actor="alice")
        with pytest.raises(PublicationError, match="persisted review approvals"):
            repository.publish_policy_version(
                version.version_id,
                actor="publisher",
                require_review_decisions=True,
            )
        for kind, target_id in (
            (ReviewTargetKind.SYMBOL, "eligible"),
            (ReviewTargetKind.SYMBOL, "approved"),
            (ReviewTargetKind.RULE, "eligible_implies_approved"),
        ):
            repository.record_review_decision(
                version_id=version.version_id,
                target_kind=kind,
                target_id=target_id,
                decision=ReviewDecisionKind.APPROVE,
                reviewer="reviewer@example.com",
                rationale="Matches the cited policy text.",
            )
        assert repository.get_review_summary(version.version_id).publishable
        case = PolicyTestCase(
            test_id="eligible_entails_approved",
            claim=claim,
            expected_finding=Finding.VALID,
        )
        suite = repository.create_policy_test_suite(
            version_id=version.version_id,
            name="Mandatory eligibility tests",
            cases=(case,),
            created_by="reviewer@example.com",
            activate=True,
        )
        with pytest.raises(PublicationError, match="no passing latest run"):
            repository.publish_policy_version(
                version.version_id,
                actor="publisher",
                require_review_decisions=True,
                require_tests=True,
            )
        run = repository.run_policy_test_suite(
            suite_id=suite.suite_id,
            runner="ci@example.com",
        )
        assert run.passed
        readiness = repository.assess_publication_readiness(
            version.version_id,
            minimum_source_coverage=0.4,
        )
        assert readiness.publishable
        published = repository.publish_policy_version(
            version.version_id,
            actor="publisher",
            require_review_decisions=True,
            require_tests=True,
        )
        assert published.status.value == "PUBLISHED"
    finally:
        repository.close()


def test_latest_review_decision_supersedes_earlier_approval() -> None:
    structured, module, _ = _reviewable_document_and_module()
    repository = SQLiteRepository(":memory:")
    try:
        repository.save_structured_document(structured)
        version = repository.create_policy_version(module, actor="alice")
        repository.record_review_decision(
            version_id=version.version_id,
            target_kind=ReviewTargetKind.RULE,
            target_id="eligible_implies_approved",
            decision=ReviewDecisionKind.APPROVE,
            reviewer="reviewer@example.com",
            rationale="Initially approved.",
        )
        repository.record_review_decision(
            version_id=version.version_id,
            target_kind=ReviewTargetKind.RULE,
            target_id="eligible_implies_approved",
            decision=ReviewDecisionKind.REQUEST_CHANGES,
            reviewer="reviewer@example.com",
            rationale="Found an ambiguity during final review.",
        )
        summary = repository.get_review_summary(version.version_id)
        state = next(
            item for item in summary.targets if item.target_id == "eligible_implies_approved"
        )
        assert state.latest_decision == ReviewDecisionKind.REQUEST_CHANGES
        assert not summary.publishable
    finally:
        repository.close()


def test_translation_certification_measures_repetition_stability() -> None:
    _, module, claim = _reviewable_document_and_module()

    def output(translator_id: str, conclusion: Expr) -> str:
        translated = claim.model_copy(update={"claim_id": translator_id, "conclusion": conclusion})
        return TranslationEnvelope(
            claims=[translated],
            translator_id=translator_id,
            policy_model_id=module.module_id,
            policy_semantic_hash=module_semantic_hash(module),
        ).model_dump_json()

    clean = CertificationReplayCase(
        case_id="stable",
        text=claim.source_text,
        expected_claims=(claim,),
        raw_outputs=(output("a", claim.conclusion), output("b", claim.conclusion)),
    )
    unstable = CertificationReplayCase(
        case_id="unstable",
        text=claim.source_text,
        expected_claims=(claim,),
        raw_outputs=(
            output("c", claim.conclusion),
            output("d", Expr(op=ExprOp.NOT, arg=claim.conclusion)),
        ),
    )
    report = run_translation_certification_replay(
        module,
        (clean, unstable),
        minimum_semantic_match_rate=0.75,
        minimum_stable_case_rate=0.5,
    )
    assert report.parse_success_rate == 1.0
    assert report.semantic_match_rate == 0.75
    assert report.stable_case_rate == 0.5
    assert report.passed


def test_checkpoint_050_api_structured_ingest_review_and_worker_lease() -> None:
    app = create_app(db_path=":memory:")
    with TestClient(app) as client:
        structured_response = client.post(
            "/api/documents/structured",
            json={
                "source_name": "policy.md",
                "media_type": "text/markdown",
                "text": "# Policy\n\nOne rule.",
                "actor": "alice",
            },
        )
        assert structured_response.status_code == 201
        structured = structured_response.json()
        document_id = structured["document"]["document_id"]
        assert client.get(f"/api/documents/{document_id}/structure").status_code == 200
        build = client.post(
            "/api/policy-models/api_policy/builds",
            json={"document_id": document_id, "actor": "alice"},
        ).json()
        lease = client.post(
            "/api/build-jobs/lease",
            json={"worker_id": "worker-api", "build_id": build["build_id"]},
        )
        assert lease.status_code == 200
        assert lease.json()["job"]["status"] == "LEASED"
        assert client.get("/api/health").json()["application_version"] == "0.11.5"


def test_checkpoint_050_api_accepts_base64_pdf() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = io.BytesIO()
    writer.write(output)
    app = create_app(db_path=":memory:")
    with TestClient(app) as client:
        response = client.post(
            "/api/documents/structured",
            json={
                "source_name": "blank.pdf",
                "media_type": "application/pdf",
                "content_base64": base64.b64encode(output.getvalue()).decode(),
                "actor": "alice",
            },
        )
        assert response.status_code == 201
        assert response.json()["gaps"][0]["kind"] == "EMPTY_PDF_PAGE"
