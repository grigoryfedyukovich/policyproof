from __future__ import annotations

import argparse
import json
import os
from collections.abc import Sequence
from pathlib import Path

from app.documents.structure import parse_text_source
from app.dsl.ast import BOOL, PolicyModule, SymbolDecl
from app.dsl.hashes import module_semantic_hash
from app.dsl.renderer import render_module
from app.evaluation.annotation_ops import (
    AnnotationProjectStatus,
    ReleaseAttestation,
    compare_certification_runs,
    create_project_definition,
    create_release_attestation,
    export_annotation_project_package,
    verify_release_attestation,
)
from app.evaluation.certification import (
    CertificationReplayCase,
    run_translation_certification_replay,
)
from app.evaluation.corpus import CorpusStore, SyntheticCorpusConfig, generate_corpus
from app.evaluation.corpus_runner import run_corpus_regression
from app.evaluation.governance import (
    BenchmarkPackageStore,
    BenchmarkSplit,
    generate_fixture_benchmark_package,
)
from app.evaluation.live_certification import (
    LiveCertificationRun,
    run_corpus_live_certification_replay,
)
from app.evaluation.pilot import generate_pilot_manifest, run_pilot_benchmark
from app.evaluation.retrieval_certification import (
    RetrievalCertificationCase,
    run_retrieval_certification,
)
from app.examples import demo_claims, park_policy
from app.llm.config import LLMSettings
from app.llm.intake import parse_translation_output
from app.llm.openai_provider import create_structured_output_provider_from_env
from app.llm.provider import FixtureStructuredOutputProvider
from app.llm.schemas import AnswerRevisionEnvelope, TranslationEnvelope
from app.llm.services import AnswerRevisionService, ClaimTranslationService
from app.policy_builder.linting import lint_module
from app.policy_builder.retrieval import DeterministicHashEmbedder
from app.security.auth import AuthSettings, Role, TokenService
from app.skill_verification.corpus import (
    SkillCorpusStore,
    generate_skill_corpus,
    run_skill_corpus_regression,
)
from app.storage.factory import create_repository
from app.verifier.ensemble import verify_translation_ensemble
from app.verifier.refinement import refine_answer
from app.verifier.verification import verify_claim


def demo() -> None:
    module = park_policy()
    print(render_module(module))
    print("\nLINT")
    print(json.dumps([item.model_dump(mode="json") for item in lint_module(module)], indent=2))
    print("\nVERIFICATION")
    for name, claim in demo_claims().items():
        result = verify_claim(module, claim)
        print(f"\n{name}: {result.finding}")
        print(result.model_dump_json(indent=2))


def assurance_demo() -> None:
    result = verify_claim(
        park_policy(),
        demo_claims()["valid"],
        high_assurance=True,
    )
    print(result.model_dump_json(indent=2))
    if result.finding.value != "VALID":
        raise SystemExit(1)


def refinement_demo() -> None:
    module = park_policy()

    def output(translator_id: str, claim_name: str) -> str:
        claim = demo_claims()[claim_name].model_copy(
            update={"claim_id": f"{translator_id}_{claim_name}"}
        )
        return TranslationEnvelope(
            claims=[claim],
            translator_id=translator_id,
            policy_model_id=module.module_id,
            policy_semantic_hash=module_semantic_hash(module),
        ).model_dump_json()

    translators = [
        (
            translator_id,
            ClaimTranslationService(
                FixtureStructuredOutputProvider(
                    [output(translator_id, "invalid"), output(translator_id, "valid")]
                )
            ),
        )
        for translator_id in ("translator_a", "translator_b", "translator_c")
    ]
    revision_service = AnswerRevisionService(
        FixtureStructuredOutputProvider(
            [
                AnswerRevisionEnvelope(
                    revision_id="demo_revision",
                    reviser_id="fixture",
                    revised_answer="Yes. In low season, a budget of $40 is enough.",
                    change_summary=["Corrected the affordability conclusion."],
                )
            ]
        )
    )
    result = refine_answer(
        module=module,
        question="Is a budget of $40 enough during low season?",
        initial_answer="No, a budget of $40 is not enough.",
        revision_service=revision_service,
        translators=translators,
        max_iterations=1,
    )
    print(result.model_dump_json(indent=2))
    if result.status.value != "VERIFIED":
        raise SystemExit(1)


