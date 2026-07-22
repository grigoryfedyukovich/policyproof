from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.documents.normalization import normalize_document
from app.dsl.renderer import render_module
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


def main() -> None:
    parser = argparse.ArgumentParser(prog="policyproof")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("demo", help="Run the solver-backed park-policy example")
    subparsers.add_parser(
        "document-demo", help="Show deterministic document normalization and spans"
    )
    database = subparsers.add_parser("init-db", help="Create the SQLite checkpoint schema")
    database.add_argument("path")
    args = parser.parse_args()
    if args.command == "demo":
        demo()
    elif args.command == "document-demo":
        document_demo()
    elif args.command == "init-db":
        init_db(args.path)


if __name__ == "__main__":
    main()
