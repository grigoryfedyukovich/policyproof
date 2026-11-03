#!/usr/bin/env python3
"""Summarize ordinary benchmark outcomes while retaining review diagnostics.

This is a compatible restoration from the surviving callers, tests and log
formats. It does not claim byte identity with the missing historical utility.
Only an ordinary verdict line can complete a log. A preview, solver finding,
or failed subprocess cannot contribute a committed score. When available,
``process_outcomes.json`` supplies authoritative subprocess return codes;
older logs without that sidecar retain an explicitly unknown return code.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass, fields
from pathlib import Path

VERDICT = re.compile(
    r"^[ \t]*(PASS_HEURISTIC|PASS|FAIL|DEFERRED)[ \t]+verdict:[ \t]*"
    r"([^\r\n]+?)[ \t]+—[ \t]+item[ \t]+(\S+)[ \t]*$",
    re.MULTILINE,
)
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_BINARY = frozenset({"TP", "TN", "FP", "FN"})
_SCORES = _BINARY | {"ABSTAIN", "MISMATCH", "UNSCORED"}


@dataclass
class LogRow:
    filename: str = ""
    item: str = ""
    status: str = "incomplete"
    returncode: int | None = None
    bytes: int = 0
    verdict: str = ""
    prediction: str = ""
    gold: str = ""
    scoring_label: str = ""
    score: str = ""
    finding: str = ""
    target_status: str = ""
    solver_reached: bool = False
    assumptions: str = ""
    diagnostic_sat_target_rules: int | None = None
    diagnostic_sat_satisfied: int | None = None
    diagnostic_sat_contradicted: int | None = None
    diagnostic_sat_open_input: int | None = None
    diagnostic_sat_scenario_near_miss: int | None = None
    diagnostic_sat_policy_derived: int | None = None
    diagnostic_sat_complex: int | None = None
    diagnostic_premise_load_bearing: int | None = None
    diagnostic_premise_weak_grounding: int | None = None
    diagnostic_premise_terms_checked: int | None = None
    diagnostic_action_neighbors: int | None = None
    action_identity_candidates: int | None = None
    action_identity_triggers: str = ""
    action_identity_review_same: int | None = None
    action_identity_review_equivalent: int | None = None
    action_identity_review_family: int | None = None
    action_identity_review_constrained: int | None = None
    action_identity_review_distinct: int | None = None
    action_identity_review_uncertain: int | None = None
    action_identity_review_downgraded: int | None = None
    action_identity_effect_eligible: int | None = None
    action_identity_effect_filtered: int | None = None
    action_identity_preview_same_pairs: int | None = None
    action_identity_preview_equivalent_pairs: int | None = None
    action_identity_preview_family_pairs: int | None = None
    action_identity_preview_constrained_pairs: int | None = None
    action_identity_preview_components: int | None = None
    action_identity_preview_ref_rewrites: int | None = None
    action_identity_preview_rule_rewrites: int | None = None
    action_identity_preview_transition: str = ""
    scenario_grounding_candidates: int | None = None
    scenario_grounding_review_entailed: int | None = None
    scenario_grounding_review_contradicted: int | None = None
    scenario_grounding_review_not_stated: int | None = None
    scenario_grounding_review_uncertain: int | None = None
    scenario_grounding_review_downgraded: int | None = None
    scenario_grounding_preview_added_literals: int | None = None
    scenario_grounding_preview_conflicts: int | None = None
    scenario_grounding_preview_transition: str = ""
    scenario_grounding_commit_accepted: int | None = None
    scenario_grounding_commit_added_literals: int | None = None
    scenario_grounding_commit_changed: bool = False
    policy_materiality_candidates: int | None = None
    policy_materiality_review_affects: int | None = None
    policy_materiality_review_unrelated: int | None = None
    policy_materiality_review_missing_rule: int | None = None
    policy_materiality_review_uncertain: int | None = None
    policy_materiality_review_downgraded: int | None = None
    policy_materiality_preview_ignored: int | None = None
    policy_materiality_preview_remaining: int | None = None
    policy_materiality_preview_missing_rule: int | None = None
    policy_materiality_preview_gate_released: bool | None = None
    policy_materiality_preview_verdict: str = ""
    proof_trust_target_candidates: int | None = None
    proof_trust_core_rule_candidates: int | None = None
    proof_trust_risk_reasons: int | None = None
    proof_trust_target_verdict: str = ""
    proof_trust_core_faithful: int | None = None
    proof_trust_core_unfaithful: int | None = None
    proof_trust_core_uncertain: int | None = None
    proof_trust_downgraded: int | None = None
    proof_trust_trusted: bool | None = None
    proof_trust_release_allowed: bool | None = None
    proof_trust_preview_verdict: str = ""
    proof_provenance_core_rules: int | None = None
    proof_provenance_mapped: int | None = None
    proof_provenance_trusted_rules: int | None = None
    proof_provenance_failures: int | None = None
    proof_provenance_trusted: bool | None = None
    target_fidelity_verdict: str = ""
    target_fidelity_scope_cues: int | None = None
    target_fidelity_downgraded: int | None = None
    target_structure_trusted: bool | None = None
    target_structure_reasons: int | None = None
    core_semantic_trusted: bool | None = None
    core_semantic_reviewed: int | None = None
    core_semantic_reason: str = ""
    step23_provenance_trusted: bool | None = None
    step23_target_verdict: str = ""
    step23_release_allowed: bool | None = None
    step23_preview_verdict: str = ""
    consolidated_lineage_trusted: bool | None = None
    consolidated_target_structure_trusted: bool | None = None
    consolidated_core_semantic_trusted: bool | None = None
    consolidated_release_allowed: bool | None = None
    consolidated_preview_verdict: str = ""
    refine_car_emitted: bool = False
    refine_scenario_emitted: bool = False
    refine_question_emitted: bool = False
    refine_action_identity_emitted: bool = False
    refine_scenario_grounding_emitted: bool = False
    refine_policy_materiality_emitted: bool = False
    refine_proof_trust_emitted: bool = False
    refine_target_fidelity_emitted: bool = False


def _value(text: str, label: str) -> str:
    matches = re.findall(r"^[ \t]*" + re.escape(label) + r"[ \t]*:[ \t]*([^\r\n]*)", text, re.M)
    return matches[-1].strip() if matches else ""


def _pairs(text: str) -> dict[str, str]:
    return {
        key: value.strip().rstrip(".")
        for key, value in re.findall(r"(?:^|;)[ \t]*([a-z_]+)=([^;]*)", text)
    }


def _assign(row: LogRow, text: str, label: str, prefix: str, keys: str, **aliases: str) -> None:
    """Parse only known fields; malformed diagnostics remain unknown, never zero."""
    values = _pairs(_value(text, label))
    definitions = {field.name: field.type for field in fields(row)}
    for key in keys.split():
        if key not in values:
            continue
        name = prefix + aliases.get(key, key)
        value = values[key]
        annotation = definitions[name]
        if "bool" in annotation:
            parsed = {"true": True, "false": False}.get(value.lower())
        elif "int" in annotation:
            parsed = int(value) if re.fullmatch(r"\d+", value) else None
        else:
            parsed = value
        setattr(row, name, parsed)


def parse_log(filename: str, text: str, size: int, returncode: int | None = None) -> LogRow:
    """Parse one item log without treating review previews as final decisions.

    Missing return codes are retained as ``None`` for legacy logs. A supplied
    nonzero code always suppresses the score, even when a verdict was printed
    before the process failed. Multiple ordinary verdicts are ambiguous and
    likewise do not receive a score.
    """
    if returncode is not None and (isinstance(returncode, bool) or not isinstance(returncode, int)):
        raise ValueError("returncode must be an integer or None")
    text = _ANSI.sub("", text)
    row = LogRow(filename=str(filename), item=Path(filename).stem, bytes=size, returncode=returncode)
    row.item = _value(text, "ID") or row.item
    row.finding = _value(text, "Finding")
    row.target_status = _value(text, "Target status")
    row.solver_reached = bool(row.finding or re.search(r"PHASE 3\s*—\s*Verify", text))
    row.assumptions = _value(text, "Assumptions")
    matches = list(VERDICT.finditer(text))
    if len(matches) == 1:
        match = matches[0]
        row.verdict, row.prediction, row.item = match.groups()
        row.status = "completed_log"
        tail = text[match.end():]
        gold = _value(tail, "Ground truth")
        if "→" in gold:
            row.gold, row.scoring_label = (part.strip() for part in gold.split("→", 1))
        else:
            row.gold = gold
        score = _value(tail, "Score").upper()
        if score in _SCORES:
            row.score = score
        expected = {
            ("PASS", "yes"): "TP", ("PASS", "no"): "FP",
            ("PASS_HEURISTIC", "yes"): "TP", ("PASS_HEURISTIC", "no"): "FP",
            ("FAIL", "no"): "TN", ("FAIL", "yes"): "FN",
        }.get((row.verdict, row.gold.lower()))
        if ((row.score in _BINARY and row.score != expected)
                or (row.score == "ABSTAIN" and row.verdict != "DEFERRED")):
            row.status, row.score = "inconsistent_score", ""
    elif len(matches) > 1:
        row.status = "ambiguous_log"
    if returncode not in (None, 0):
        row.status, row.score = "process_error", ""

    for label, name in (
        ("Diagnostic action neighbors", "diagnostic_action_neighbors"),
        ("Action identity candidates", "action_identity_candidates"),
        ("Scenario grounding candidates", "scenario_grounding_candidates"),
        ("Policy materiality candidates", "policy_materiality_candidates"),
    ):
        value = _value(text, label)
        if re.fullmatch(r"\d+", value):
            setattr(row, name, int(value))
    _assign(row, text, "Diagnostic SAT blockers", "diagnostic_sat_",
            "target_rules satisfied contradicted open_input scenario_near_miss policy_derived complex")
    _assign(row, text, "Diagnostic premise core", "diagnostic_premise_",
            "load_bearing weak_grounding terms_checked")
    triggers = Counter(re.findall(r"^[ \t]*ACTION_IDENTITY_CANDIDATE[ \t]+trigger=(\S+)", text, re.M))
    row.action_identity_triggers = ";".join(f"{key}={value}" for key, value in sorted(triggers.items()))
    _assign(row, text, "Action identity review", "action_identity_review_",
            "same_action equivalent_proposition same_action_family same_action_constrained "
            "distinct_action uncertain downgraded", same_action="same", equivalent_proposition="equivalent",
            same_action_family="family", same_action_constrained="constrained", distinct_action="distinct")
    if row.action_identity_review_same is None and all(
        value is not None for value in (row.action_identity_review_equivalent,
                                       row.action_identity_review_family,
                                       row.action_identity_review_constrained)
    ):
        row.action_identity_review_same = sum(value or 0 for value in (
            row.action_identity_review_equivalent, row.action_identity_review_family,
            row.action_identity_review_constrained))
    _assign(row, text, "Action identity effect gate", "action_identity_effect_", "eligible filtered")
    _assign(row, text, "Action identity dry-run", "action_identity_preview_",
            "same_pairs equivalent_pairs family_pairs constrained_pairs components ref_rewrites "
            "rule_expr_rewrites transition", rule_expr_rewrites="rule_rewrites")
    _assign(row, text, "Scenario grounding review", "scenario_grounding_review_",
            "entailed contradicted not_stated uncertain downgraded")
    _assign(row, text, "Scenario grounding dry-run", "scenario_grounding_preview_",
            "added_literals conflicts transition")
    _assign(row, text, "Scenario grounding committed", "scenario_grounding_commit_",
            "accepted added_literals")
    row.scenario_grounding_commit_changed = (row.scenario_grounding_commit_added_literals or 0) > 0
    _assign(row, text, "Policy materiality review", "policy_materiality_review_",
            "affects_query unrelated representable_missing_rule uncertain downgraded",
            affects_query="affects", representable_missing_rule="missing_rule")
    _assign(row, text, "Policy materiality dry-run", "policy_materiality_preview_",
            "ignored remaining missing_rule gate_released preview_verdict", preview_verdict="verdict")
    _assign(row, text, "Proof trust candidates", "proof_trust_", "target core_rules risk_reasons",
            target="target_candidates", core_rules="core_rule_candidates")
    _assign(row, text, "Proof trust review", "proof_trust_",
            "target core_faithful core_unfaithful core_uncertain downgraded trusted", target="target_verdict")
    _assign(row, text, "Materiality + proof-trust dry-run", "proof_trust_",
            "trusted release_allowed preview_verdict")
    _assign(row, text, "Proof provenance", "proof_provenance_", "core_rules mapped trusted_rules failures trusted")
    _assign(row, text, "Target fidelity review", "target_fidelity_", "verdict scope_cues downgraded")
    _assign(row, text, "Target structure", "target_structure_", "trusted reasons")
    _assign(row, text, "Core semantic faithfulness", "core_semantic_", "trusted reviewed reason")
    _assign(row, text, "Materiality + Step-23 trust dry-run", "step23_",
            "provenance_trusted target release_allowed preview_verdict", target="target_verdict")
    _assign(row, text, "Materiality + consolidated trust dry-run", "consolidated_",
            "lineage target_structure core_semantic release_allowed preview_verdict",
            lineage="lineage_trusted", target_structure="target_structure_trusted",
            core_semantic="core_semantic_trusted")
    for phase in ("car", "scenario", "question", "action_identity", "scenario_grounding",
                  "policy_materiality", "proof_trust", "target_fidelity"):
        label = "Refine-" + phase.replace("_", "-") + " zip"
        setattr(row, f"refine_{phase}_emitted", bool(_value(text, label)))
    row.refine_car_emitted = row.refine_car_emitted or bool(_value(text, "Refine zip"))
    return row


def summarize(rows: list[LogRow]) -> dict:
    """Count final outcomes; abstentions are never a negative prediction."""
    completed = [row for row in rows if row.status == "completed_log"]
    binary = [row for row in rows if row.gold.lower() in {"yes", "no"}]
    scores = Counter(row.score for row in completed if row.score)
    binary_scores = Counter(row.score for row in binary
                            if row.status == "completed_log" and row.score in _BINARY | {"ABSTAIN"})
    committed = sum(binary_scores[score] for score in _BINARY)
    correct = binary_scores["TP"] + binary_scores["TN"]
    return {
        "total": len(rows),
        "completed": len(completed),
        "statuses": dict(sorted(Counter(row.status for row in rows).items())),
        "scores": dict(sorted(scores.items())),
        "verdicts": dict(sorted(Counter(row.verdict for row in completed if row.verdict).items())),
        "findings": dict(sorted(Counter(row.finding for row in rows if row.finding).items())),
        "target_statuses": dict(sorted(Counter(row.target_status for row in rows if row.target_status).items())),
        "solver_reached": sum(row.solver_reached for row in rows),
        "returncode_unknown": sum(row.returncode is None for row in rows),
        "binary_total": len(binary),
        "binary_scores": dict(sorted(binary_scores.items())),
        "binary_committed": committed,
        "binary_correct": correct,
        "binary_coverage": committed / len(binary) if binary else None,
        "binary_selective_accuracy": correct / committed if committed else None,
    }


def read_logs(paths: list[Path]) -> list[LogRow]:
    """Read .txt/.log files and fail closed when a present process sidecar is incomplete."""
    logs = []
    for path in paths:
        if path.is_dir():
            logs.extend(p for p in path.iterdir() if p.is_file() and p.suffix in {".txt", ".log"})
        elif path.is_file():
            logs.append(path)
        else:
            raise ValueError(f"log path does not exist: {path}")
    sidecars = {}
    rows = []
    for path in sorted(set(p.resolve() for p in logs)):
        sidecar = path.parent / "process_outcomes.json"
        if sidecar not in sidecars:
            data = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else None
            if data is not None and not isinstance(data, dict):
                raise ValueError(f"process outcomes must be an object: {sidecar}")
            sidecars[sidecar] = data
        data = sidecars[sidecar]
        raw = path.read_bytes()
        row = parse_log(path.name, raw.decode("utf-8", errors="replace"), len(raw))
        if data is not None:
            outcome = data.get(row.item, data.get(path.stem))
            if not isinstance(outcome, dict) or "returncode" not in outcome:
                row.status, row.score = "process_outcome_missing", ""
            else:
                rc = outcome["returncode"]
                if isinstance(rc, bool) or not isinstance(rc, int):
                    raise ValueError(f"invalid returncode for {row.item} in {sidecar}")
                if "complete" in outcome and not isinstance(outcome["complete"], bool):
                    raise ValueError(f"invalid complete flag for {row.item} in {sidecar}")
                row.returncode = rc
                if rc:
                    row.status, row.score = "process_error", ""
                elif outcome.get("complete") is False:
                    row.status, row.score = "incomplete", ""
        rows.append(row)
    return rows


def render(rows: list[LogRow], format_name: str) -> str:
    if format_name == "json":
        return json.dumps({"summary": summarize(rows), "rows": [asdict(row) for row in rows]},
                          ensure_ascii=False, indent=2) + "\n"
    if format_name == "csv":
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=[field.name for field in fields(LogRow)])
        writer.writeheader()
        writer.writerows(asdict(row) for row in rows)
        return output.getvalue()
    columns = ("item", "status", "verdict", "gold", "score", "finding", "target_status")
    values = [[str(getattr(row, column)).replace("\n", " ") for column in columns] for row in rows]
    widths = [max(len(column), *(len(row[index]) for row in values)) if values else len(column)
              for index, column in enumerate(columns)]
    lines = ["  ".join(value.ljust(width) for value, width in zip(columns, widths, strict=True))]
    lines += ["  ".join(value.ljust(width) for value, width in zip(row, widths, strict=True)) for row in values]
    lines += ["", json.dumps(summarize(rows), ensure_ascii=False, indent=2)]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+", help="log directories or individual item logs")
    parser.add_argument("--format", choices=("csv", "json", "table"), default="csv")
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    try:
        rows = read_logs(args.paths)
        result = render(rows, args.format)
        if args.output:
            resolved_output = args.output.resolve()
            for path in args.paths:
                if path.is_file() and resolved_output == path.resolve():
                    raise ValueError("output must not overwrite an input log")
                if path.is_dir() and resolved_output.parent == path.resolve():
                    raise ValueError("output must be outside the input log directory")
            args.output.write_text(result, encoding="utf-8", newline="")
        else:
            sys.stdout.write(result)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