def _load_policy_module(path: str) -> PolicyModule:
    return PolicyModule.model_validate_json(Path(path).read_text(encoding="utf-8"))


def llm_status_cli() -> None:
    settings = LLMSettings.from_env()
    print(
        json.dumps(
            {
                "enabled": settings.enabled,
                "provider": settings.provider if settings.enabled else None,
                "model": settings.model if settings.enabled else None,
                "api_mode": settings.api_mode if settings.enabled else None,
                "cache_enabled": settings.cache_enabled if settings.enabled else False,
                "credential_source": "server_environment" if settings.enabled else None,
            },
            indent=2,
        )
    )


def llm_translate_cli(
    policy_model_path: str,
    text: str,
    *,
    translator_count: int,
) -> None:
    provider = create_structured_output_provider_from_env()
    if provider is None:
        raise SystemExit(
            "live LLM provider is disabled; set POLICYPROOF_LLM_PROVIDER=openai (with OPENAI_API_KEY) or =ollama (with a local Ollama instance running)"
        )
    module = _load_policy_module(policy_model_path)
    service = ClaimTranslationService(provider)
    translations: list[dict[str, object]] = []
    for index in range(translator_count):
        translator_id = f"translator_{index + 1}"
        result = service.translate(text=text, module=module, translator_id=translator_id)
        accepted = parse_translation_output(result.raw_output, module)
        if accepted.envelope.translator_id != translator_id:
            raise SystemExit(
                f"provider translator_id mismatch: expected {translator_id}, "
                f"got {accepted.envelope.translator_id}"
            )
        translations.append(
            {
                "translator_id": translator_id,
                "envelope": accepted.envelope.model_dump(mode="json"),
                "provider": result.provider,
                "model_name": result.model_name,
                "response_id": result.response_id,
                "request_id": result.request_id,
                "usage": result.usage,
                "metadata": result.metadata,
            }
        )
    print(json.dumps({"translations": translations}, indent=2))


def llm_verify_cli(
    policy_model_path: str,
    text: str,
    *,
    translator_count: int,
    required_agreement: int | None,
    timeout_ms: int,
) -> None:
    provider = create_structured_output_provider_from_env()
    if provider is None:
        raise SystemExit(
            "live LLM provider is disabled; set POLICYPROOF_LLM_PROVIDER=openai (with OPENAI_API_KEY) or =ollama (with a local Ollama instance running)"
        )
    module = _load_policy_module(policy_model_path)
    service = ClaimTranslationService(provider)
    outputs: list[str] = []
    metadata: list[dict[str, object]] = []
    for index in range(translator_count):
        translator_id = f"translator_{index + 1}"
        result = service.translate(text=text, module=module, translator_id=translator_id)
        accepted = parse_translation_output(result.raw_output, module)
        if accepted.envelope.translator_id != translator_id:
            raise SystemExit(
                f"provider translator_id mismatch: expected {translator_id}, "
                f"got {accepted.envelope.translator_id}"
            )
        outputs.append(result.raw_output)
        metadata.append(
            {
                "translator_id": translator_id,
                "provider": result.provider,
                "model_name": result.model_name,
                "response_id": result.response_id,
                "request_id": result.request_id,
                "usage": result.usage,
                "metadata": result.metadata,
            }
        )
    verification = verify_translation_ensemble(
        module,
        outputs,
        required_agreement=required_agreement,
        timeout_ms=timeout_ms,
    )
    print(
        json.dumps(
            {
                "translations": metadata,
                "verification": verification.model_dump(mode="json"),
            },
            indent=2,
        )
    )


def document_demo() -> None:
    text = """# 1 Admission policy

See Section 2 for discounts.

| Season | Fee |
| --- | --- |
| Regular | 50 |

## 2 Discounts

Seniors older than 65 receive a 40% discount."""
    structured = parse_text_source(
        text,
        source_name="admission-policy.md",
        media_type="text/markdown",
    )
    print(structured.model_dump_json(indent=2))


