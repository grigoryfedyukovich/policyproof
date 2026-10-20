#!/usr/bin/env python3
"""Step 3J: derive replay-bound *source applicability obligations*.

This is an independent, fail-closed audit, not an automatic source interpreter.
A source-backed rule and a Boolean-entailed guard do NOT prove that the
scenario's actors belong to the rule's domain, or that omitted fragments are
non-defeating.  This tool makes those missing proof obligations explicit and
binds them to frozen source, scenario, replay and Step 3I evidence hashes.

No label, gold answer, actor-name similarity or fragment classifier can certify
applicability. The runner never changes CAR, proof decisions or frozen inputs.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from bench.b0plus_step3g_core_review import canonical_sha, _safe_dest
from bench.b0plus_step3i_premise_support import run as run_step3i

# These are *risk labels*, not a claim that a fragment is non-defeating.
DOMAIN_CUES = (
    re.compile(r"\b(?:you(?:'|’)re|you are)\s+(?:also\s+|not\s+)?(?:an?\s+)?[\w\s-]{0,45}\bif\b", re.I),
    re.compile(r"\b(?:agenc(?:y|ies)|workers?|employees?|members?|applicants?)\s+(?:can\s+)?include\b", re.I),
    re.compile(r"\byou(?:'|’)re\s+(?:also\s+|not\s+)?an?\s+agency worker\b", re.I),
)
SCOPE_CUES = re.compile(r"\b(?:only if|unless|except|apart from|provided that|if|when|until|before|after|must not|cannot|don't|doesn't)\b", re.I)
QUALIFIER_CUES = re.compile(r"\b(?:usually|normally|generally|may have to|may be able|may also|might|should)\b", re.I)
EXAMPLE_CUES = re.compile(r"\b(?:for example|e\.g\.|illustrat(?:ion|ive)|action\s*\|\s*date)\b", re.I)
ACTOR_CUES = re.compile(r"\b(?:your|the|an?|their)\s+(?:agency|employer|court|authority|hirer)\b|\b(?:worker|beneficiary|applicant)\b", re.I)


class EvidenceError(ValueError):
    pass


def require_hash(obj: dict[str, Any], label: str) -> None:
    if not isinstance(obj, dict) or not isinstance(obj.get("evidence_sha256"), str):
        raise EvidenceError(f"{label}: missing evidence digest")
    rest = {k: v for k, v in obj.items() if k != "evidence_sha256"}
    if canonical_sha(rest) != obj["evidence_sha256"]:
        raise EvidenceError(f"{label}: altered or malformed evidence digest")


def risk_kinds(fragment: dict[str, Any]) -> list[str]:
    """Conservative cues; no class licenses a non-defeating claim."""
    text = fragment.get("text", "")
    if not isinstance(text, str):
        raise EvidenceError("fragment text must be a string")
    kinds: list[str] = []
    if any(regex.search(text) for regex in DOMAIN_CUES):
        kinds.append("actor_or_subject_domain_definition")
    if SCOPE_CUES.search(text):
        kinds.append("possible_scope_or_exception")
    if QUALIFIER_CUES.search(text):
        kinds.append("qualified_or_noncategorical_language")
    if EXAMPLE_CUES.search(text):
        kinds.append("potential_example_or_context")
    if not kinds:
        kinds.append("unclassified_potentially_material")
    return kinds


def _obligation_id(parent: str, kind: str, source_id: str) -> str:
    return "scope-" + canonical_sha([parent, kind, source_id])[:24]


def audit_one(dossier: dict[str, Any], support: dict[str, Any]) -> dict[str, Any]:
    require_hash(dossier, "dossier")
    require_hash(support, "Step 3I support")
    if (dossier.get("item"), dossier.get("mode")) != (support.get("item"), support.get("mode")):
        raise EvidenceError("item/mode mismatch")
    if support.get("source_evidence_sha256") != dossier["evidence_sha256"]:
        raise EvidenceError("Step 3I report not bound to dossier")
    if not dossier.get("trace_consistent") or not support.get("trace_bound"):
        raise EvidenceError("unbound replay trace")
    if support.get("status") != "scenario_supports_recorded_core":
        raise EvidenceError("source-scope analysis requires scenario-supported bound proof")
    recorded = dossier.get("replay_core_rule_ids")
    support_rules = support.get("rules")
    witnesses = dossier.get("core_witnesses")
    if not isinstance(recorded, list) or not recorded or not isinstance(support_rules, list) or not isinstance(witnesses, list):
        raise EvidenceError("missing core rule evidence")
    if recorded != [r.get("rule_id") for r in support_rules] or recorded != [r.get("rule_id") for r in witnesses]:
        raise EvidenceError("proof core differs from recorded premise support")
    if any(r.get("premise_check", {}).get("status") != "entailed" for r in support_rules):
        raise EvidenceError("not every recorded rule is premise supported")
    if dossier.get("all_review_fragments_source_verified") is not True:
        raise EvidenceError("unsupported source fragment or incomplete fragment inventory")
    fragments = dossier.get("overlapping_fragments")
    if not isinstance(fragments, list) or len({f.get("fragment_id") for f in fragments}) != len(fragments):
        raise EvidenceError("missing or duplicate fragments")
    for f in fragments:
        if not f.get("source_verified") or not isinstance(f.get("text"), str) or not f.get("text"):
            raise EvidenceError("unanchored source fragment")
    parent = support["evidence_sha256"]
    obligations: list[dict[str, Any]] = []

    def add(kind: str, source_id: str, question: str, evidence: dict[str, Any]) -> None:
        obligations.append({
            "obligation_id": _obligation_id(parent, kind, source_id),
            "kind": kind, "question": question, "source": evidence,
            "status": "unresolved", "certified": False,
        })

    # A deontic rule may apply only to a specific party even if its Boolean
    # guard is TRUE. The original participant/role link must be established.
    for witness in witnesses:
        rid = witness["rule_id"]
        quote = witness.get("source_quote")
        if not isinstance(quote, str) or not quote.strip() or not witness.get("quote_verified"):
            raise EvidenceError("missing source-anchored witness quote")
        add("core_source_scope_completeness", rid,
            "Are all source-governing conditions and exceptions for this particular rule represented?",
            {"rule_id": rid, "quote": quote, "offsets": witness.get("source_offsets")})
        if ACTOR_CUES.search(quote) or any(ACTOR_CUES.search(dossier.get(k, "")) for k in ("scenario_text", "question_text")):
            add("participant_and_actor_binding", rid,
                "Does the scenario's subject, role and beneficiary fall within this rule's actual source domain?",
                {"rule_id": rid, "quote": quote, "scenario_text": dossier.get("scenario_text"),
                 "question_text": dossier.get("question_text")})
    for f in fragments:
        kind = risk_kinds(f)
        add("unsupported_fragment_relevance", f["fragment_id"],
            "Could this original source fragment restrict, change, or defeat the selected proof outcome?",
            {"fragment_id": f["fragment_id"], "quote": f["text"],
             "offsets": f.get("source_offsets"), "risk_cues": kind})
        if "actor_or_subject_domain_definition" in kind:
            add("source_defined_domain_membership", f["fragment_id"],
                "Does the original scenario establish every prerequisite of the source definition, including any exclusion?",
                {"fragment_id": f["fragment_id"], "definition": f["text"],
                 "scenario_text": dossier.get("scenario_text"),
                 "scenario_symbols": sorted({sym for r in support_rules for sym in r.get("scenario_symbols", [])})})
    record = {
        "schema_version": "1.0", "item": dossier["item"], "mode": dossier["mode"],
        "core_ids": recorded,
        "dossier_sha256": dossier["evidence_sha256"],
        "premise_support_sha256": support["evidence_sha256"],
        "scenario_sha256": support["scenario_sha256"],
        "original_source_sha256": dossier["source_sha256"],
        "unresolved_fragments": len(fragments), "obligations": obligations,
        "source_applicability_certified": False, "release_certified": False,
        "limitations": (
            "Scope obligations use original evidence and conservative syntactic risk cues. "
            "No actor-domain implication, fragment irrelevance or source completeness "
            "is inferred automatically. Even a completed review is not a solver certificate."
        ),
    }
    record["evidence_sha256"] = canonical_sha(record)
    return record


def build(dossiers: list[dict[str, Any]], support: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(dossiers) != len(support) or not dossiers:
        raise EvidenceError("dossier/premise row count mismatch")
    keys = [(d.get("item"), d.get("mode")) for d in dossiers]
    if len(set(keys)) != len(keys):
        raise EvidenceError("duplicate item/mode")
    by_key = {(s.get("item"), s.get("mode")): s for s in support}
    if len(by_key) != len(support) or set(by_key) != set(keys):
        raise EvidenceError("missing or extra Step 3I evidence")
    return [audit_one(d, by_key[(d["item"], d["mode"])]) for d in dossiers]


def reports(dest: Path, records: list[dict[str, Any]], *, archive_only: bool = False) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "scope_obligations.json").write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    fields = ["item", "mode", "core_ids", "obligations", "actor_or_domain_obligations",
              "unresolved_fragments", "source_applicability_certified", "release_certified", "evidence_sha256"]
    with (dest / "scope_frontier.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for record in records:
            writer.writerow({"item": record["item"], "mode": record["mode"],
                             "core_ids": ",".join(record["core_ids"]),
                             "obligations": len(record["obligations"]),
                             "actor_or_domain_obligations": sum(x["kind"] in ("participant_and_actor_binding", "source_defined_domain_membership") for x in record["obligations"]),
                             "unresolved_fragments": record["unresolved_fragments"],
                             "source_applicability_certified": False, "release_certified": False,
                             "evidence_sha256": record["evidence_sha256"]})
    lines = ["# Step 3J — Source applicability obligations", "",
             "**No automatic release or source-fidelity certification.**", "",
             "These obligations are anchored to Step 3I Boolean evidence and replay proof cores.",
             "Every domain definition and unresolved fragment remains potentially material.",
             "Risk cues are not semantic proof or evidence of irrelevance.", ""]
    if archive_only:
        lines += ["**Evidence archive mode:** verified internal hashes, but did not independently", "recompute the freeze manifest or replay logs. Run with `--root` locally for that.", ""]
    lines += ["| Item | Mode | Core | Scope obligations | Domain/actor | Unresolved fragments | Release |",
              "|---|---|---|---:|---:|---:|---|"]
    for r in records:
        lines.append(f"| {r['item']} | {r['mode']} | {','.join(r['core_ids'])} | "
                     f"{len(r['obligations'])} | {sum(o['kind'] in ('participant_and_actor_binding','source_defined_domain_membership') for o in r['obligations'])} | "
                     f"{r['unresolved_fragments']} | false |")
    lines += ["", "### Interpretation", "", "- A `TRUE` antecedent says nothing about domain applicability.",
              "- Source definitions with `if` or exclusions generate explicit membership obligations.",
              "- Each omitted fragment must be addressed independently before any proposed release.",
              "- Source-fidelity review remains separate from SAT entailment, and all statuses remain unresolved.", ""]
    (dest / "scope_obligations.md").write_text("\n".join(lines), encoding="utf-8")


def load_evidence_zip(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        def load(name: str) -> Any:
            possible = [n for n in names if not n.startswith("__MACOSX/") and
                        (n == name or n.endswith("/" + name))]
            if len(possible) != 1:
                raise EvidenceError(f"expected one {name} in supplied archive")
            return json.loads(z.read(possible[0]).decode("utf-8"))
        return load("core_dossiers.json"), load("premise_support.json")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--root", type=Path, help="local experiment with frozen files and replay logs")
    mode.add_argument("--evidence-zip", type=Path, help="Step 3I reports only; validates internal digests, not frozen manifest")
    p.add_argument("--output", type=Path)
    p.add_argument("--item", action="append", default=[])
    p.add_argument("--mode", choices=("classical", "normal-case", "both"), default="both")
    args = p.parse_args()
    modes = ["classical", "normal-case"] if args.mode == "both" else [args.mode]
    if args.root:
        root = args.root.resolve()
        dest = _safe_dest(root, args.output or root / "analysis" / "step3j")
        # Recompute the complete Step 3I audit from frozen inputs and actual
        # replay logs, avoiding trust in stale intermediate JSON.
        run_step3i(root, dest, args.item, modes)
        dossiers = json.loads((dest / "core_dossiers.json").read_text(encoding="utf-8"))
        support = json.loads((dest / "premise_support.json").read_text(encoding="utf-8"))
    else:
        dossiers, support = load_evidence_zip(args.evidence_zip)
        allowed = {(i, m) for i in args.item for m in modes} if args.item else None
        dossiers = [d for d in dossiers if d.get("mode") in modes and
                    (allowed is None or (d.get("item"), d.get("mode")) in allowed)]
        support = [s for s in support if s.get("mode") in modes and
                   (allowed is None or (s.get("item"), s.get("mode")) in allowed)]
        if allowed is not None and { (d.get("item"), d.get("mode")) for d in dossiers } != allowed:
            raise EvidenceError("one or more requested item/mode pairs absent from archive")
        dest = (args.output or Path("step3j_archive_audit")).resolve()
    records = build(dossiers, support)
    reports(dest, records, archive_only=bool(args.evidence_zip))
    print(f"Step 3J: {len(records)} bound reports; "
          f"{sum(len(r['obligations']) for r in records)} unresolved source obligations; "
          f"no releases; output {dest}")


if __name__ == "__main__":
    main()
