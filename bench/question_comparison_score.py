"""Adjudicate blinded judgments and join the frozen pilot under custody."""

from __future__ import annotations

import argparse
import csv
import io
from collections import Counter
from pathlib import Path

from bench.fresh_grounded_campaign import _canonical, _read, _sha
from bench.initial_comparison import _put, _write
from bench.question_comparison import pinned_json, raw_file
from bench.question_comparison_evaluation import CHANGED, agreement_key


def _seal(path: Path, data: dict) -> str:
    _write(path, data)
    path.chmod(0o400)
    return _sha(_canonical(data))


def disagreement_ids(a: dict, b: dict) -> set[str]:
    if a["review_sha256"] != b["review_sha256"] or a["cases"].keys() != b["cases"].keys():
        raise ValueError("Independent reference replies cover different packets")
    return {
        cid
        for cid, one in a["cases"].items()
        if agreement_key(one) != agreement_key(b["cases"][cid])
    }


def freeze_reference(
    a_path: Path,
    a_sha: str,
    b_path: Path,
    b_sha: str,
    third_path: Path,
    third_sha: str,
    output: Path,
) -> str:
    a, b = pinned_json(a_path, a_sha), pinned_json(b_path, b_sha)
    third = pinned_json(third_path, third_sha)
    if (
        third["review_sha256"] != a["review_sha256"]
        or third["cases"].keys() != disagreement_ids(a, b)
        or len({a["reviewer"], b["reviewer"], third["reviewer"]}) != 3
    ):
        raise ValueError("The third reviewer must cover the complete disagreement set")
    cases = {}
    for cid, first in a["cases"].items():
        second, extra = b["cases"][cid], third["cases"].get(cid)
        if extra is None:
            final, status = first, "two_agreed"
        elif agreement_key(extra) in (agreement_key(first), agreement_key(second)):
            final, status = extra, "third_resolved"
        else:
            final, status = (
                {
                    "outcome": "ambiguous",
                    "directions": [],
                    "scenario_relevance": "unclear",
                    "reason": "The reviewers did not converge on the outcome and its direction.",
                },
                "unresolved",
            )
        cases[cid] = {
            "status": status,
            "verdict": final,
            "first": first,
            "second": second,
            "third": extra,
        }
    return _seal(
        output,
        {
            "review_sha256": a["review_sha256"],
            "review_receipts_sha256": [a_sha, b_sha, third_sha],
            "reviewers": [a["reviewer"], b["reviewer"], third["reviewer"]],
            "cases": cases,
        },
    )


def _input(spec: dict, key: str) -> dict:
    entry = spec[key]
    return pinned_json(Path(entry["path"]), entry["sha256"])


def _positions(selection: dict) -> dict[str, dict]:
    entries = []
    for primary in selection["primary_positions"]:
        entries.append({**primary, "stratum": "disagreement"})
        entries.extend({**row, "stratum": "control"} for row in primary["controls"])
    result = {row["alias"]: row for row in entries}
    if (
        len(entries) != 15
        or len(result) != 15
        or len({row["case"] for row in result.values()}) != 15
    ):
        raise ValueError("Selection must have 15 unique questions and aliases")
    if Counter(row["stratum"] for row in result.values()) != {"disagreement": 5, "control": 10}:
        raise ValueError("Selection strata differ")
    return result


def _case_detection(candidate: dict, vote: str) -> dict:
    direction = "submitted_yes_reading_no" if vote == "yes" else "submitted_no_reading_yes"
    required = "entailed" if vote == "yes" else "refuted"
    scenario = [row for row in candidate["checks"] if row["context"] == "scenario"]
    applicable = [row for row in scenario if row.get("consistency", {}).get("status") == "sat"]
    witnessed = {(w["context"], w["reading_id"], w["direction"]) for w in candidate["witnesses"]}
    eligible = [
        row
        for row in applicable
        if ("scenario", row["reading_id"], direction) in witnessed
        and row["submitted"]["finding"] == required
        and row["directions"][direction]["witness_status"] == "verified"
    ]
    return {
        "direction": direction,
        "assessable": bool(applicable),
        "candidate_flag": bool(eligible)
        and len(scenario) == 1
        and not candidate["source_review_note"],
    }


