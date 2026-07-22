from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.documents.structure import parse_text_source
from app.dsl.hashes import module_semantic_hash
from app.dsl.renderer import render_module
from app.evaluation.certification import (
    CertificationReplayCase,
    run_translation_certification_replay,
)
from app.evaluation.corpus import CorpusStore, SyntheticCorpusConfig, generate_corpus
from app.evaluation.corpus_runner import run_corpus_regression
from app.evaluation.pilot import generate_pilot_manifest, run_pilot_benchmark
from app.examples import demo_claims, park_policy
from app.llm.provider import FixtureStructuredOutputProvider
from app.llm.schemas import AnswerRevisionEnvelope, TranslationEnvelope
from app.llm.services import AnswerRevisionService, ClaimTranslationService
from app.policy_builder.linting import lint_module
from app.security.auth import AuthSettings, Role, TokenService
from app.storage.factory import create_repository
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


def main() -> None:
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
    args = parser.parse_args()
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


if __name__ == "__main__":
    main()