def retrieval_certification_demo() -> None:
    module = PolicyModule(
        module_id="retrieval-demo",
        declarations=(
            SymbolDecl(
                symbol_id="refund_delay",
                name="refund delay threshold",
                aliases=("delay hours",),
                sort=BOOL,
                description="Whether the required delay for a refund is met",
            ),
            SymbolDecl(
                symbol_id="bereavement_exception",
                name="bereavement exception",
                sort=BOOL,
                description="Whether a death-related refund exception applies",
            ),
        ),
        rules=(),
    )
    report = run_retrieval_certification(
        (
            RetrievalCertificationCase(
                case_id="refund-delay",
                policy_model=module,
                query="required flight delay hours for refund",
                relevant_symbol_ids=("refund_delay",),
            ),
            RetrievalCertificationCase(
                case_id="bereavement",
                policy_model=module,
                query="death or bereavement exception",
                relevant_symbol_ids=("bereavement_exception",),
            ),
        ),
        embedder=DeterministicHashEmbedder(dimensions=64),
        k=2,
        minimum_recall_at_k=1.0,
        minimum_mrr=0.5,
    )
    print(report.model_dump_json(indent=2))
    if not report.passed:
        raise SystemExit(1)


def certification_demo() -> None:
    module = park_policy()
    claim = demo_claims()["valid"]
    outputs = tuple(
        TranslationEnvelope(
            claims=[claim.model_copy(update={"claim_id": f"cert_{index}"})],
            translator_id=f"cert_translator_{index}",
            policy_model_id=module.module_id,
            policy_semantic_hash=module_semantic_hash(module),
        ).model_dump_json()
        for index in range(1, 4)
    )
    report = run_translation_certification_replay(
        module,
        (
            CertificationReplayCase(
                case_id="park-valid-repetition",
                text=claim.source_text,
                expected_claims=(claim,),
                raw_outputs=outputs,
            ),
        ),
    )
    print(report.model_dump_json(indent=2))
    if not report.passed:
        raise SystemExit(1)


def init_db(path: str) -> None:
    if not path.startswith(("postgres://", "postgresql://")):
        destination = Path(path.removeprefix("sqlite:///"))
        destination.parent.mkdir(parents=True, exist_ok=True)
    repository = create_repository(path)
    repository.close()
    print(f"Initialized PolicyProof database at {path}")


def bootstrap_tenant(
    database: str,
    *,
    tenant_id: str,
    tenant_name: str,
    user_id: str,
    email: str | None,
    roles: tuple[Role, ...],
) -> None:
    repository = create_repository(database)
    try:
        repository.create_tenant(tenant_id, name=tenant_name, actor="bootstrap-cli")
        repository.upsert_user(
            user_id,
            email=email,
            display_name=user_id,
            actor="bootstrap-cli",
        )
        membership = repository.set_tenant_membership(
            tenant_id=tenant_id,
            user_id=user_id,
            roles=tuple(role.value for role in roles),
            actor="bootstrap-cli",
        )
        print(json.dumps(membership, indent=2))
    finally:
        repository.close()


def issue_token(
    database: str,
    *,
    tenant_id: str,
    user_id: str,
    secret: str,
    issuer: str,
    ttl_seconds: int,
) -> None:
    repository = create_repository(database)
    try:
        membership = repository.get_tenant_membership(tenant_id=tenant_id, user_id=user_id)
        if membership is None or membership["disabled"]:
            raise SystemExit("active tenant membership not found")
        roles = tuple(Role(item) for item in membership["roles"])
        service = TokenService(
            AuthSettings(required=True, secret=secret, issuer=issuer, token_ttl_seconds=ttl_seconds)
        )
        print(
            service.issue(
                user_id=user_id,
                tenant_id=tenant_id,
                roles=roles,
                email=membership["email"],
                ttl_seconds=ttl_seconds,
            )
        )
    finally:
        repository.close()


def generate_local_corpus(
    path: str,
    *,
    seed: int,
    shard_size: int,
    overwrite: bool,
) -> None:
    manifest = generate_corpus(
        path,
        config=SyntheticCorpusConfig(seed=seed, shard_size=shard_size),
        overwrite=overwrite,
    )
    print(manifest.model_dump_json(indent=2))


def verify_local_corpus(path: str, *, validate_records: bool) -> None:
    store = CorpusStore(path)
    store.verify_integrity(validate_records=validate_records)
    print(
        json.dumps(
            {
                "corpus_version": store.manifest.corpus_version,
                "queries": store.manifest.query_count,
                "outputs": store.manifest.output_count,
                "integrity": "VALID",
                "records_validated": validate_records,
            },
            indent=2,
        )
    )


