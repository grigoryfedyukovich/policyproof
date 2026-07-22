from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.documents.normalization import normalize_document
from app.dsl.renderer import render_module
from app.evaluation.corpus import CorpusStore, SyntheticCorpusConfig, generate_corpus
from app.evaluation.corpus_runner import run_corpus_regression
from app.examples import demo_claims, park_policy
from app.policy_builder.linting import lint_module
from app.storage.sqlite import SQLiteRepository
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


def document_demo() -> None:
    text = """# Admission policy

General admission is $50.

Seniors older than 65 receive a 40% discount."""
    document = normalize_document(text, source_name="admission-policy.md")
    print(document.model_dump_json(indent=2))


def init_db(path: str) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    repository = SQLiteRepository(destination)
    repository.close()
    print(f"Initialized PolicyProof database at {destination}")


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


def main() -> None:
    parser = argparse.ArgumentParser(prog="policyproof")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("demo", help="Run the solver-backed park-policy example")
    subparsers.add_parser(
        "document-demo", help="Show deterministic document normalization and spans"
    )
    database = subparsers.add_parser("init-db", help="Create the SQLite checkpoint schema")
    database.add_argument("path")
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
    args = parser.parse_args()
    if args.command == "demo":
        demo()
    elif args.command == "document-demo":
        document_demo()
    elif args.command == "init-db":
        init_db(args.path)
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


if __name__ == "__main__":
    main()
