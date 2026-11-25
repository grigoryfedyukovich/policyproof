"""Bind an operator's whole-question assessment to the two frozen source reviews."""

import argparse
import csv
from collections import Counter
from pathlib import Path

from prepare import RUN, pin, read, save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notes", type=Path, help="TSV with roster index, adjudication and reason")
    args = parser.parse_args()
    cohort_path = RUN / "cohort.json"
    packet_path = RUN / "native-source-packet.json"
    native_closed = RUN / "native-review-closed.json"
    cohort, packet = read(cohort_path), read(packet_path)
    cohort_sha = pin(cohort_path.read_bytes())
    if packet["cohort_sha256"] != cohort_sha or packet["closed_sha256"] != pin(
        native_closed.read_bytes()
    ):
        raise ValueError("source packet differs from the sealed cohort or capture")
    with args.notes.open(newline="") as stream:
        entries = list(csv.reader(stream, delimiter="\t"))
    notes = {int(index): (value, reason) for index, value, reason in entries}
    if len(notes) != len(entries) or set(notes) != set(range(len(cohort["cases"]))):
        raise ValueError("manual assessment must contain exactly one note per enrolled case")
    references, assessments = {}, {}
    for i, case in enumerate(cohort["cases"]):
        key = case["case"]
        row = packet["cases"][key]
        value, reason = notes[i]
        if value not in {"yes", "no", "abstain", "unadjudicated"} or not reason.strip():
            raise ValueError("invalid manual assessment")
        if value != "unadjudicated" and row["pair_status"] != "agreement_" + value:
            raise ValueError(
                f"manual assessment cannot promote a disputed or incomplete review for {key}"
            )
        references[key] = "unresolved_under_allowed_evidence" if value == "abstain" else value
        assessments[key] = {
            "reference": references[key],
            "reason": reason,
            "pair_status": row["pair_status"],
            "review_terminals": {lane: r["terminal_sha256"] for lane, r in row["reviews"].items()},
        }
    notes_sha = pin(args.notes.read_bytes())
    counts = dict(Counter(references.values()))
    save(
        "source-references.json",
        {
            "closed": True,
            "cohort_sha256": cohort_sha,
            "source_packet_sha256": pin(packet_path.read_bytes()),
            "operator_notes_sha256": notes_sha,
            "reference_by_case": references,
            "whole_scope_assessments": assessments,
            "counts": counts,
        },
    )
    print(counts)


if __name__ == "__main__":
    main()
