"""Diagnose Cedar clearances that cannot leave an affected grant eligible."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import r88_context as context
from . import r88_reader_contract as reader
from .study import read, write


def blocked_witness(profiles, grants):
    """Choose a firing profile closest to satisfying an affected grant."""
    best = None
    best_distance = len(context.FIELDS) + 1
    for profile in profiles:
        facts = dict(zip(context.FIELDS, profile, strict=True))
        unmet = {
            grant.key: {name: value for name, value in grant.when.terms if facts[name] is not value}
            for grant in grants
        }
        distance = min(map(len, unmet.values()), default=0)
        if distance < best_distance:
            best = {"facts": facts, "unmet_grant_terms": unmet}
            best_distance = distance
    return best


def check_reading(source, reading):
    """Check each clearance over all profiles of a complete or partial typed reading."""
    reading.validate(source)
    checks = []
    for barrier in reading.barriers:
        affected = tuple(
            grant for grant in reading.grants if barrier.scope is None or grant.key in barrier.scope
        )
        for index, clearance in enumerate(barrier.clearances):
            firing = [
                profile
                for profile in context.PROFILES
                if barrier.when.matches(profile) and clearance.matches(profile)
            ]
            eligible = sum(
                any(grant.when.matches(profile) for grant in affected) for profile in firing
            )
            if not firing:
                status = "never_applies"
            elif eligible:
                status = "eligible_grant"
            elif reading.grants_complete:
                status = "no_eligible_grant"
            else:
                status = "incomplete_grants"
            checks.append(
                {
                    "reading": reading.name,
                    "barrier": barrier.key,
                    "clearance_index": index,
                    "status": status,
                    "affected_grants": [grant.key for grant in affected],
                    "clearance_firing_profiles": len(firing),
                    "profiles_with_eligible_scoped_grant": eligible,
                    "witness": blocked_witness(firing, affected)
                    if status == "no_eligible_grant"
                    else None,
                }
            )
    return checks


def inspect_reply(raw, issued):
    """Validate a reader reply and attach source-linked clearance diagnostics."""
    inventory, anchors = reader.checked_packet(issued)
    receipt, readings = reader.bind_reply(raw, issued, inventory, anchors, "reader")
    checks = []
    for reading, authored in zip(readings, receipt["reply"].get("readings", ()), strict=True):
        barriers = {barrier["key"]: barrier for barrier in authored["barriers"]}
        for check in check_reading(anchors, reading):
            barrier = barriers[check["barrier"]]
            clearance = barrier["clearances"][check["clearance_index"]]
            checks.append(
                check
                | {
                    "sentence_ids": {
                        "barrier": barrier["when"]["sentence_ids"],
                        "scope": barrier["scope"]["sentence_ids"],
                        "clearance": clearance["sentence_ids"],
                    }
                }
            )
    return receipt | {"clearance_checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("reply", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, inspect_reply(args.reply.read_bytes(), read(args.packet)))


if __name__ == "__main__":
    main()
