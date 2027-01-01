"""Certify disjoint grant targets within an explicit joint Cedar restriction."""

import argparse
from pathlib import Path

from . import r88_reader_contract as reader
from . import r89_scoped_author as scoped
from . import r89_source_alternatives as targets
from . import r812_frame_target_domains as domains
from . import r814_structured_capture as capture
from . import r816_waiver_review as waivers
from . import r823_vacuous_scope_review as prior
from .authoring import DECODER, parse_json
from .mutations import expr_data
from .study import digest, stable
from .witness import cedar_domain

PROTOCOL = "policyproof-r825-certified-vacuous-grant-target-v1"


def _certify_targets(frame, pins, exclusions, grant_profiles, barrier_profiles):
    blocked = {
        (reference, rule): exclusions[reference][rule]["kind"]
        for reference, rules in pins.items()
        for rule in rules
        if rule in exclusions[reference]
    }
    if not blocked or any(kind != "typed" for kind in blocked.values()):
        return [], set()

    certificates, restored = [], set()
    for barrier in frame.barriers:
        if not isinstance(barrier.scope, targets.LocalScope):
            continue
        reference = barrier.scope.reference
        bound_grants = pins[reference]
        overlaps = {
            grant: len(grant_profiles[grant] & barrier_profiles[barrier.key])
            for grant in bound_grants
        }
        disjoint = tuple(
            grant
            for grant in bound_grants
            if (reference, grant) in blocked and overlaps[grant] == 0
        )
        if disjoint:
            certificates.append(
                {
                    "barrier": barrier.key,
                    "scope_reference": reference,
                    "grants": disjoint,
                    "target_grants": bound_grants,
                    "overlap_profiles_by_grant": overlaps,
                }
            )
            restored.update((reference, grant) for grant in disjoint)

    if restored != blocked.keys() or not any(
        any(row["overlap_profiles_by_grant"].values()) for row in certificates
    ):
        return [], set()
    return certificates, restored


def admit(raw, issued, *, limit=targets.MAX_ASSIGNMENTS):
    """Recover an empty admission by proving each excluded named edge disjoint."""
    original, compiled = prior.admit(raw, issued, limit=limit)
    if original["status"] != "empty" or compiled is None:
        return original, compiled
    if not waivers._has_direct_bindings(parse_json(raw)["response"]["frame"], compiled):
        return original, compiled

    frame = compiled.frame
    grants, barriers = targets.indexed(frame.grants), targets.indexed(frame.barriers)
    pins = domains.checked_pins(frame, compiled.required_targets, grants, barriers)
    if any(
        frame.references[reference].single_target and len(rules) != 1
        for reference, rules in pins.items()
    ):
        return original, compiled

    grant_profiles = {key: targets.matching(rule.when) for key, rule in grants.items()}
    barrier_profiles = {key: targets.matching(rule.when) for key, rule in barriers.items()}
    enumeration = original["enumeration"]
    exclusions = enumeration["exclusions"]
    certificates, restored = _certify_targets(
        frame, pins, exclusions, grant_profiles, barrier_profiles
    )
    if not certificates:
        return original, compiled

    # A partly operative barrier still needs an applicable waiver under the original scope.
    inert = {
        row["barrier"] for row in certificates if not any(row["overlap_profiles_by_grant"].values())
    }
    reading = prior._materialize(
        frame, pins, grants, barriers, grant_profiles, barrier_profiles, inert
    )
    if reading is None:
        return original, compiled

    inventory = reader.sentence_inventory(issued["source"])
    labels = "\n".join(map(reader.anchor, inventory))
    domain = cedar_domain()
    try:
        expression = scoped.compose(
            reader.compile_reading(reading, reading.name, inventory, labels)
        )
        vector = "".join("1" if permits else "0" for permits in domain.table(expression))
    except (ValueError, RecursionError):
        return original, compiled
    if vector != waivers._direct_decision_vector(compiled):
        return original, compiled

    return original | {
        "status": "complete",
        "enumeration": enumeration
        | {
            "status": "complete",
            "searched": 1,
            "exclusions": {
                reference: {
                    key: reason for key, reason in rows.items() if (reference, key) not in restored
                }
                for reference, rows in exclusions.items()
            },
            "alternatives": {
                vector: {
                    "formula": expr_data(expression),
                    "readings": [{"bindings": pins, "reading": reading.model_dump(mode="json")}],
                }
            },
        },
        "vacuous_scope": {
            "protocol": PROTOCOL,
            "original_status": original["status"],
            "checked_profiles": len(domain.rows),
            "decision_vector_sha256": digest(vector.encode()),
            "restrictions": certificates,
        },
    }, compiled


def reviews(root):
    """Apply per-target recovery to an attested structured Cedar capture."""
    root = Path(root)
    results = capture.reviews(root)
    for slot, row in results.items():
        if row["status"] != "empty" or (binding := row.get("binding")) is None:
            continue
        folder = root / slot
        packet = (folder / "packet.json").read_bytes()
        raw = (folder / binding["attempt"] / "first-message.bin").read_bytes()
        if digest(packet) != binding["packet_sha256"] or digest(raw) != binding["response_sha256"]:
            raise ValueError(f"attested packet or reply changed for {slot}")
        admitted, _ = admit(raw, DECODER.decode(packet.decode("utf-8")))
        results[slot] = row | admitted
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    print(stable(reviews(args.capture)).decode(), end="")


if __name__ == "__main__":
    main()