def run_local_corpus_regression(path: str, *, limit: int, timeout_ms: int) -> None:
    report = run_corpus_regression(
        path,
        limit=None if limit == 0 else limit,
        timeout_ms=timeout_ms,
    )
    print(report.model_dump_json(indent=2))
    if not report.passed:
        raise SystemExit(1)


def generate_skill_corpus_cli(path: str) -> None:
    manifest = generate_skill_corpus(path)
    print(manifest.model_dump_json(indent=2))


def verify_skill_corpus_cli(path: str, *, validate_records: bool) -> None:
    store = SkillCorpusStore(path)
    store.verify_integrity(validate_records=validate_records)
    print(
        json.dumps(
            {
                "corpus_version": store.manifest.corpus_version,
                "packages": store.manifest.package_count,
                "traces": store.manifest.trace_count,
                "translator_outputs": store.manifest.translator_output_count,
                "deterministic_tests": store.manifest.deterministic_test_count,
                "integrity": "VALID",
                "records_validated": validate_records,
            },
            indent=2,
        )
    )


def run_skill_corpus_regression_cli(path: str, *, limit: int) -> None:
    report = run_skill_corpus_regression(path, limit=None if limit == 0 else limit)
    print(report.model_dump_json(indent=2))
    if not report.passed:
        raise SystemExit(1)


def generate_local_pilot(
    corpus_root: str,
    manifest_path: str,
    *,
    single_per_domain_finding: int,
    multi_per_domain: int,
    overwrite: bool,
) -> None:
    manifest = generate_pilot_manifest(
        corpus_root,
        manifest_path,
        single_per_domain_finding=single_per_domain_finding,
        multi_per_domain=multi_per_domain,
        overwrite=overwrite,
    )
    print(manifest.model_dump_json(indent=2))


def run_local_pilot(
    corpus_root: str,
    manifest_path: str,
    *,
    limit: int,
    timeout_ms: int,
    high_assurance: bool,
) -> None:
    report = run_pilot_benchmark(
        corpus_root,
        manifest_path,
        limit=None if limit == 0 else limit,
        timeout_ms=timeout_ms,
        high_assurance=high_assurance,
    )
    print(report.model_dump_json(indent=2))
    if not report.release_gate_passed:
        raise SystemExit(1)


def generate_benchmark_fixture(
    corpus_root: str,
    output_root: str,
    *,
    case_count: int,
    seed: int,
    overwrite: bool,
) -> None:
    manifest = generate_fixture_benchmark_package(
        corpus_root,
        output_root,
        case_count=case_count,
        seed=seed,
        overwrite=overwrite,
    )
    print(manifest.model_dump_json(indent=2))


def verify_benchmark_package(
    benchmark_root: str,
    *,
    corpus_root: str | None,
    leakage_threshold: float,
) -> None:
    report = BenchmarkPackageStore(benchmark_root).verify_integrity(
        source_corpus_root=corpus_root,
        leakage_threshold=leakage_threshold,
    )
    print(report.model_dump_json(indent=2))
    if not report.integrity_valid or not report.source_binding_valid or not report.leakage.passed:
        raise SystemExit(1)


def run_live_certification_replay(
    corpus_root: str,
    benchmark_root: str,
    *,
    run_id: str,
    split: BenchmarkSplit,
    limit: int,
    repetitions: int,
    timeout_ms: int,
    output_path: str | None,
) -> None:
    report = run_corpus_live_certification_replay(
        corpus_root,
        benchmark_root,
        run_id=run_id,
        split=split,
        limit=None if limit == 0 else limit,
        repetitions=repetitions,
        timeout_ms=timeout_ms,
    )
    payload = report.model_dump_json(indent=2)
    if output_path is not None:
        Path(output_path).write_text(payload + "\n", encoding="utf-8")
    print(payload)
    if not report.passed:
        raise SystemExit(1)


def create_annotation_project_cli(
    database: str,
    benchmark_root: str,
    corpus_root: str,
    *,
    name: str,
    created_by: str,
    required_annotations: int | None,
    activate: bool,
) -> None:
    project, cases = create_project_definition(
        name=name,
        benchmark_root=benchmark_root,
        corpus_root=corpus_root,
        created_by=created_by,
        required_annotations_per_case=required_annotations,
    )
    repository = create_repository(database)
    try:
        repository.create_annotation_project(project, cases, actor=created_by)
        if activate:
            project = repository.set_annotation_project_status(
                project.project_id, AnnotationProjectStatus.ACTIVE, actor=created_by
            )
        print(project.model_dump_json(indent=2))
    finally:
        repository.close()


