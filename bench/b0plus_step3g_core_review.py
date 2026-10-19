#!/usr/bin/env python3
"""Step 3G: artifact-bound proof-core and exhaustive source-review dossier.

Strictly read-only with respect to the frozen artifact and replay directories.
This utility does *not* release a policy answer or certify semantic fidelity.
It distinguishes Step 3F potential witnesses from replay-reported proof rules,
then binds a review to precise frozen inputs, proof and overlap evidence.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from bench.b0plus_step3e_audit import _sha256, last_field, verify_snapshot
from bench.b0plus_step3f_rule_witness import audit as witness_audit, source_from_car_prompt

REVIEW_LABELS = frozenset(("supported", "unsupported", "uncertain"))
FRAGMENT_LABELS = frozenset(("non_defeating", "potential_defeater", "uncertain"))
REVIEW_FIELDS = ("question_identity", "scenario_grounding", "core_rule_fidelity", "governing_scope_completeness")


def canonical_sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")).hexdigest()


def _proof_rules(log: str) -> tuple[str, ...]:
    raw = last_field(log, "Rules")
    if not raw or raw.lower() in {"none", "[]", "-"}:
        return ()
    # Reject unknown formatting rather than misidentifying a rule or proof axiom.
    ids = [x for x in re.split(r"[\s,;]+", raw.strip().strip("[]")) if x]
    if not ids or any(not re.fullmatch(r"[A-Za-z0-9_.:-]+", x) for x in ids):
        return ()
    return tuple(ids)


def _prompt_field(path: Path, field: str) -> str:
    content = path.read_text(encoding="utf-8")
    if content.count("\nINPUT:\n") != 1:
        raise ValueError(f"missing or duplicate INPUT marker: {path}")
    raw = json.loads(content.split("\nINPUT:\n", 1)[1].strip())
    value = raw.get(field) if isinstance(raw, dict) else None
    if not isinstance(value, str):
        raise ValueError(f"missing original {field} text in {path}")
    return value


def _fragment_id(record: dict[str, Any]) -> str:
    return "overlap-" + canonical_sha((record["text"], record.get("reason", "")))[:20]


def _has_consistent_unsat(finding: str, log: str) -> bool:
    checks = last_field(log, "Solver checks")
    expected = "premises_and_conclusion=unsat" if finding == "INVALID" else "premises_and_not_conclusion=unsat"
    if finding not in {"VALID", "INVALID"}:
        return False
    if expected in checks:
        return True
    # Different verification versions write their checks under different keys.
    # If absent or unfamiliar, fail closed; the log is not a certificate.
    return False


def _matches_replay_rule_listing(log: str, rule: dict[str, Any]) -> bool:
    """Match a complete rendered rule, not just an ordinal rule ID.

    The original replay prints rule ID, name, guard, exceptions and assertion
    in one uninterrupted section.  The SOURCE span identifier differs across
    audit recomposition, so only that last line is excluded.  Missing or
    ambiguous rule listings fail closed; a hash/ID match alone is insufficient.
    """
    rendered = rule.get("replay_rendered_rule")
    rid = rule.get("rule_id")
    if not isinstance(rendered, str) or not rendered.startswith(f"RULE {rid} "):
        return False
    if "\nWHEN " not in rendered or "\nASSERT " not in rendered:
        return False
    return log.count(f"  [{rid}] {rendered}\nSOURCE ") == 1


def make_dossier(root: Path, row: dict[str, Any]) -> dict[str, Any]:
    item, mode = row["item"], row["mode"]
    frozen = root / "frozen" / item
    log_path = root / "runs" / mode / "logs" / f"{item}.txt"
    log = log_path.read_text(encoding="utf-8", errors="replace")
    raw_core = _proof_rules(log)
    candidate_by_id = {r["rule_id"]: r for r in row["witness_rules"]}
    used = [candidate_by_id[cid] for cid in raw_core if cid in candidate_by_id]
    unknown = [cid for cid in raw_core if cid not in candidate_by_id]
    source = source_from_car_prompt(frozen / "formalize_car.prompt.txt")
    source_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()
    question_text = _prompt_field(frozen / "question.prompt.txt", "question")
    scenario_text = _prompt_field(frozen / "scenario.prompt.txt", "scenario")
    fragments = [{**f, "fragment_id": _fragment_id(f)} for f in row["overlapping_unsupported_fragments"]]
    fragment_ids = [f["fragment_id"] for f in fragments]
    def _anchored(r: dict[str, Any]) -> bool:
        offsets = r.get("source_offsets")
        return (r.get("quote_verified") is True and isinstance(offsets, dict)
                and isinstance(offsets.get("start"), int) and isinstance(offsets.get("end"), int)
                and source[offsets["start"]:offsets["end"]] == r["source_quote"])
    all_witnesses_source_verified = bool(used) and all(_anchored(r) for r in used)
    all_core_rules_match_replay = bool(used) and all(
        _matches_replay_rule_listing(log, r) for r in used
    )
    matched = row["runtime_matched"] is True
    overlap_complete = not row["missing_or_unresolved_source_overlap"] and all(
        f["source_verified"] and isinstance(f.get("source_offsets"), dict)
        and source[f["source_offsets"]["start"]:f["source_offsets"]["end"]] == f["text"]
        for f in fragments)
    expected = _has_consistent_unsat(row["finding"], log)
    # The replay records a sufficient rule ID set but does not prove source-level
    # fidelity. No reviewed outcome can bypass an unknown or missing rule ID.
    trace_consistent = bool(matched and raw_core and not unknown and all_witnesses_source_verified
                            and all_core_rules_match_replay
                            and overlap_complete and expected and row["score"] == "ABSTAIN"
                            and "policy_overlap" in row["gate_reasons"].split(","))
    evidence = {
        "item": item, "mode": mode, "score": row["score"], "finding": row["finding"],
        "gate_reasons": row["gate_reasons"], "query_symbols": row["query_symbols"],
        "source_sha256": source_hash, "question_text": question_text, "scenario_text": scenario_text,
        "frozen_sha256": {name: _sha256(frozen / name) for name in
                           ("formalize_car.json", "formalize_car.prompt.txt", "scenario.json", "question.json")},
        "replay_log_sha256": _sha256(log_path),
        "replay_core_rule_ids": list(raw_core), "core_witnesses": used,
        "unresolved_core_rule_ids": unknown, "overlapping_fragments": fragments,
        "trace_consistent": trace_consistent, "solver_trace_unsat_check": expected,
        "core_rules_match_replay_listing": all_core_rules_match_replay,
        "effective_car_preprocessing": row.get("effective_car_preprocessing"),
        "all_review_fragments_source_verified": overlap_complete,
    }
    evidence["evidence_sha256"] = canonical_sha(evidence)
    return evidence


def blank_review(dossier: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "0.1", "item": dossier["item"], "mode": dossier["mode"],
        "evidence_sha256": dossier["evidence_sha256"],
        "checks": {name: {"verdict": "uncertain", "evidence": "", "reason": ""}
                   for name in REVIEW_FIELDS},
        "fragments": [{"fragment_id": f["fragment_id"], "verdict": "uncertain",
                       "evidence": "", "reason": ""} for f in dossier["overlapping_fragments"]],
    }


def assess_review(dossier: dict[str, Any], payload: Any, original_source: str) -> dict[str, Any]:
    """Strict freshness and exhaustive-review checks; never source-certifies automatically."""
    base = {"item": dossier["item"], "mode": dossier["mode"],
            "evidence_sha256": dossier["evidence_sha256"],
            "review_valid": False, "reviewed_candidate": False,
            "release_certified": False, "reason": "unreviewed"}
    if not isinstance(payload, dict) or payload.get("schema_version") != "0.1":
        return {**base, "reason": "missing_or_bad_schema"}
    if any(payload.get(x) != dossier[x] for x in ("item", "mode", "evidence_sha256")):
        return {**base, "reason": "stale_or_wrong_evidence"}
    checks = payload.get("checks")
    if not isinstance(checks, dict) or set(checks) != set(REVIEW_FIELDS):
        return {**base, "reason": "missing_or_extra_review_checks"}
    if not isinstance(payload.get("fragments"), list):
        return {**base, "reason": "missing_review_fragments"}
    expected_ids = [f["fragment_id"] for f in dossier["overlapping_fragments"]]
    received = payload["fragments"]
    if len(received) != len(expected_ids) or set(expected_ids) != {f.get("fragment_id") for f in received if isinstance(f, dict)}:
        return {**base, "reason": "missing_extra_or_duplicate_fragment_review"}
    source_checks_ok = True
    all_supported = True
    contexts = {
        "question_identity": dossier["question_text"],
        "scenario_grounding": dossier["scenario_text"],
        "core_rule_fidelity": original_source,
        "governing_scope_completeness": original_source,
    }
    for name in REVIEW_FIELDS:
        obj = checks[name]
        if not isinstance(obj, dict) or obj.get("verdict") not in REVIEW_LABELS:
            return {**base, "reason": f"malformed_check_{name}"}
        evidence, reason = obj.get("evidence"), obj.get("reason")
        if not isinstance(evidence, str) or not isinstance(reason, str):
            return {**base, "reason": f"malformed_check_text_{name}"}
        if obj["verdict"] == "supported":
            if not evidence.strip() or evidence not in contexts[name] or not reason.strip():
                source_checks_ok = False
        else:
            all_supported = False
    by_id = {f["fragment_id"]: f for f in dossier["overlapping_fragments"]}
    for frag in received:
        fid = frag["fragment_id"]
        if frag.get("verdict") not in FRAGMENT_LABELS:
            return {**base, "reason": "invalid_fragment_verdict"}
        ev, rationale = frag.get("evidence"), frag.get("reason")
        if not isinstance(ev, str) or not isinstance(rationale, str):
            return {**base, "reason": "malformed_fragment_evidence"}
        if frag["verdict"] == "non_defeating":
            if not ev.strip() or ev not in by_id[fid]["text"] or not rationale.strip():
                source_checks_ok = False
        else:
            all_supported = False
        # Never accept a fragment identifier whose supporting source has moved.
        if not by_id[fid].get("source_verified"):
            source_checks_ok = False
    if not source_checks_ok:
        return {**base, "reason": "missing_or_unanchored_evidence"}
    if not dossier["trace_consistent"]:
        return {**base, "reason": "incomplete_or_unmatched_proof_trace"}
    return {**base, "review_valid": True, "reviewed_candidate": bool(all_supported),
            "reason": "complete_review_candidate_not_semantic_certificate" if all_supported else "review_retains_uncertainty"}


def _safe_dest(root: Path, target: Path) -> Path:
    dest = target.resolve()
    if dest == root / "frozen" or (root / "frozen") in dest.parents or dest == root / "runs" or (root / "runs") in dest.parents:
        raise ValueError("output must not modify frozen files or run results")
    return dest


def run(root: Path, output: Path, items: list[str], modes: list[str], review_dir: Path | None = None) -> list[dict[str, Any]]:
    verify_snapshot(root)
    rows = witness_audit(root, items, modes)
    dossiers = [make_dossier(root, row) for row in rows]
    output.mkdir(parents=True, exist_ok=True)
    (output / "core_dossiers.json").write_text(json.dumps(dossiers, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    template_dir = output / "review_templates"
    template_dir.mkdir(exist_ok=True)
    assessments = []
    for dossier in dossiers:
        item, mode = dossier["item"], dossier["mode"]
        name = f"{item}__{mode}.json"
        (template_dir / name).write_text(json.dumps(blank_review(dossier), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        review_path = review_dir / name if review_dir is not None else None
        if review_path is not None and review_path.exists():
            original_source = source_from_car_prompt(root / "frozen" / item / "formalize_car.prompt.txt")
            assessment = assess_review(dossier, json.loads(review_path.read_text(encoding="utf-8")), original_source)
        else:
            assessment = {"item": item, "mode": mode, "evidence_sha256": dossier["evidence_sha256"],
                          "review_valid": False, "reviewed_candidate": False,
                          "release_certified": False, "reason": "unreviewed"}
        assessments.append({**assessment, "trace_consistent": dossier["trace_consistent"],
                            "core_ids": ",".join(dossier["replay_core_rule_ids"]),
                            "unresolved_core_ids": ",".join(dossier["unresolved_core_rule_ids"]),
                            "fragment_count": len(dossier["overlapping_fragments"])})
    (output / "review_assessments.json").write_text(json.dumps(assessments, indent=2) + "\n", encoding="utf-8")
    with (output / "review_frontier.csv").open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(assessments[0]))
        writer.writeheader(); writer.writerows(assessments)
    counts = Counter("trace_bound" if a["trace_consistent"] else "unbound" for a in assessments)
    md = ["# Step 3G — Replay-core-bound source review", "",
          "**Research-only. No automatic answer release or source-fidelity certification.**", "",
          "Frozen SHA-256 manifest validated; every review is bound to its core, source, input and log digest.", "",
          f"Reports: {len(assessments)}; trace-bound: {counts['trace_bound']}; unbound: {counts['unbound']}", "",
          "| Item | Mode | Finding core | Bound | Fragments | Review disposition |", "|---|---|---|---|---:|---|"]
    for d, a in zip(dossiers, assessments):
        md.append(f"| {d['item']} | {d['mode']} | {','.join(d['replay_core_rule_ids']) or 'missing'} | "
                  f"{d['trace_consistent']} | {len(d['overlapping_fragments'])} | {a['reason']} |")
    md += ["", "Reviewing exact quotes is necessary but insufficient to establish source completeness.",
           "An accepted review is a HUMAN-REVIEWED CANDIDATE, not a formal source-fidelity certificate.",
           "Existing policy_overlap abstentions remain unchanged.", ""]
    (output / "summary.md").write_text("\n".join(md), encoding="utf-8")
    return assessments


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--output", type=Path)
    p.add_argument("--item", action="append", default=[])
    p.add_argument("--mode", choices=("classical", "normal-case", "both"), default="both")
    p.add_argument("--reviews", type=Path, help="Optional completed review directory, no answer gates change")
    args = p.parse_args()
    root = args.root.resolve()
    output = _safe_dest(root, args.output or root / "analysis" / "step3g")
    modes = ["classical", "normal-case"] if args.mode == "both" else [args.mode]
    result = run(root, output, args.item, modes, args.reviews.resolve() if args.reviews else None)
    print(f"Step 3G: {len(result)} reports; {sum(bool(x['trace_consistent']) for x in result)} "
          f"bound traces; no releases; results in {output}")


if __name__ == "__main__":
    main()