def stopping_decision(rows: list[dict], safeguard: bool) -> dict:
    exposed = [row for row in rows if row["stratum"] == "disagreement"]
    faithful = [
        row for row in rows if row["stratum"] == "control" and row["reference"] == "faithful"
    ]
    assessable_controls = [row for row in faithful if row["assessable"]]
    assessable_exposed = [
        row
        for row in exposed
        if row["assessable"] and row["reference"] not in {"ambiguous", "insufficient_evidence"}
    ]
    primary = [row for row in exposed if row["primary_confirmed"]]
    added = sum(row["structural_flag"] is False and row["unaided_flag"] is False for row in primary)
    pairwise = {}
    for key in ("structural_flag", "unaided_flag"):
        paired = [row for row in assessable_controls if row[key] is not None]
        pairwise[key] = {
            "controls": len(paired),
            "candidate_false_alarms": sum(row["candidate_flag"] for row in paired),
            "baseline_false_alarms": sum(bool(row[key]) for row in paired),
        }
    paired_exposed = sum(
        row["structural_flag"] is not None and row["unaided_flag"] is not None
        for row in assessable_exposed
    )
    false_alarms = sum(row["candidate_flag"] for row in assessable_controls)
    enough = len(assessable_exposed) >= 3 and paired_exposed >= 1 and len(assessable_controls) >= 8
    if not enough:
        decision = "inconclusive"
    elif (
        len(primary) >= 3
        and added >= 1
        and false_alarms <= 1
        and safeguard
        and all(
            x["candidate_false_alarms"] <= x["baseline_false_alarms"] for x in pairwise.values()
        )
    ):
        decision = "proceed"
    else:
        decision = "stop"
    return {
        "decision": decision,
        "close_pilot": decision != "proceed",
        "confirmed_primary": len(primary),
        "incremental_over_both": added,
        "assessable_exposed": len(assessable_exposed),
        "paired_exposed": paired_exposed,
        "faithful_controls": len(faithful),
        "faithful_assessable_controls": len(assessable_controls),
        "candidate_false_alarms": false_alarms,
        "paired_false_alarms": pairwise,
        "financing_safeguard": safeguard,
    }


def _archival_position(
    position: dict, votes: dict, scores: dict, labels: dict, inputs: dict
) -> dict:
    cid, author = position["case"], position["author"]
    vote, label = position["vote"], labels[cid]
    sealed, prior = votes["cases"][cid][author], scores["cases"][cid]
    receipt = inputs["proofs"][cid][author]
    outcome = "correct" if vote == label else "wrong"
    if (
        vote not in ("yes", "no")
        or sealed["vote"] != vote
        or prior["votes"][author] != vote
        or prior["outcomes"][author] != outcome
        or receipt["vote"] != vote
        or receipt["terminal_sha256"] != sealed["terminal_sha256"]
    ):
        raise ValueError("Frozen vote, proof receipt, label, and score disagree")
    return {
        "case": cid,
        "author": author,
        "saved_vote": vote,
        "benchmark_label": label,
        "archived_outcome": outcome,
        "slot": receipt["slot"],
        "formula_sha256": receipt["formula_sha256"],
        "response_sha256": receipt["response_sha256"],
        "terminal_sha256": receipt["terminal_sha256"],
    }


