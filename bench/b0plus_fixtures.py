#!/usr/bin/env python3
"""Hand-written B0+ mechanism fixtures. No LLM. Writes JSON for the explorer."""

from __future__ import annotations

import json
import sys
from pathlib import Path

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
from app.policy_builder.relation_rules import (  # noqa: E402
    compose_envelope_from_atoms,
    default_condition_id,
)
from app.verifier.verification import verify_claim  # noqa: E402

from research.b0plus.historical_composer import compose_b0_collapse  # noqa: E402


def cid(label: str) -> str:
    return default_condition_id(label)


def _env(atoms, source_text=None):
    return compose_envelope_from_atoms(
        atoms,
        proposal_id="fixture",
        document_id="fixture",
        span_id="s",
        source_text=source_text,
    )


def _module(env):
    return PolicyModule(module_id="fixture", declarations=env["declarations"], rules=env["rules"])


def _verify(module, premise, conclusion, mode="classical"):
    claim = Claim(claim_id="c", premise=premise, conclusion=conclusion, source_text="fixture")
    claim, assumed = apply_exception_default_to_claim(claim, module, mode)
    result = verify_claim(claim=claim, module=module)
    return {
        "finding": result.finding.value,
        "assumed_absent": sorted(assumed),
        "assumptions": assumption_tag(mode, assumed),
        "mode": mode,
    }


def _dump_env(env):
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
            for r in env["rules"]
        ],
        "declarations": [
            {"symbol_id": d.get("symbol_id"), "name": d.get("name"), "actor": d.get("actor")}
            for d in env["declarations"]
            if d.get("kind") == "symbol" and d.get("modality")
        ],
        "unsupported": env.get("unsupported_fragments") or [],
        "ambiguities": env.get("ambiguities") or [],
    }


