from __future__ import annotations

import argparse
import json

from app.dsl.renderer import render_module
from app.examples import demo_claims, park_policy
from app.policy_builder.linting import lint_module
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


def main() -> None:
    parser = argparse.ArgumentParser(prog="policyproof")
    parser.add_argument("command", choices=["demo"])
    args = parser.parse_args()
    if args.command == "demo":
        demo()


if __name__ == "__main__":
    main()
