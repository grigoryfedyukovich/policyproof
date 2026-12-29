"""Route explicit approval clearances to paired, full-profile source review."""

from __future__ import annotations

import argparse
import re
from dataclasses import asdict
from pathlib import Path

from . import r85_source_checks as author
from . import r88_context as context
from . import r88_reader_contract as reader
from . import r88_replay as replay
from . import r88c_trial as trial
from .study import digest, read, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r88-clearance-admission-v1"
CLEARANCE_CLAUSE = re.compile(
    r"(?:^|[,;:]\s+)(?:and\s+)?(?:(?:an?|the)\s+)?(?:temporary\s+)?approval\s+"
    r"(?:(?:can|may)\s+(?:clear|lift|remove)|clears|lifts|removes)\s+"
    r"(?:(?:the|this|that|its|an?)\s+)?(?:\w+['’]s\s+)?"
    r"(?:(?:document|resource|editing|reading|edit|read|access|local|global)\s+)?"
    r"(?:restriction|barrier|block)s?\b",
    re.IGNORECASE,
)


def clearance_cues(source):
    """Locate explicitly worded positive approval clearances for review routing."""
    return {
        key: row
        for key, row in reader.sentence_inventory(source).items()
        if CLEARANCE_CLAUSE.search(row["text"])
    }


def unlinked_cues(evidence, cues):
    """Find cue sentences cited only as context or otherwise absent from operative rules."""
    missing = {}
    for reviewer, receipt in evidence.items():
        for reading in receipt["reply"]["readings"]:
            conditions = [grant["when"] for grant in reading["grants"]]
            conditions.extend(
                item for barrier in reading["barriers"] for item in barrier["clearances"]
            )
            cited = {key for condition in conditions for key in condition["sentence_ids"]}
            if keys := sorted(cues.keys() - cited):
                missing[f"{reviewer}/{reading['name']}"] = keys
    return missing


def paired_admission(raw, author_packet, reader_packet, reader_replies):
    """Withhold executable clearance policies until both source readings agree."""
    cues = clearance_cues(author_packet["source"])
    if not cues:
        return reader.paired_admission(raw, author_packet, reader_packet, reader_replies) | {
            "protocol": PROTOCOL,
            "clearance_review": None,
        }

    old = author.admit(raw, author_packet)
    result = {
        "protocol": PROTOCOL,
        "original": old,
        "revised": old,
        "source_audit": None,
        "reader_evidence": {},
        "clearance_review": {"status": "ineligible", "cues": cues},
    }
    review = result["clearance_review"]
    if old["status"] == "accepted":
        candidate = old
    elif trial.reviewable(old):
        candidate = old["unchecked"]
    else:
        return result

    inventory, labels = reader.checked_packet(reader_packet)
    if reader_packet["source"] != author_packet["source"]:
        raise ValueError("reader and author packets refer to different policy sources")
    if reader_replies.keys() - set(replay.REVIEWERS):
        raise ValueError("reader identity falls outside the matched pair")

    finding = {"code": "clearance_scope_review", "sentence_ids": list(cues)}
    result["revised"] = {
        "status": "flagged",
        "findings": [*old["findings"], finding],
        "unchecked": candidate,
    }
    review["status"] = "awaiting_evidence"
    readings = []
    for reviewer in replay.REVIEWERS:
        blob = reader_replies.get(reviewer)
        if blob is None:
            receipt = {"status": "missing"}
        else:
            try:
                receipt, bound = reader.bind_reply(blob, reader_packet, inventory, labels, reviewer)
            except (ValueError, RecursionError) as error:
                receipt = {"status": "invalid", "reply_sha256": digest(blob), "error": str(error)}
            else:
                readings.extend(bound)
        result["reader_evidence"][reviewer] = receipt
    if any(row["status"] != "accepted" for row in result["reader_evidence"].values()):
        return result

    table = replay.decision_table(cedar_domain(), candidate["formula"])
    audit = context.audit(labels, tuple(readings), table)
    indices = {profile: index for index, profile in enumerate(context.PROFILES)}
    review["disputed_allows"] = sorted(
        {indices[row.profile] for row in audit.contradictions if row.candidate}
    )
    review["disputed_denials"] = sorted(
        {indices[row.profile] for row in audit.contradictions if not row.candidate}
    )
    review["unlinked_cues"] = unlinked_cues(result["reader_evidence"], cues)
    result["source_audit"] = asdict(audit)
    if audit.contradictions:
        review["status"] = "disputed"
    elif review["unlinked_cues"] or any(
        not row.grants_complete or not row.barriers_complete for row in readings
    ):
        review["status"] = "unresolved"
    else:
        review["status"] = "confirmed"
        result["revised"] = old | {"status": "accepted", "formula": candidate["formula"]}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    cues = actions.add_parser("cues", help="find review cues in a source-only policy")
    cues.add_argument("source", type=Path)
    cues.add_argument("output", type=Path)
    admit = actions.add_parser("admit", help="replay admission with saved replies")
    admit.add_argument("author_packet", type=Path)
    admit.add_argument("author_reply", type=Path)
    admit.add_argument("reader_packet", type=Path)
    admit.add_argument("output", type=Path)
    for name in replay.REVIEWERS:
        admit.add_argument(f"--{name}", type=Path)
    args = parser.parse_args()
    if args.action == "cues":
        result = {
            "protocol": PROTOCOL,
            "cues": clearance_cues(args.source.read_text(encoding="utf-8")),
        }
    else:
        replies = {
            name: path.read_bytes()
            for name in replay.REVIEWERS
            if (path := getattr(args, name.replace("-", "_"))) is not None
        }
        result = paired_admission(
            args.author_reply.read_bytes(),
            read(args.author_packet),
            read(args.reader_packet),
            replies,
        )
    write(args.output, result)


if __name__ == "__main__":
    main()
