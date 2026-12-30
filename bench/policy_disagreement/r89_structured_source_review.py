"""Gate a scoped Cedar translation on two complete source-only readings."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path

from . import r88_context as context
from . import r88_reader_contract as reader
from . import r89_scoped_author as author
from .r88_replay import REVIEWERS, decision_table
from .study import digest, read, stable, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r89-structured-source-review-v1"
REVIEW_INSTRUCTIONS = (
    " Interpret the source independently. Cite every non-host sentence in an operative grant, "
    "barrier condition, scope, or clearance. Context links alone do not establish coverage. "
    "Give each local barrier explicit grant keys. A clearance belongs to the one barrier "
    "whose effect it lifts. If a target is uncertain, mark it unresolved or retain all plausible "
    "complete readings. Do not choose a reading to agree with another translation."
)


def source_packet(source, reviewer):
    """Issue an independently bound packet containing only the source and schema."""
    if reviewer not in REVIEWERS:
        raise ValueError("unknown source reviewer slot")
    body = reader.source_packet(source)
    del body["packet_sha256"]
    body["protocol"] = PROTOCOL
    body["reviewer"] = reviewer
    body["instructions"] += REVIEW_INSTRUCTIONS
    return body | {"packet_sha256": digest(stable(body))}


def coverage(reading, packet):
    cited = {key for grant in reading["grants"] for key in grant["when"]["sentence_ids"]}
    for barrier in reading["barriers"]:
        cited.update(barrier["when"]["sentence_ids"])
        cited.update(barrier["scope"]["sentence_ids"])
        cited.update(key for waiver in barrier["clearances"] for key in waiver["sentence_ids"])
    uncited = set(packet["source_sentences"]) - cited - set(packet["host_handled_notes"])
    return {
        "unresolved_sentences": sorted(reading["unresolved"]),
        "uncited_sentences": sorted(uncited),
    }


def bind_review(raw, packet, inventory, labels):
    if raw is None:
        return {"status": "missing", "packet_sha256": packet["packet_sha256"]}, ()
    identity = packet["reviewer"]
    try:
        receipt, readings = reader.bind_reply(raw, packet, inventory, labels, identity)
    except (ValueError, RecursionError) as error:
        return {
            "status": "invalid",
            "packet_sha256": packet["packet_sha256"],
            "reply_sha256": digest(raw),
            "error": str(error),
        }, ()
    if receipt["status"] == "abstain":
        return receipt, ()
    gaps = {reading["name"]: coverage(reading, packet) for reading in receipt["reply"]["readings"]}
    complete = not any(any(gap.values()) for gap in gaps.values())
    return receipt | {
        "status": "complete" if complete else "incomplete",
        "coverage": gaps,
        "coverage_complete": {name: not any(gap.values()) for name, gap in gaps.items()},
    }, readings


def compare(formula, labels, readings):
    """Compare all readings without selecting by agreement with the candidate."""
    table = decision_table(cedar_domain(), formula)
    audit = context.audit(labels, readings, table)
    profile_indices = {profile: i for i, profile in enumerate(context.PROFILES)}
    differences = {reading.name: set() for reading in readings}
    for witness in audit.contradictions:
        differences[witness.reading].add(profile_indices[witness.profile])
    shared = set.intersection(*differences.values())
    divergent = sorted(set.union(*differences.values()) - shared)
    report = {
        "checked_profiles": len(table),
        "disputed_profiles_by_reading": {
            key: sorted(indices) for key, indices in differences.items()
        },
        "reader_disagreement_profiles": divergent,
        "witnesses": [
            asdict(witness) | {"profile_index": profile_indices[witness.profile]}
            for witness in audit.contradictions
        ],
    }
    if divergent:
        return report | {
            "status": "review_required",
            "reason": "reader_disagreement",
            "findings": [],
        }
    findings = []
    for allows, code in (
        (True, "reviewed_source_false_permission"),
        (False, "reviewed_source_false_denial"),
    ):
        indices = [index for index in sorted(shared) if table[context.PROFILES[index]] == allows]
        if indices:
            findings.append({"code": code, "profile_indices": indices})
    return report | {"status": "disagreement" if findings else "equivalent", "findings": findings}


def admit(raw, author_packet, reviewer_replies):
    """Retain the author formula and release it only with complete, agreeing evidence."""
    if reviewer_replies.keys() - set(REVIEWERS):
        raise ValueError("unknown source reviewer slot")
    base = author.admit(raw, author_packet)
    source = author_packet["source"]
    inventory = reader.sentence_inventory(source)
    labels = "\n".join(map(reader.anchor, inventory))
    evidence = {}
    readings = []
    for identity in REVIEWERS:
        evidence[identity], bound = bind_review(
            reviewer_replies.get(identity), source_packet(source, identity), inventory, labels
        )
        readings.extend(bound)

    compiled = base if base["status"] == "accepted" else base.get("unchecked", {})
    if "formula" not in compiled:
        report = {"status": "no_candidate"}
    else:
        unresolved = {
            identity: receipt["status"]
            for identity, receipt in evidence.items()
            if receipt["status"] != "complete"
        }
        if unresolved:
            report = {
                "status": "review_required",
                "reason": "incomplete_evidence",
                "reviewer_statuses": unresolved,
            }
        else:
            report = compare(compiled["formula"], labels, readings)

    result = base | {
        "protocol": PROTOCOL,
        "author_status": base["status"],
        "reader_evidence": evidence,
        "source_review": report,
    }
    if report["status"] in {"review_required", "disagreement"}:
        if base["status"] == "accepted":
            result["unchecked"] = {"status": "accepted", "formula": result.pop("formula")}
        result["status"] = "review_required" if report["status"] == "review_required" else "flagged"
        result["findings"] = [*base["findings"], *report.get("findings", ())]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    issue = actions.add_parser("packet")
    issue.add_argument("source", type=Path)
    issue.add_argument("reviewer", choices=REVIEWERS)
    issue.add_argument("output", type=Path)
    review = actions.add_parser("admit")
    review.add_argument("author_packet", type=Path)
    review.add_argument("author_reply", type=Path)
    review.add_argument("output", type=Path)
    for identity in REVIEWERS:
        review.add_argument(f"--{identity}", type=Path)
    args = parser.parse_args()
    if args.action == "packet":
        result = source_packet(args.source.read_text(encoding="utf-8"), args.reviewer)
    else:
        replies = {
            identity: path.read_bytes()
            for identity in REVIEWERS
            if (path := getattr(args, identity.replace("-", "_"))) is not None
        }
        result = admit(args.author_reply.read_bytes(), read(args.author_packet), replies)
    write(args.output, result)


if __name__ == "__main__":
    main()
