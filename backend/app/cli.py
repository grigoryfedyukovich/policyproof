"""Minimal local CLI for the PolicyProof research kernel.

No server, database, tenancy, or product orchestration. For experiments use
``bench/arc_bench.py``. This CLI covers offline smoke helpers only.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path


def _cmd_llm_status(_args: argparse.Namespace) -> int:
    try:
        from app.llm.config import LLMSettings
    except Exception as exc:  # pragma: no cover - import edge
        print(f"llm config unavailable: {exc}", file=sys.stderr)
        return 1
    try:
        settings = LLMSettings.from_env()
    except Exception as exc:
        print(f"LLM not configured: {exc}")
        return 1
    print(f"provider={settings.provider}")
    print("configured=true")
    return 0


def _cmd_render_module(args: argparse.Namespace) -> int:
    from app.dsl.ast import PolicyModule
    from app.dsl.renderer import render_module

    path = Path(args.module_json)
    module = PolicyModule.model_validate_json(path.read_text(encoding="utf-8"))
    print(render_module(module))
    return 0


def _cmd_verify_json(args: argparse.Namespace) -> int:
    from app.dsl.ast import Claim, PolicyModule
    from app.verifier.verification import verify_claim

    try:
        module = PolicyModule.model_validate_json(Path(args.module_json).read_text(encoding="utf-8"))
        payload = json.loads(Path(args.claim_json).read_text(encoding="utf-8"))
        claim = Claim.model_validate(payload)
    except (OSError, ValueError) as error:
        print(f"Invalid verification input: {error}", file=sys.stderr)
        return 2
    result = verify_claim(module, claim, timeout_ms=args.timeout_ms)
    print(json.dumps({"finding": result.finding.value, "result": result.model_dump(mode="json")}, indent=2, default=str))
    return 0


def _cmd_demo(_args: argparse.Namespace) -> int:
    from app.examples import demo_claims, park_policy
    from app.verifier.verification import verify_claim

    module = park_policy()
    for claim in demo_claims().values():
        result = verify_claim(module, claim)
        print(f"{claim.claim_id}: {result.finding.value}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="policyproof",
        description="PolicyProof research kernel CLI (no server/database).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("llm-status", help="Show configured LLM provider settings")
    p_render = sub.add_parser("render-module", help="Render a PolicyModule JSON as structured English")
    p_render.add_argument("module_json", type=str)

    p_verify = sub.add_parser("verify-json", help="Verify a Claim JSON against a PolicyModule JSON")
    p_verify.add_argument("module_json", type=str)
    p_verify.add_argument("claim_json", type=str)
    p_verify.add_argument("--timeout-ms", type=int, default=3000)

    sub.add_parser("demo", help="Run deterministic park-policy kernel smoke checks")
    return parser


def dispatch_cli(args: argparse.Namespace) -> int:
    if args.command == "llm-status":
        return _cmd_llm_status(args)
    if args.command == "render-module":
        return _cmd_render_module(args)
    if args.command == "verify-json":
        return _cmd_verify_json(args)
    if args.command == "demo":
        return _cmd_demo(args)
    print(f"unknown command: {args.command}", file=sys.stderr)
    return 2


def main(argv: Sequence[str] | None = None) -> None:
    parser = build_parser()
    raise SystemExit(dispatch_cli(parser.parse_args(argv)))


if __name__ == "__main__":
    main()
