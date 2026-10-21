#!/usr/bin/env python3
"""JSON stdin/stdout API for the B0+ explorer. No LLM, no network."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(Path(__file__).resolve().parents[1] / "backend"),
]

from app.dsl.ast import Claim, Expr, PolicyModule  # noqa: E402
from app.policy_builder.b0plus import (  # noqa: E402
    actor_mismatch_reason,
    apply_exception_default_to_claim,
    assumption_tag,
    unattached_exception_reason,
)
from app.policy_builder.relation_rules import compose_envelope_from_atoms  # noqa: E402
from app.verifier.verification import verify_claim  # noqa: E402

from research.b0plus.historical_composer import compose_b0_collapse  # noqa: E402


def _dump_env(env: dict[str, Any]) -> dict[str, Any]:
    return {
        "rules": [
            {
                "rule_id": r.get("rule_id"),
                "name": r.get("name"),
                "assertion": r.get("assertion"),
                "guard": r.get("guard"),
                "exceptions": r.get("exceptions"),
                "source_quote": r.get("source_quote"),
                "provenance": r.get("provenance"),
            }
            for r in env.get("rules") or []
        ],
        "declarations": [
            {
                "symbol_id": d.get("symbol_id"),
                "name": d.get("name"),
                "actor": d.get("actor"),
                "exclusive": d.get("exclusive"),
                "modality": d.get("modality"),
                "kind": d.get("kind"),
            }
            for d in env.get("declarations") or []
            if d.get("kind") == "symbol"
        ],
        "unsupported": env.get("unsupported_fragments") or [],
        "ambiguities": env.get("ambiguities") or [],
    }


def _module(env: dict[str, Any]) -> PolicyModule:
    return PolicyModule(
        module_id="b0plus-live",
        declarations=env.get("declarations") or [],
        rules=env.get("rules") or [],
    )


def _expr(raw: Any) -> Expr:
    if isinstance(raw, Expr):
        return raw
    if isinstance(raw, str):
        return Expr.ref(raw)
    if isinstance(raw, list):
        parts = [_expr(x) for x in raw]
        if not parts:
            return Expr.boolean(True)
        if len(parts) == 1:
            return parts[0]
        return Expr(op="and", args=tuple(parts))
    if isinstance(raw, dict):
        return Expr.model_validate(raw)
    return Expr.boolean(True)


def _compose(atoms: list[dict], source_text: str | None) -> dict[str, Any]:
    return compose_envelope_from_atoms(
        atoms,
        proposal_id="live",
        document_id="live",
        span_id="s",
        source_text=source_text,
    )


def _audit(question: str, conclusion: Expr, module: PolicyModule, env: dict) -> str | None:
    mismatch = actor_mismatch_reason(
        question_text=question or "",
        conclusion_expr=conclusion,
        module=module,
    )
    if mismatch:
        return mismatch
    return unattached_exception_reason(
        conclusion_expr=conclusion,
        unsupported=env.get("unsupported_fragments"),
    )


def _verify_one(
    env: dict[str, Any],
    *,
    premise: Any,
    conclusion: Any,
    question: str,
    mode: str,
) -> dict[str, Any]:
    module = _module(env)
    conc = _expr(conclusion)
    prem = _expr(premise)
    abstain = _audit(question, conc, module, env)
    claim = Claim(claim_id="c", premise=prem, conclusion=conc, source_text="live")
    claim, assumed = apply_exception_default_to_claim(claim, module, mode)
    result = verify_claim(claim=claim, module=module)
    finding = result.finding.value
    committed = finding in {"VALID", "INVALID"} and not abstain
    return {
        "finding": finding,
        "abstain": abstain,
        "committed": committed,
        "assumed_absent": sorted(assumed),
        "assumptions": assumption_tag(mode, assumed),
        "mode": mode,
        "envelope": _dump_env(env),
    }


def handle(req: dict[str, Any]) -> dict[str, Any]:
    op = req.get("op") or "verify"
    if op == "fixtures":
        from b0plus_fixtures import run

        results = run()
        return {"ok": True, "passed": all(r["pass"] for r in results), "fixtures": results}
    if op == "compose":
        atoms = req.get("atoms") or []
        source_text = req.get("source_text")
        env = _compose(atoms, source_text)
        payload: dict[str, Any] = {"ok": True, "b0plus": _dump_env(env)}
        if req.get("compare_b0"):
            payload["b0"] = _dump_env(
                compose_b0_collapse(
                    atoms,
                    proposal_id="b0",
                    document_id="live",
                    span_id="s",
                    source_text=source_text,
                )
            )
        return payload
    if op != "verify":
        return {"ok": False, "error": f"unknown op {op!r}"}

    atoms = req.get("atoms") or []
    source_text = req.get("source_text")
    mode = req.get("exception_default") or "classical"
    premise = req.get("premise") if "premise" in req else True
    if premise is True:
        premise = {"op": "bool", "bool_value": True}
    conclusion = req.get("conclusion") or {"op": "bool", "bool_value": True}
    question = str(req.get("question") or "")

    env = _compose(atoms, source_text)
    result = _verify_one(
        env,
        premise=premise,
        conclusion=conclusion,
        question=question,
        mode=mode,
    )
    payload = {"ok": True, "b0plus": result}
    if req.get("compare_b0"):
        b0_env = compose_b0_collapse(
            atoms,
            proposal_id="b0",
            document_id="live",
            span_id="s",
            source_text=source_text,
        )
        payload["b0"] = _verify_one(
            b0_env,
            premise=premise,
            conclusion=conclusion,
            question=question,
            mode="classical",
        )
    return payload


def main() -> None:
    raw = sys.stdin.read()
    try:
        req = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        json.dump({"ok": False, "error": f"invalid json: {exc}"}, sys.stdout)
        sys.exit(1)
    try:
        out = handle(req if isinstance(req, dict) else {})
    except Exception as exc:  # noqa: BLE001 — surface to the explorer
        json.dump({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, sys.stdout)
        sys.exit(1)
    json.dump(out, sys.stdout, default=str)


if __name__ == "__main__":
    main()
