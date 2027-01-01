"""Admit explicitly bound Cedar restrictions that cannot affect their grants."""

import argparse
from collections import defaultdict
from pathlib import Path

from . import r88_reader_contract as reader
from . import r89_scoped_author as scoped
from . import r89_source_alternatives as targets
from . import r812_frame_target_domains as domains
from . import r814_structured_capture as capture
from . import r816_waiver_review as waivers
from .authoring import DECODER, parse_json
from .mutations import expr_data
from .study import digest, stable
from .witness import cedar_domain

PROTOCOL = "policyproof-r823-certified-vacuous-local-scope-v1"


def _certificates(frame, pins, exclusions, grant_profiles, barrier_profiles):
    blocked = {
        (reference, rule): exclusions[reference][rule]["kind"]
        for reference, rules in pins.items()
        for rule in rules
        if rule in exclusions[reference]
    }
    if not blocked or any(kind != "typed" for kind in blocked.values()):
        return []

    certificates, covered = [], set()
    for barrier in frame.barriers:
        if not isinstance(barrier.scope, targets.LocalScope):
            continue
        reference = barrier.scope.reference
        grants = pins[reference]
        edges = {(reference, grant) for grant in grants}
        if edges <= blocked.keys() and all(
            grant_profiles[grant].isdisjoint(barrier_profiles[barrier.key]) for grant in grants
        ):
            certificates.append(
                {"barrier": barrier.key, "scope_reference": reference, "grants": grants}
            )
            covered.update(edges)
    return certificates if covered == blocked.keys() else []


def _materialize(frame, pins, grants, barriers, grant_profiles, barrier_profiles, inert):
    active_waivers = {
        reference: tuple(barrier for barrier in rules if barrier not in inert)
        for reference, rules in pins.items()
        if frame.references[reference].kind == "barrier"
    }
    # Let the existing materializer apply every compatibility check on operative
    # targets. Clearances on certified inert restrictions are attached afterward.
    reading, _ = targets.materialize(
        frame, grants, barriers, pins, active_waivers, grant_profiles, barrier_profiles
    )
    if reading is None:
        return None

    inert_clearances = defaultdict(list)
    for waiver in frame.waivers:
        for barrier in pins[waiver.reference]:
            if barrier in inert:
                citations = frame.references[waiver.reference].sentence_ids
                condition = waiver.when.model_copy(
                    update={
                        "sentence_ids": tuple(
                            dict.fromkeys((*waiver.when.sentence_ids, *citations))
                        )
                    }
                )
                inert_clearances[barrier].append(condition)
    return reading.model_copy(
        update={
            "barriers": tuple(
                barrier.model_copy(update={"clearances": tuple(inert_clearances[barrier.key])})
                if barrier.key in inert_clearances
                else barrier
                for barrier in reading.barriers
            )
        }
    )


def admit(raw, issued, *, limit=targets.MAX_ASSIGNMENTS):
    """Recover an empty admission when every excluded exact scope is a no-op."""
    original, compiled = waivers.admit(raw, issued, limit=limit)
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
    certificates = _certificates(frame, pins, exclusions, grant_profiles, barrier_profiles)
    if not certificates:
        return original, compiled

    inert = {certificate["barrier"] for certificate in certificates}
    reading = _materialize(frame, pins, grants, barriers, grant_profiles, barrier_profiles, inert)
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

    restored = {
        (certificate["scope_reference"], grant)
        for certificate in certificates
        for grant in certificate["grants"]
    }
    return original | {
        "status": "complete",
        "enumeration": enumeration
        | {
            "status": "complete",
            "searched": 1,
            "exclusions": {
                ref: {key: reason for key, reason in rows.items() if (ref, key) not in restored}
                for ref, rows in exclusions.items()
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
    """Apply certified recovery to an attested structured Cedar capture."""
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