def _custody(spec: dict, candidate: dict) -> tuple:
    selection = _input(spec, "selection")
    inputs = _input(spec, "m0_inputs")
    registration = _input(spec, "registration")
    votes, scores = _input(spec, "votes"), _input(spec, "scores")
    old = _input(spec, "m0_score")
    labels_raw = raw_file(Path(spec["labels"]["path"]))
    labels_sha = _sha(labels_raw)
    if (
        selection["review_manifest_sha256"] != candidate["inputs"]["review_sha256"]
        or selection["input_manifest_sha256"] != spec["m0_inputs"]["sha256"]
        or selection["score_receipt_sha256"] != spec["m0_score"]["sha256"]
        or old["input_manifest_sha256"] != spec["m0_inputs"]["sha256"]
        or votes["registration_sha256"] != spec["registration"]["sha256"]
        or scores["registration_sha256"] != spec["registration"]["sha256"]
        or scores["decision_sha256"] != spec["votes"]["sha256"]
        or labels_sha != spec["labels"]["sha256"]
        or labels_sha != registration["labels_sha256"]
    ):
        raise ValueError("Custodian inputs differ from the registered vote and label receipts")
    label_rows = list(csv.DictReader(io.StringIO(labels_raw.decode("utf-8"), newline="")))
    labels = {row["case_id"]: row["benchmark_label"].strip().lower() for row in label_rows}
    if len(labels) != 106 or len(label_rows) != 106 or set(labels.values()) != {"yes", "no"}:
        raise ValueError("Malformed registered benchmark labels")
    return selection, old, (votes, scores, labels, inputs)


def _outcome(
    position: dict, archive: dict, case: dict, judgment: dict, legacy: dict, unaided: dict
) -> dict:
    detection = _case_detection(case, archive["saved_vote"])
    adjudicated = judgment["verdict"]
    confirmed = (
        position["stratum"] == "disagreement"
        and detection["candidate_flag"]
        and adjudicated["outcome"] == CHANGED
        and adjudicated["scenario_relevance"] == "yes"
        and detection["direction"] in adjudicated["directions"]
    )
    row = {
        "anonymous_id": position["alias"],
        "case": archive["case"],
        "author": archive["author"],
        "stratum": position["stratum"],
        "saved_vote": archive["saved_vote"],
        "binding": ",".join(sorted({check["binding_status"] for check in case["checks"]})),
        "reference": adjudicated["outcome"],
        "adjudication": judgment["status"],
        "reference_directions": ",".join(adjudicated["directions"]),
        "reference_scenario_relevance": adjudicated["scenario_relevance"],
        "structural_flag": legacy["flag"],
        "unaided_judgment": unaided["outcome"],
        "unaided_flag": None
        if unaided["outcome"] == "insufficient_evidence"
        else unaided["outcome"] == CHANGED,
        "verified_witnesses": len(case["witnesses"]),
        "assessable": detection["assessable"],
        "candidate_flag": detection["candidate_flag"],
        "primary_confirmed": confirmed,
        "review_cost": "tokens and billing unavailable by case",
    }
    for context in ("policy", "scenario"):
        context_checks = [check for check in case["checks"] if check["context"] == context]
        row[f"{context}_checks"] = "/".join(
            f"{check.get('relation', check['binding_status'])};"
            f"{check.get('submitted', {}).get('finding', '')};"
            f"{check.get('reading', {}).get('finding', '')};"
            + ",".join(
                f"{direction}={result['check']['status']}"
                for direction, result in sorted(check.get("directions", {}).items())
            )
            for check in context_checks
        )
    row["withheld_reason"] = " / ".join(
        sorted({check["reason"] for check in case["checks"] if "reason" in check})
    )
    return row