def run() -> list[dict]:
    out: list[dict] = []

    # M1 actor
    policy = "Only the Court can hand over management."
    atoms = [
        {
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {
                "label": "hand over management",
                "modality": "may",
                "actor": "court",
                "exclusive": True,
            },
            "relation": "enables",
            "source_quote": policy,
        }
    ]
    env = _env(atoms, policy)
    module = _module(env)
    conclusion = Expr.ref("may_court_hand_over_management")
    mismatch = actor_mismatch_reason(
        question_text="can I hand over management?",
        conclusion_expr=conclusion,
        module=module,
    )
    b0 = compose_b0_collapse(atoms, proposal_id="b0", document_id="fixture", span_id="s")
    out.append(
        {
            "id": "m1-actor",
            "mechanism": "M1 actor collapse",
            "protection": "P1 typed actor/role",
            "policy": policy,
            "scenario": "Applicant asks: can I hand over management?",
            "expected": "not a committed yes (actor_mismatch or no sink)",
            "observed": mismatch or "no actor_mismatch",
            "pass": bool(mismatch and "actor_mismatch" in mismatch),
            "envelope": _dump_env(env),
            "b0_envelope": _dump_env(b0),
            "notes": "v1 records exclusive=true as a diagnostic; it does not emit negative rules for other actors.",
        }
    )

    # M2 conjunction
    policy = "You can claim if you are over 18 and a UK resident."
    atoms = [
        {
            "conditions": [
                {"label": "over 18", "polarity": "positive"},
                {"label": "UK resident", "polarity": "positive"},
            ],
            "condition_logic": "all",
            "action": {"label": "claim", "modality": "may"},
            "relation": "enables",
            "source_quote": policy,
        }
    ]
    env = _env(atoms, policy)
    module = _module(env)
    over, uk = cid("over 18"), cid("UK resident")
    one = _verify(module, Expr.ref(over), Expr.ref("may_claim"))
    both = _verify(
        module,
        Expr(op="and", args=(Expr.ref(over), Expr.ref(uk))),
        Expr.ref("may_claim"),
    )
    b0 = compose_b0_collapse(atoms, proposal_id="b0", document_id="fixture", span_id="s")
    b0_one = _verify(_module(b0), Expr.ref(over), Expr.ref("may_claim"))
    out.append(
        {
            "id": "m2-conjunction",
            "mechanism": "M2 conjunction collapse",
            "protection": "P2 guarded eligibility",
            "policy": policy,
            "scenario": "Applicant is over 18 only.",
            "expected": "not VALID (one conjunct is not enough)",
            "observed": f"over-18 only → {one['finding']}; both → {both['finding']}",
            "pass": one["finding"] != "VALID" and both["finding"] == "VALID",
            "envelope": _dump_env(env),
            "b0_envelope": _dump_env(b0),
            "runs": {"one_conjunct": one, "both_conjuncts": both, "b0_one_conjunct": b0_one},
            "notes": f"B0 on the same atoms with one conjunct → {b0_one['finding']} (OR collapse).",
        }
    )

    # M3 exception
    policy = "You can claim if B. You cannot claim if C."
    atoms = [
        {
            "condition": {"label": "B", "polarity": "positive"},
            "action": {"label": "claim", "modality": "may"},
            "relation": "enables",
            "source_quote": "You can claim if B.",
        },
        {
            "condition": {"label": "C", "polarity": "positive"},
            "relation": "exception",
            "overrides": 0,
            "source_quote": "You cannot claim if C.",
        },
    ]
    env = _env(atoms, policy)
    module = _module(env)
    b_id, c_id = cid("B"), cid("C")
    bc = _verify(
        module, Expr(op="and", args=(Expr.ref(b_id), Expr.ref(c_id))), Expr.ref("may_claim")
    )
    b_classical = _verify(module, Expr.ref(b_id), Expr.ref("may_claim"), "classical")
    b_normal = _verify(module, Expr.ref(b_id), Expr.ref("may_claim"), "normal-case")
    b0 = compose_b0_collapse(atoms, proposal_id="b0", document_id="fixture", span_id="s")
    b0_bc = _verify(
        _module(b0), Expr(op="and", args=(Expr.ref(b_id), Expr.ref(c_id))), Expr.ref("may_claim")
    )
    out.append(
        {
            "id": "m3-exception",
            "mechanism": "M3 exception becomes an alternative",
            "protection": "P3 explicit exception attachment",
            "policy": policy,
            "scenario": "B and C both hold; then B only under classical vs normal-case.",
            "expected": "B∧C not VALID; classical B-only not VALID; normal-case B-only VALID with assumed_absent={C}",
            "observed": (
                f"B∧C → {bc['finding']}; classical B → {b_classical['finding']}; "
                f"normal-case B → {b_normal['finding']} ({b_normal['assumptions']})"
            ),
            "pass": (
                bc["finding"] != "VALID"
                and b_classical["finding"] != "VALID"
                and b_normal["finding"] == "VALID"
                and b_normal["assumed_absent"] == [c_id]
            ),
            "envelope": _dump_env(env),
            "b0_envelope": _dump_env(b0),
            "runs": {
                "b_and_c": bc,
                "classical": b_classical,
                "normal_case": b_normal,
                "b0_b_and_c": b0_bc,
            },
            "notes": f"B0 on B∧C → {b0_bc['finding']} (exception never defeats the grant).",
        }
    )

    # M4 scope
    policy = "Claim AIA on any equipment apart from cars."
    atoms = [
        {
            "condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "claim AIA on any equipment apart from cars", "modality": "may"},
            "relation": "enables",
            "source_quote": policy,
        }
    ]
    env = _env(atoms, policy)
    b0 = compose_b0_collapse(atoms, proposal_id="b0", document_id="fixture", span_id="s")
    out.append(
        {
            "id": "m4-scope",
            "mechanism": "M4 scope swallowed into the label",
            "protection": "P5 scope-swallow guard",
            "policy": policy,
            "scenario": "any",
            "expected": "label rejected into unsupported; no unconditional rule",
            "observed": (
                f"{len(env['rules'])} rules, {len(env['unsupported_fragments'])} unsupported"
            ),
            "pass": env["rules"] == [] and bool(env["unsupported_fragments"]),
            "envelope": _dump_env(env),
            "b0_envelope": _dump_env(b0),
            "notes": f"B0 accepts the label and emits {len(b0['rules'])} unconditional rule(s).",
        }
    )

    # M3 unattached
    policy = "Late applications are an exception, but the main grant is in another document."
    atoms = [
        {
            "condition": {"label": "late application", "polarity": "positive"},
            "action": {"label": "claim", "modality": "may"},
            "relation": "exception",
            "source_quote": "Late applications cannot claim.",
        }
    ]
    env = _env(atoms, policy)
    reason = unattached_exception_reason(
        conclusion_expr=Expr.ref("may_claim"),
        unsupported=env["unsupported_fragments"],
    )
    out.append(
        {
            "id": "m3-unattached",
            "mechanism": "M3 unattached exception",
            "protection": "P3 taint + item-local abstention",
            "policy": policy,
            "scenario": "queried action is claim",
            "expected": "abstain on the queried action with unattached_exception",
            "observed": reason or "no taint",
            "pass": bool(reason and "unattached_exception" in reason),
            "envelope": _dump_env(env),
            "b0_envelope": _dump_env(
                compose_b0_collapse(atoms, proposal_id="b0", document_id="fixture", span_id="s")
            ),
        }
    )

    return out


def main() -> None:
    results = run()
    payload = {
        "title": "PolicyProof B0+ mechanism fixtures",
        "hypothesis": (
            "A small, expressive representation with a few structural soundness "
            "constraints can outperform a heavily gated refinement pipeline."
        ),
        "passed": all(r["pass"] for r in results),
        "fixtures": results,
    }
    text = json.dumps(payload, indent=2)
    targets = [
        Path(__file__).resolve().parents[1] / "docs" / "b0plus_fixture_results.json",
    ]

    for path in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {path}")
    print(f"passed={payload['passed']} n={len(results)}")
    if not payload["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