def set_annotation_project_status_cli(
    database: str, project_id: str, *, status: AnnotationProjectStatus, actor: str
) -> None:
    repository = create_repository(database)
    try:
        result = repository.set_annotation_project_status(project_id, status, actor=actor)
        print(result.model_dump_json(indent=2))
    finally:
        repository.close()


def export_annotation_project_cli(
    database: str,
    project_id: str,
    output_root: str,
    *,
    overwrite: bool,
) -> None:
    repository = create_repository(database)
    try:
        project = repository.get_annotation_project(project_id)
        result = export_annotation_project_package(
            project,
            repository.list_annotation_project_cases(project_id),
            repository.list_case_annotations(project_id),
            repository.list_case_adjudications(project_id),
            output_root,
            overwrite=overwrite,
        )
        print(result.model_dump_json(indent=2))
        if not result.validation_ready:
            raise SystemExit(1)
    finally:
        repository.close()


def compare_certification_runs_cli(
    baseline_path: str, candidate_path: str, *, output_path: str | None
) -> None:
    baseline = LiveCertificationRun.model_validate_json(
        Path(baseline_path).read_text(encoding="utf-8")
    )
    candidate = LiveCertificationRun.model_validate_json(
        Path(candidate_path).read_text(encoding="utf-8")
    )
    report = compare_certification_runs(baseline, candidate)
    payload = report.model_dump_json(indent=2)
    if output_path is not None:
        Path(output_path).write_text(payload + "\n", encoding="utf-8")
    print(payload)
    if not report.passed:
        raise SystemExit(1)


