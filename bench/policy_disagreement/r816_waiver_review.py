"""Recover redundant direct Cedar waivers with a finite preservation check."""

import argparse
from pathlib import Path

from . import r89_source_alternatives as targets
from . import r814_structured_capture as capture
from . import r814_structured_review as structured
from .authoring import parse_json
from .r88_context import PROFILES
from .study import digest, read, stable

PROTOCOL = "policyproof-r816-certified-direct-waiver-v1"


def _has_direct_bindings(submitted, compiled):
    return (
        compiled.frame.references.keys() == compiled.required_targets.keys()
        and all(
            scope["kind"] == "global" or scope["target"]["kind"] == "direct"
            for scope in (row["scope"] for row in submitted["barriers"])
        )
        and all(row["target"]["kind"] == "direct" for row in submitted["waivers"])
    )


def _clearance_profiles(compiled, *, approval_only=False):
    cleared = {key: set() for key in compiled.barrier_ids}
    for waiver in compiled.frame.waivers:
        if approval_only and waiver.when.terms.get("approved") is not True:
            continue
        profiles = targets.matching(waiver.when)
        for key in compiled.required_targets[waiver.reference]:
            cleared[key].update(profiles)
    return cleared


def _certificates(compiled):
    grants = {row.key: targets.matching(row.when) for row in compiled.frame.grants}
    cleared = _clearance_profiles(compiled, approval_only=True)
    certificates = []
    for index, barrier in enumerate(compiled.frame.barriers):
        if not isinstance(barrier.scope, targets.LocalScope):
            continue
        if barrier.when.terms.get("approved") is not False or not cleared[barrier.key]:
            continue
        terms = dict(barrier.when.terms)
        del terms["approved"]
        relaxed = barrier.when.model_copy(update={"terms": terms})
        newly_active = targets.matching(relaxed) - targets.matching(barrier.when)
        affected = {
            key: sorted(grants[key] & newly_active)
            for key in compiled.required_targets[barrier.scope.reference]
        }
        if any(affected.values()) and all(
            cleared[barrier.key].issuperset(profiles) for profiles in affected.values()
        ):
            certificates.append(
                {
                    "barrier": barrier.key,
                    "barrier_index": index,
                    "newly_active_profiles_by_grant": affected,
                }
            )
    return certificates


def _direct_decision_vector(compiled):
    """Evaluate fixed bindings even when their clearance triggers are disjoint."""
    grants = {row.key: targets.matching(row.when) for row in compiled.frame.grants}
    cleared = _clearance_profiles(compiled)
    for barrier in compiled.frame.barriers:
        affected = (
            compiled.required_targets[barrier.scope.reference]
            if isinstance(barrier.scope, targets.LocalScope)
            else compiled.grant_ids
        )
        blocked = targets.matching(barrier.when) - cleared[barrier.key]
        for key in affected:
            grants[key].difference_update(blocked)
    permitted = set().union(*grants.values())
    return "".join("1" if index in permitted else "0" for index in range(len(PROFILES)))


def admit(raw, issued, *, limit=targets.MAX_ASSIGNMENTS):
    """Retry an empty structured review only with certified equivalent conditions."""
    original, compiled = structured.admit(raw, issued, limit=limit)
    if original["status"] != "empty" or compiled is None:
        return original, compiled

    envelope = parse_json(raw)
    submitted = envelope["response"]["frame"]
    if not _has_direct_bindings(submitted, compiled):
        return original, compiled
    certificates = _certificates(compiled)
    if not certificates:
        return original, compiled

    for certificate in certificates:
        row = submitted["barriers"][certificate["barrier_index"]]
        row["when"]["terms"]["approved"] = None
    normalized, recovered = structured.admit(stable(envelope), issued, limit=limit)
    if normalized["status"] != "complete":
        return original, compiled
    original_vector = _direct_decision_vector(compiled)
    if normalized["enumeration"]["alternatives"].keys() != {original_vector}:
        return original, compiled

    return normalized | {
        "response_sha256": original["response_sha256"],
        "normalization": {
            "protocol": PROTOCOL,
            "original_status": original["status"],
            "original_semantic_reply_sha256": original["semantic_reply_sha256"],
            "normalized_response_sha256": normalized["response_sha256"],
            "checked_profiles": len(PROFILES),
            "decision_vector_sha256": digest(original_vector.encode()),
            "certificates": certificates,
        },
    }, recovered


def reviews(root):
    """Apply certified admission to the original bytes in an attested R8.14 seal."""
    results = capture.reviews(root)
    for slot, row in results.items():
        if row["status"] != "empty" or (binding := row.get("binding")) is None:
            continue
        folder = root / slot
        issued = read(folder / "packet.json")
        raw = (folder / binding["attempt"] / "first-message.bin").read_bytes()
        if (
            digest(raw) != binding["response_sha256"]
            or digest(stable(issued)) != binding["packet_sha256"]
        ):
            raise ValueError(f"attested packet or reply changed for {slot}")
        admitted, _ = admit(raw, issued)
        results[slot] = row | admitted
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    print(stable(reviews(args.capture)).decode(), end="")


if __name__ == "__main__":
    main()