def score(spec: dict, output: Path) -> dict:
    if output.exists():
        raise FileExistsError("Use a new score directory for the one-time join")
    candidate, structural, reference, unaided, costs = (
        _input(spec, key) for key in ("candidate", "structural", "reference", "unaided", "costs")
    )
    review_sha = spec["review_sha256"]
    if (
        reference["review_sha256"] != review_sha
        or unaided["review_sha256"] != review_sha
        or unaided["reviewer"] in reference["reviewers"]
        or structural["binding_sha256"] != candidate["inputs"]["binding_sha256"]
        or costs["review_sha256"] != review_sha
    ):
        raise ValueError(
            "Frozen comparator, reference, and cost receipts belong to different studies"
        )
    # Open the key after validating the separate blinded result receipts.
    selection, old, archive_inputs = _custody(spec, candidate)
    positions = _positions(selection)
    if any(
        item["cases"].keys() != positions.keys()
        for item in (candidate, structural, reference, unaided)
    ):
        raise ValueError("Anonymous decision inventories differ")
    rows, traces = [], []
    for alias, position in sorted(positions.items(), key=lambda entry: entry[1]["case"]):
        archive = _archival_position(position, *archive_inputs)
        if archive["archived_outcome"] != (
            "wrong" if position["stratum"] == "disagreement" else "correct"
        ):
            raise ValueError("An archived score does not match its frozen stratum")
        case, legacy, panel, single = (
            item["cases"][alias] for item in (candidate, structural, reference, unaided)
        )
        row = _outcome(position, archive, case, panel, legacy, single)
        rows.append(row)
        traces.append(
            {
                "position": archive,
                "outcome": row,
                "candidate": case,
                "structural": legacy,
                "reference": panel,
                "unaided": single,
            }
        )

    appendix = [
        {
            **_archival_position(position, *archive_inputs),
            "anonymous_id": position["alias"],
            "selected_primary": positions[position["alias"]]["author"] == position["author"],
        }
        for position in selection["appendix_positions"]
    ]
    if len(appendix) != 8 or {(row["case"], row["author"]) for row in appendix} != {
        tuple(item) for item in old["disagreements"]
    }:
        raise ValueError("Archived disagreement appendix differs")
    safeguard_alias = spec.get("financing_safeguard_alias")
    if safeguard_alias is not None and (
        not isinstance(safeguard_alias, str)
        or safeguard_alias not in positions
        or positions[safeguard_alias]["stratum"] != "disagreement"
    ):
        raise ValueError("The safeguard alias must identify a selected disagreement")
    safeguard = any(
        row["anonymous_id"] == safeguard_alias and row["binding"] == "unbound" for row in rows
    )
    decision = stopping_decision(rows, safeguard)
    decision.update(
        reference_counts=dict(Counter(row["reference"] for row in rows)),
        adjudication_counts=dict(Counter(row["adjudication"] for row in rows)),
        unaided_counts=dict(Counter(row["unaided_judgment"] for row in rows)),
        structural_coverage=sum(row["structural_flag"] is not None for row in rows),
        verified_witnesses=sum(row["verified_witnesses"] for row in rows),
        unbound=sum(row["binding"] == "unbound" for row in rows),
        historical_scores=old["totals"],
        costs=costs,
    )
    for key in ("votes", "registration", "scores", "selection", "labels"):
        entry = spec[key]
        if _sha(raw_file(Path(entry["path"]))) != entry["sha256"]:
            raise ValueError("Read-only custodian inputs changed during scoring")
    for row in rows:
        row["study_decision"] = decision["decision"]
    csv_buffer = io.StringIO(newline="")
    writer = csv.DictWriter(csv_buffer, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    files = {
        "outcomes.csv": csv_buffer.getvalue().encode(),
        "author-traces.jsonl": b"".join(_canonical(row) + b"\n" for row in traces),
        "archived-disagreement-appendix.jsonl": b"".join(
            _canonical(row) + b"\n" for row in appendix
        ),
    }
    for name, raw in files.items():
        _put(output / name, raw)
        (output / name).chmod(0o400)
    return {
        **decision,
        "receipt_sha256": _seal(
            output / "decision.json",
            {
                "summary": decision,
                "frozen_inputs": {
                    key: row["sha256"] for key, row in spec.items() if isinstance(row, dict)
                },
                "financing_safeguard_alias": safeguard_alias,
                "output_sha256": {name: _sha(raw) for name, raw in files.items()},
                "code_sha256": {
                    name: _sha(raw_file(Path(__file__).with_name(name)))
                    for name in (
                        "question_comparison_score.py",
                        "question_comparison_evaluation.py",
                    )
                },
            },
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(_canonical(score(_read(args.spec), args.output)).decode())


if __name__ == "__main__":
    main()