def sign_release_attestation_cli(
    certification_path: str,
    *,
    project_id: str,
    benchmark_hash: str,
    issued_by: str,
    claims: tuple[str, ...],
    secret_env: str,
    output_path: str,
) -> None:
    secret = os.getenv(secret_env)
    if secret is None:
        raise SystemExit(f"environment variable {secret_env} is not set")
    certification = LiveCertificationRun.model_validate_json(
        Path(certification_path).read_text(encoding="utf-8")
    )
    if not certification.passed:
        raise SystemExit("certification run did not pass")
    attestation = create_release_attestation(
        project_id=project_id,
        benchmark_content_sha256=benchmark_hash,
        certification=certification,
        issued_by=issued_by,
        claims=claims,
        secret=secret,
    )
    Path(output_path).write_text(attestation.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(attestation.model_dump_json(indent=2))


def verify_release_attestation_cli(attestation_path: str, *, secret_env: str) -> None:
    secret = os.getenv(secret_env)
    if secret is None:
        raise SystemExit(f"environment variable {secret_env} is not set")
    attestation = ReleaseAttestation.model_validate_json(
        Path(attestation_path).read_text(encoding="utf-8")
    )
    valid = verify_release_attestation(attestation, secret=secret)
    print(json.dumps({"valid": valid}, indent=2))
    if not valid:
        raise SystemExit(1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="policyproof")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("demo", help="Run the solver-backed park-policy example")
    subparsers.add_parser(
        "assurance-demo", help="Recheck a VALID finding with the optional cvc5 solver"
    )
    subparsers.add_parser(
        "refinement-demo", help="Run a deterministic solver-grounded answer revision"
    )
    subparsers.add_parser(
        "document-demo", help="Show structured Markdown ingestion, tables, and references"
    )
    subparsers.add_parser(
        "certification-demo", help="Replay repeated translations through semantic certification"
    )
    subparsers.add_parser(
        "retrieval-certification-demo",
        help="Run the content-addressed symbol-retrieval certification gate",
    )
    subparsers.add_parser(
        "llm-status",
        help="Show live LLM configuration without exposing credentials",
    )
    llm_translate = subparsers.add_parser(
        "llm-translate",
        help="Translate text into typed claims with the configured live provider",
    )
    llm_translate.add_argument("policy_model")
    llm_translate.add_argument("text")
    llm_translate.add_argument("--translator-count", type=int, default=3, choices=range(1, 11))
    llm_verify = subparsers.add_parser(
        "llm-verify",
        help="Run a live translation ensemble and solver-backed verification",
    )
    llm_verify.add_argument("policy_model")
    llm_verify.add_argument("text")
    llm_verify.add_argument("--translator-count", type=int, default=3, choices=range(1, 11))
    llm_verify.add_argument("--required-agreement", type=int)
    llm_verify.add_argument("--timeout-ms", type=int, default=2_000)
    database = subparsers.add_parser(
        "init-db", help="Create or migrate a SQLite/PostgreSQL PolicyProof database"
    )
    database.add_argument("path")
    bootstrap = subparsers.add_parser(
        "bootstrap-tenant", help="Create a tenant, user, and initial membership"
    )
    bootstrap.add_argument("database")
    bootstrap.add_argument("--tenant-id", required=True)
    bootstrap.add_argument("--tenant-name", required=True)
    bootstrap.add_argument("--user-id", required=True)
    bootstrap.add_argument("--email")
    bootstrap.add_argument(
        "--roles",
        default="ADMIN",
        help="Comma-separated roles such as ADMIN or EDITOR,REVIEWER",
    )
    token = subparsers.add_parser(
        "issue-token", help="Issue an HMAC bearer token for an active membership"
    )
    token.add_argument("database")
    token.add_argument("--tenant-id", required=True)
    token.add_argument("--user-id", required=True)
    token.add_argument("--secret", required=True)
    token.add_argument("--issuer", default="policyproof")
    token.add_argument("--ttl-seconds", type=int, default=3600)
    corpus = subparsers.add_parser(
        "generate-corpus", help="Generate the deterministic local synthetic corpus"
    )
    corpus.add_argument("path")
    corpus.add_argument("--seed", type=int, default=20_260_719)
    corpus.add_argument("--shard-size", type=int, default=1_000)
    corpus.add_argument("--overwrite", action="store_true")
    corpus_verify = subparsers.add_parser(
        "verify-corpus", help="Verify local corpus hashes, counts, and record contracts"
    )
    corpus_verify.add_argument("path")
    corpus_verify.add_argument(
        "--hashes-only",
        action="store_true",
        help="Skip Pydantic record and relationship validation",
    )
    corpus_regression = subparsers.add_parser(
        "run-corpus-regression",
        help="Run intake, alignment, and direct-verification checks on a stratified corpus sample",
    )
    corpus_regression.add_argument("path")
    corpus_regression.add_argument(
        "--limit",
        type=int,
        default=120,
        help="Number of stratified cases; use 0 for the complete corpus",
    )
    corpus_regression.add_argument("--timeout-ms", type=int, default=2_000)
    skill_corpus = subparsers.add_parser(
        "generate-skill-corpus",
        help="Generate the deterministic skill-verification corpus",
    )
    skill_corpus.add_argument("path")
    skill_corpus_verify = subparsers.add_parser(
        "verify-skill-corpus",
        help="Verify skill corpus hashes, schemas, trace chains, and bindings",
    )
    skill_corpus_verify.add_argument("path")
    skill_corpus_verify.add_argument(
        "--hashes-only",
        action="store_true",
        help="Skip record parsing and relationship validation",
    )
    skill_corpus_regression = subparsers.add_parser(
        "run-skill-corpus-regression",
        help="Run deterministic skill-verification vectors and translator intake checks",
    )
    skill_corpus_regression.add_argument("path")
    skill_corpus_regression.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Number of deterministic vectors; use 0 for all 1,200",
    )
    pilot_generate = subparsers.add_parser(
        "generate-pilot-benchmark",
        help="Create a content-addressed pilot benchmark manifest from the local corpus",
    )
    pilot_generate.add_argument("corpus_root")
    pilot_generate.add_argument("manifest_path")
    pilot_generate.add_argument("--single-per-domain-finding", type=int, default=40)
    pilot_generate.add_argument("--multi-per-domain", type=int, default=40)
    pilot_generate.add_argument("--overwrite", action="store_true")
    pilot_run = subparsers.add_parser(
        "run-pilot-benchmark",
        help="Run the pilot release gate over intake, alignment, and exact findings",
    )
    pilot_run.add_argument("corpus_root")
    pilot_run.add_argument("manifest_path")
    pilot_run.add_argument("--limit", type=int, default=0)
    pilot_run.add_argument("--timeout-ms", type=int, default=2_000)
    pilot_run.add_argument("--high-assurance", action="store_true")
    benchmark_generate = subparsers.add_parser(
        "generate-benchmark-fixture",
        help="Generate a content-addressed mock-adjudicated benchmark package",
    )
    benchmark_generate.add_argument("corpus_root")
    benchmark_generate.add_argument("output_root")
    benchmark_generate.add_argument("--case-count", type=int, default=1_200)
    benchmark_generate.add_argument("--seed", type=int, default=20_260_719)
    benchmark_generate.add_argument("--overwrite", action="store_true")
    benchmark_verify = subparsers.add_parser(
        "verify-benchmark-package",
        help="Verify benchmark hashes, annotation consensus, source binding, and split leakage",
    )
    benchmark_verify.add_argument("benchmark_root")
    benchmark_verify.add_argument("--corpus-root")
    benchmark_verify.add_argument("--leakage-threshold", type=float, default=0.92)
    live_replay = subparsers.add_parser(
        "run-live-certification-replay",
        help="Exercise the repeated live-provider certification protocol with local corpus outputs",
    )
    live_replay.add_argument("corpus_root")
    live_replay.add_argument("benchmark_root")
    live_replay.add_argument("--run-id", default="local-replay")
    live_replay.add_argument(
        "--split", choices=[item.value for item in BenchmarkSplit], default="TEST"
    )
    live_replay.add_argument("--limit", type=int, default=20)
    live_replay.add_argument("--repetitions", type=int, default=3)
    live_replay.add_argument("--timeout-ms", type=int, default=2_000)
    live_replay.add_argument("--output")
    annotation_create = subparsers.add_parser(
        "create-annotation-project",
        help="Create a persisted blind human-annotation project from a benchmark package",
    )
    annotation_create.add_argument("database")
    annotation_create.add_argument("benchmark_root")
    annotation_create.add_argument("corpus_root")
    annotation_create.add_argument("--name", required=True)
    annotation_create.add_argument("--created-by", required=True)
    annotation_create.add_argument("--required-annotations", type=int)
    annotation_create.add_argument("--activate", action="store_true")
    annotation_status = subparsers.add_parser(
        "set-annotation-project-status", help="Transition an annotation project lifecycle state"
    )
    annotation_status.add_argument("database")
    annotation_status.add_argument("project_id")
    annotation_status.add_argument(
        "status", choices=[item.value for item in AnnotationProjectStatus]
    )
    annotation_status.add_argument("--actor", required=True)
    annotation_export = subparsers.add_parser(
        "export-annotation-project", help="Export annotations and adjudications as a sealed package"
    )
    annotation_export.add_argument("database")
    annotation_export.add_argument("project_id")
    annotation_export.add_argument("output_root")
    annotation_export.add_argument("--overwrite", action="store_true")
    drift = subparsers.add_parser(
        "compare-certification-runs",
        help="Detect case-level regressions between certification runs",
    )
    drift.add_argument("baseline")
    drift.add_argument("candidate")
    drift.add_argument("--output")
    attest = subparsers.add_parser(
        "sign-release-attestation", help="Sign a passing certification run and benchmark binding"
    )
    attest.add_argument("certification")
    attest.add_argument("--project-id", required=True)
    attest.add_argument("--benchmark-hash", required=True)
    attest.add_argument("--issued-by", required=True)
    attest.add_argument("--claim", action="append", required=True)
    attest.add_argument("--secret-env", default="POLICYPROOF_ATTESTATION_SECRET")
    attest.add_argument("--output", required=True)
    attest_verify = subparsers.add_parser(
        "verify-release-attestation", help="Verify a signed release attestation"
    )
    attest_verify.add_argument("attestation")
    attest_verify.add_argument("--secret-env", default="POLICYPROOF_ATTESTATION_SECRET")
    return parser


