#!/usr/bin/env python3
"""Fixed-input, counterfactual diagnostic for dev-136's replay-bound conditional core.

All cases are hypothetical Boolean experiments; no cases are fed back into
PolicyProof, no frozen file changes, no source/applicability certifications.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from bench.b0plus_step3f_rule_witness import source_from_car_prompt
from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3i_premise_support import antecedent_for_rule, entails_boolean, refs
from scripts.run_step3r_verified import verify_evidence

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "evidence" / "step3s"
DOSSIER_ZIP = ROOT / "evidence" / "step3r" / "step3j-results.zip"

TRADING_ALIAS = "has_started_trading_after_incorporation"
DORMANT = "has_company_had_dormant_and_trading_periods"
TRADING_CORE = "has_company_began_trading_after_incorporation"
LATE_REG = "has_did_not_register_for_corporation_tax_before_accounting_reference_date"
BASE_SYMBOLS = {TRADING_ALIAS, DORMANT, TRADING_CORE, LATE_REG}


def reject(msg: str) -> None:
    raise ValueError(msg)


def load_verified() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    import zipfile

    verify_evidence()  # Guarantees the upstream dossier archive bytes have not changed.
    manifest = json.loads((SNAPSHOT / "MANIFEST.json").read_text(encoding="utf8"))
    expected_names = {
        "formalize_car.json",
        "formalize_car.prompt.txt",
        "scenario.json",
        "question.json",
    }
    if (
        manifest.get("format") != "step3s-branch-challenge-v1"
        or manifest.get("item") != "dev-136"
        or manifest.get("source_certified") is not False
        or manifest.get("release_certified") is not False
        or set(manifest.get("snapshot", {})) != expected_names
    ):
        reject("Malformed or incomplete Step 3S frozen-evidence manifest")
    frozen = {}
    for name in sorted(expected_names):
        path = SNAPSHOT / name
        if not path.is_file():
            reject(f"Missing bundled frozen evidence: {name}")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest["snapshot"][name]:
            reject(f"Step 3S frozen evidence hash mismatch: {name}")
        frozen[name] = raw
    with zipfile.ZipFile(DOSSIER_ZIP) as z:
        data = json.loads(z.read("step3j/core_dossiers.json"))
    pair = [d for d in data if d.get("item") == "dev-136"]
    if len(pair) != 2 or {d["mode"] for d in pair} != {"classical", "normal-case"}:
        reject("Missing or duplicate dev-136 proof-core dossiers")
    source = source_from_car_prompt(SNAPSHOT / "formalize_car.prompt.txt")
    source_hash = hashlib.sha256(source.encode("utf8")).hexdigest()
    for d in pair:
        if (
            not d.get("trace_consistent")
            or d.get("score") != "ABSTAIN"
            or d.get("finding") != "VALID"
            or d.get("release_certified") is True
            or d.get("source_sha256") != source_hash
            or d.get("frozen_sha256", {}).get("scenario.json")
            != manifest["snapshot"]["scenario.json"]
            or d.get("frozen_sha256", {}).get("formalize_car.json")
            != manifest["snapshot"]["formalize_car.json"]
            or d.get("frozen_sha256", {}).get("formalize_car.prompt.txt")
            != manifest["snapshot"]["formalize_car.prompt.txt"]
            or d.get("frozen_sha256", {}).get("question.json")
            != manifest["snapshot"]["question.json"]
        ):
            reject("Stale/unbound dossier or frozen-input digest mismatch")
        witnesses = d.get("core_witnesses", [])
        if len(witnesses) != 1 or witnesses[0].get("rule_id") != "r-007":
            reject("The selected replay core has changed; revalidate rather than silently adapt")
        if witnesses[0]["source_quote"] not in source:
            reject("Replay-bound core quote is not in the original source")
    if canonical_sha(pair[0]["core_witnesses"][0]) != canonical_sha(pair[1]["core_witnesses"][0]):
        reject("Cross-mode core witnesses disagree")
    frozen_car = json.loads(frozen["formalize_car.json"])
    quote = pair[0]["core_witnesses"][0]["source_quote"]
    if sum(atom.get("source_quote") == quote for atom in frozen_car["atoms"]) != 1:
        reject("CAR did not contain exactly one copy of replay-bound clause")
    return json.loads(frozen["scenario.json"]), pair[0]["core_witnesses"][0], pair


def atom(symbol: str, positive: bool = True) -> dict[str, Any]:
    ref = {"op": "ref", "symbol_id": symbol}
    return ref if positive else {"op": "not", "arg": ref}


def case_premise(symbols: set[str], *, negative: set[str] = frozenset()) -> dict[str, Any]:
    if set(negative) - set(symbols):
        reject("Negative symbols must be declared as present")
    return {
        "op": "and",
        "args": [atom(symbol, symbol not in negative) for symbol in sorted(symbols)],
    }


def analyze() -> dict[str, Any]:
    scenario, witness, dossiers = load_verified()
    original = scenario.get("premise", {})
    if (
        original.get("op") != "and"
        or len(original.get("args", [])) != 4
        or any(clause.get("op") != "ref" for clause in original.get("args", []))
        or refs(original) != BASE_SYMBOLS
    ):
        reject("Frozen scenario premise no longer matches the explicitly bounded test")
    enabling = antecedent_for_rule(witness)
    if refs(enabling) != {LATE_REG, TRADING_CORE}:
        reject("Bound core condition changed; refuse stale counterfactuals")
    cases = [
        ("original_frozen_scenario", "unchanged frozen encoded premise", original, "entailed"),
        (
            "registration_timing_unstated",
            "remove late-registration evidence",
            case_premise(BASE_SYMBOLS - {LATE_REG}),
            "not_entailed",
        ),
        (
            "registered_before_reference_date",
            "explicitly negate late registration",
            case_premise(BASE_SYMBOLS, negative={LATE_REG}),
            "not_entailed",
        ),
        (
            "no_dormant_period",
            "explicitly negate separately encoded dormant-period fact",
            case_premise(BASE_SYMBOLS, negative={DORMANT}),
            "entailed",
        ),
        (
            "trading_core_fact_negated",
            "negate the core-specific trading fact while retaining its distinct alias",
            case_premise(BASE_SYMBOLS, negative={TRADING_CORE}),
            "not_entailed",
        ),
    ]
    results = []
    for key, explanation, premise, expected in cases:
        check = entails_boolean(premise, enabling)
        if check["status"] != expected:
            reject(f"Unexpected counterfactual evaluation for {key}: {check['status']}")
        results.append(
            {
                "case_id": key,
                "change": explanation,
                "hypothetical_premise": premise,
                "status": check["status"],
                "countermodel": check.get("countermodel"),
                "source_fidelity_certified": False,
                "release_certified": False,
            }
        )
    result = {
        "schema_version": "step3s-counterfactual-v1",
        "item": "dev-136",
        "modes": ["classical", "normal-case"],
        "replay_rule_id": witness["rule_id"],
        "source_quote": witness["source_quote"],
        "rule_activation_condition": enabling,
        "frozen_hashes": dossiers[0]["frozen_sha256"],
        "cases": results,
        "observations": {
            "dormant_period_symbol_not_required_by_selected_rule": DORMANT not in refs(enabling),
            "trading_alias_not_equated_by_this_boolean_audit": TRADING_ALIAS not in refs(enabling),
            "source_defect_proved": False,
        },
        "limitations": (
            "Counterfactual premises are synthetic and may be semantically unrealizable. "
            "An entailed rule is a Boolean activation finding only; failure to entail a rule "
            "does not prove the opposite filing obligation. No source completeness, legal "
            "eligibility, source-level contradiction, or answer release is established."
        ),
        "source_fidelity_certified": False,
        "source_applicability_certified": False,
        "release_certified": False,
    }
    result["evidence_sha256"] = canonical_sha(result)
    return result


def render_report(result: dict[str, Any]) -> str:
    lines = [
        "# Frozen `dev-136` conditional-branch challenge",
        "",
        "**Encoded Boolean sensitivity only — not a source-fidelity certificate.**",
        "",
        "Original rule: `r-007`. Question asks whether two returns are obligatory",
        "for the dormant and trading periods. The rule has a two-literal antecedent:",
        "`has_company_began_trading_after_incorporation` and",
        "`has_did_not_register_for_corporation_tax_before_accounting_reference_date`.",
        "",
        "| Encoded scenario | Core antecedent entailed? |",
        "|---|---|",
    ]
    for case in result["cases"]:
        lines.append(f"| `{case['case_id']}` | `{case['status']}` |")
    lines += [
        "",
        "**Diagnostic observations:**",
        "",
        "- The frozen scenario entails the recorded antecedent.",
        "- Removing or negating late-registration evidence stops entailment.",
        "- Negating the *separately encoded* dormant/trading-period fact does not stop entailment.",
        "- The two trading-after-incorporation symbol names are not connected by this audit.",
        "",
        "**Interpretation:** The dormant-period condition may be an omitted qualifier,",
        "or it may follow from some additional source-grounded semantic rule. The",
        "synthetic variant is not evidence that this actual user was not dormant.",
        "Do not patch the CAR simply by appending a guard based on this probe.",
        "",
        "**No answers or release gates were changed.** No new full-corpus run.",
        "",
    ]
    return "\n".join(lines)
