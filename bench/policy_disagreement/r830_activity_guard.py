"""Certify source-declared activity amendments for structured Cedar reviews."""

import argparse
from collections import defaultdict
from pathlib import Path

from . import r88_reader_contract as reader
from . import r89_scoped_author as scoped
from . import r89_source_alternatives as targets
from . import r821_activity_review as activity
from . import r827_waiver_locator_review as review
from .authoring import DECODER
from .mutations import expr_data
from .study import digest, read, stable
from .witness import cedar_domain

PROTOCOL = "policyproof-r830-reviewed-grant-activity-guard-v1"
UNSAFE_STATES = {"unbound", "action_mismatch", "conflicting", "masked_conflicting"}


class _UnsafeAmendment(ValueError):
    """The saved reading cannot support an activity-only amendment."""


def _matches(condition, profile):
    action_matches = condition.action == "any" or (condition.action == "edit") == profile["edit"]
    return action_matches and all(profile[key] == value for key, value in condition.terms.items())


def _permitted_routes(reading, rows):
    """Evaluate each grant independently of the SMT compiler."""
    routes = {}
    for grant in reading.grants:
        barriers = [
            barrier
            for barrier in reading.barriers
            if isinstance(barrier.scope, reader.GlobalScope)
            or grant.key in barrier.scope.grant_keys
        ]
        routes[grant.key] = {
            index
            for index, profile in enumerate(rows)
            if _matches(grant.when, profile)
            and not any(
                _matches(barrier.when, profile)
                and not any(_matches(clearance, profile) for clearance in barrier.clearances)
                for barrier in barriers
            )
        }
    return routes


def _vector_for(profile_indices, count):
    return "".join("1" if index in profile_indices else "0" for index in range(count))


def _grants_with_requirements(reading, eligible, routes, rows):
    grants_by_key = {grant.key: grant for grant in reading.grants}
    amendments, records = {}, []
    for finding in eligible:
        key = finding["grant"]
        grant = grants_by_key[key]
        requirement = finding["required_suspended"]
        excluded = {index for index in routes[key] if rows[index]["suspended"] != requirement}
        if (
            key in amendments
            or grant.when.sentence_ids != (finding["sentence_id"],)
            or grant.when.action != finding["action"]
            or "suspended" in grant.when.terms
            or not excluded
            or excluded != set(finding["violating_profiles"])
        ):
            raise _UnsafeAmendment(
                "the diagnostic does not certify a unique exact grant and action"
            )
        when = grant.when.model_copy(
            update={"terms": grant.when.terms | {"suspended": requirement}}
        )
        amendments[key] = grant.model_copy(update={"when": when})
        records.append(finding)
    updated = reading.model_copy(
        update={"grants": tuple(amendments.get(grant.key, grant) for grant in reading.grants)}
    )
    return updated, records


def _amend_alternative(alternative, vector, eligible, inventory, labels, domain):
    reading = reader.Reading.model_validate(alternative["reading"])
    if reading.unresolved:
        raise _UnsafeAmendment("the reading contains unresolved source sentences")
    routes = _permitted_routes(reading, domain.rows)
    allowed = set().union(*routes.values())
    if _vector_for(allowed, len(domain.rows)) != vector:
        raise _UnsafeAmendment("the original class differs from independent route evaluation")

    updated, records = _grants_with_requirements(reading, eligible, routes, domain.rows)
    expected_routes = routes | {
        row["grant"]: routes[row["grant"]] - set(row["violating_profiles"]) for row in records
    }
    after_routes = _permitted_routes(updated, domain.rows)
    if after_routes != expected_routes:
        raise _UnsafeAmendment("the amendment changed an uncertified grant route")

    after = set().union(*after_routes.values())
    bound = reader.compile_reading(updated, updated.name, inventory, labels)
    formula = scoped.compose(bound)
    compiled = {i for i, permits in enumerate(domain.table(formula)) if permits}
    if after != compiled or after - allowed:
        raise _UnsafeAmendment("the new class fails narrowing or independent compiler parity")

    return (
        _vector_for(after, len(domain.rows)),
        expr_data(formula),
        alternative | {"reading": updated.model_dump(mode="json")},
        {
            "binding_sha256": digest(stable(alternative["bindings"])),
            "before_vector": vector,
            "removed_permits": sorted(allowed - after),
            "amended_grants": records,
        },
    )