def dispatch_cli(args: argparse.Namespace) -> None:
    if args.command == "demo":
        demo()
    elif args.command == "assurance-demo":
        assurance_demo()
    elif args.command == "refinement-demo":
        refinement_demo()
    elif args.command == "document-demo":
        document_demo()
    elif args.command == "certification-demo":
        certification_demo()
    elif args.command == "retrieval-certification-demo":
        retrieval_certification_demo()
    elif args.command == "llm-status":
        llm_status_cli()
    elif args.command == "llm-translate":
        llm_translate_cli(
            args.policy_model,
            args.text,
            translator_count=args.translator_count,
        )
    elif args.command == "llm-verify":
        llm_verify_cli(
            args.policy_model,
            args.text,
            translator_count=args.translator_count,
            required_agreement=args.required_agreement,
            timeout_ms=args.timeout_ms,
        )
    elif args.command == "init-db":
        init_db(args.path)
    elif args.command == "bootstrap-tenant":
        bootstrap_tenant(
            args.database,
            tenant_id=args.tenant_id,
            tenant_name=args.tenant_name,
            user_id=args.user_id,
            email=args.email,
            roles=tuple(
                Role(item.strip().upper()) for item in args.roles.split(",") if item.strip()
            ),
        )
    elif args.command == "issue-token":
        issue_token(
            args.database,
            tenant_id=args.tenant_id,
            user_id=args.user_id,
            secret=args.secret,
            issuer=args.issuer,
            ttl_seconds=args.ttl_seconds,
        )
    elif args.command == "generate-corpus":
        generate_local_corpus(
            args.path,
            seed=args.seed,
            shard_size=args.shard_size,
            overwrite=args.overwrite,
        )
    elif args.command == "verify-corpus":
        verify_local_corpus(args.path, validate_records=not args.hashes_only)
    elif args.command == "run-corpus-regression":
        run_local_corpus_regression(
            args.path,
            limit=args.limit,
            timeout_ms=args.timeout_ms,
        )
    elif args.command == "generate-skill-corpus":
        generate_skill_corpus_cli(args.path)
    elif args.command == "verify-skill-corpus":
        verify_skill_corpus_cli(args.path, validate_records=not args.hashes_only)
    elif args.command == "run-skill-corpus-regression":
        run_skill_corpus_regression_cli(args.path, limit=args.limit)
    elif args.command == "generate-pilot-benchmark":
        generate_local_pilot(
            args.corpus_root,
            args.manifest_path,
            single_per_domain_finding=args.single_per_domain_finding,
            multi_per_domain=args.multi_per_domain,
            overwrite=args.overwrite,
        )
    elif args.command == "run-pilot-benchmark":
        run_local_pilot(
            args.corpus_root,
            args.manifest_path,
            limit=args.limit,
            timeout_ms=args.timeout_ms,
            high_assurance=args.high_assurance,
        )
    elif args.command == "generate-benchmark-fixture":
        generate_benchmark_fixture(
            args.corpus_root,
            args.output_root,
            case_count=args.case_count,
            seed=args.seed,
            overwrite=args.overwrite,
        )
    elif args.command == "verify-benchmark-package":
        verify_benchmark_package(
            args.benchmark_root,
            corpus_root=args.corpus_root,
            leakage_threshold=args.leakage_threshold,
        )
    elif args.command == "run-live-certification-replay":
        run_live_certification_replay(
            args.corpus_root,
            args.benchmark_root,
            run_id=args.run_id,
            split=BenchmarkSplit(args.split),
            limit=args.limit,
            repetitions=args.repetitions,
            timeout_ms=args.timeout_ms,
            output_path=args.output,
        )
    elif args.command == "create-annotation-project":
        create_annotation_project_cli(
            args.database,
            args.benchmark_root,
            args.corpus_root,
            name=args.name,
            created_by=args.created_by,
            required_annotations=args.required_annotations,
            activate=args.activate,
        )
    elif args.command == "set-annotation-project-status":
        set_annotation_project_status_cli(
            args.database,
            args.project_id,
            status=AnnotationProjectStatus(args.status),
            actor=args.actor,
        )
    elif args.command == "export-annotation-project":
        export_annotation_project_cli(
            args.database, args.project_id, args.output_root, overwrite=args.overwrite
        )
    elif args.command == "compare-certification-runs":
        compare_certification_runs_cli(args.baseline, args.candidate, output_path=args.output)
    elif args.command == "sign-release-attestation":
        sign_release_attestation_cli(
            args.certification,
            project_id=args.project_id,
            benchmark_hash=args.benchmark_hash,
            issued_by=args.issued_by,
            claims=tuple(args.claim),
            secret_env=args.secret_env,
            output_path=args.output,
        )
    elif args.command == "verify-release-attestation":
        verify_release_attestation_cli(args.attestation, secret_env=args.secret_env)


def main(argv: Sequence[str] | None = None) -> None:
    parser = build_parser()
    dispatch_cli(parser.parse_args(argv))


if __name__ == "__main__":
    main()