def _amend_classes(source, enumeration, by_binding):
    inventory = reader.sentence_inventory(source)
    labels = "\n".join(map(reader.anchor, inventory))
    domain = cedar_domain()
    classes, seen, changes = {}, set(), []
    for vector, choice in sorted(enumeration["alternatives"].items()):
        for alternative in choice["readings"]:
            binding = digest(stable(alternative["bindings"]))
            if binding in seen:
                raise _UnsafeAmendment("a binding hash identifies more than one reading")
            seen.add(binding)
            if binding in by_binding:
                updated, formula, alternative, certificate = _amend_alternative(
                    alternative, vector, by_binding[binding], inventory, labels, domain
                )
                changes.append(certificate | {"after_vector": updated})
            else:
                updated, formula = vector, choice["formula"]
            # Each class stores one representative formula for this exact vector.
            item = classes.setdefault(updated, {"formula": formula, "readings": []})
            item["readings"].append(alternative)

    if not by_binding.keys() <= seen or not classes:
        raise _UnsafeAmendment("one or more flagged readings could not be replayed")
    return enumeration | {"alternatives": classes}, changes


def _guard(source, declarations, admitted):
    diagnostic = activity.diagnose(source, declarations, admitted)
    receipt = {
        "protocol": PROTOCOL,
        "status": "unchanged",
        "original_admission_sha256": digest(stable(admitted)),
        "diagnostic": diagnostic,
        "changes": [],
    }
    by_binding = defaultdict(list)
    for row in diagnostic["observations"]:
        if row["state"] == "omitted" and row["violating_profiles"]:
            by_binding[row["binding_sha256"]].append(row)
    if not by_binding:
        return receipt

    original = admitted["enumeration"]
    try:
        if any(row["state"] in UNSAFE_STATES for row in diagnostic["observations"]):
            raise _UnsafeAmendment("the admission has conflicting or unbound activity declarations")
        updated, changes = _amend_classes(source, original, by_binding)
    except _UnsafeAmendment as error:
        return receipt | {"status": "blocked", "reason": str(error)}

    return receipt | {
        "status": "applied",
        "enumeration": updated,
        "original_enumeration_sha256": digest(stable(original)),
        "enumeration_sha256": digest(stable(updated)),
        "changes": changes,
    }


def apply(source, declarations, admitted):
    """Attach a certificate to an existing structured review receipt."""
    if "activity_guard" in admitted:
        raise ValueError("activity guard requires an original admission receipt")
    return admitted | {"activity_guard": _guard(source, declarations, admitted)}


def effective_enumeration(admitted):
    """Select the certified candidate classes or the original enumeration."""
    original = admitted.get("enumeration", {"status": admitted["status"], "alternatives": {}})
    guard = admitted.get("activity_guard")
    if guard is None or guard["status"] != "applied":
        return original

    original_receipt = {key: value for key, value in admitted.items() if key != "activity_guard"}
    amended = guard["enumeration"]
    if (
        guard["protocol"] != PROTOCOL
        or guard["original_admission_sha256"] != digest(stable(original_receipt))
        or guard["original_enumeration_sha256"] != digest(stable(original))
        or guard["enumeration_sha256"] != digest(stable(amended))
    ):
        raise ValueError("activity guard certificate differs from its admission or enumeration")
    return amended


def admit(raw, issued, *, declarations, limit=targets.MAX_ASSIGNMENTS):
    """Admit one structured response and attach the opt-in activity guard."""
    admitted, _ = review.admit(raw, issued, limit=limit)
    return apply(issued["source"], declarations, admitted)


def reviews(root, declarations):
    """Attach activity certificates while re-attesting every registered reviewer slot."""
    root = Path(root)
    results = {}
    for slot, admitted in review.reviews(root).items():
        packet = (root / slot / "packet.json").read_bytes()
        if digest(packet) != admitted["packet_sha256"]:
            raise ValueError(f"attested structured review packet changed for {slot}")
        source = DECODER.decode(packet.decode("utf-8"))["source"]
        results[slot] = apply(source, declarations, admitted)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("declarations", type=Path)
    args = parser.parse_args()
    print(stable(reviews(args.capture, read(args.declarations))).decode(), end="")


if __name__ == "__main__":
    main()
