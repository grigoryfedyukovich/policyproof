"""Report source-bound Cedar grant eligibility findings alongside admission."""

import argparse
import re
from pathlib import Path
from typing import Annotated

from app.dsl.ast import FrozenModel
from pydantic import Field, StrictBool

from . import r88_reader_contract as reader
from . import r89_source_alternatives as targets
from . import r818_category_capture as capture
from . import r818_category_review as review
from .authoring import DECODER
from .r8_clauses import Action
from .r89_grant_qualifier_guard import effective_route
from .study import digest, read, stable
from .witness import cedar_domain

PROTOCOL = "policyproof-r821-grant-activity-diagnostic-v1"


class GrantActivity(FrozenModel):
    sentence_id: reader.Text
    phrase: reader.Text
    action: Action
    suspended: StrictBool


class ActivityDeclarations(FrozenModel):
    source_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    grants: tuple[GrantActivity, ...]


def checked_declarations(source, declarations):
    """Validate operator declarations against the exact quoted source sentences."""
    manifest = ActivityDeclarations.model_validate(declarations)
    if manifest.source_sha256 != digest(source.encode()):
        raise ValueError("activity declarations belong to a different source")
    inventory = reader.sentence_inventory(source)
    by_sentence = {}
    for grant in manifest.grants:
        if grant.sentence_id in by_sentence:
            raise ValueError(f"duplicate activity declaration for {grant.sentence_id}")
        sentence = inventory.get(grant.sentence_id)
        phrase = rf"(?<!\w){re.escape(grant.phrase)}(?!\w)"
        if sentence is None or re.search(phrase, sentence["text"]) is None:
            raise ValueError(
                f"declared activity phrase is absent from its issued sentence: {grant.sentence_id}"
            )
        by_sentence[grant.sentence_id] = grant.model_dump(mode="json")
    return {
        "source_sha256": manifest.source_sha256,
        "grants": [by_sentence[sentence_id] for sentence_id in sorted(by_sentence)],
    }


def _observe(reading, bound, declaration, domain):
    sentence = declaration["sentence_id"]
    action = declaration["action"]
    required = declaration["suspended"]
    entry = {"sentence_id": sentence, "action": action, "required_suspended": required}
    cited = [
        index for index, grant in enumerate(reading.grants) if sentence in grant.when.sentence_ids
    ]
    if len(cited) != 1 or reading.grants[cited[0]].when.sentence_ids[0] != sentence:
        return entry | {"state": "unbound"}

    (index,) = cited
    grant = reading.grants[index]
    entry["grant"] = grant.key
    if action not in {"any", grant.when.action}:
        return entry | {"state": "action_mismatch"}

    submitted = grant.when.terms.get("suspended")
    entry["submitted_suspended"] = submitted
    if submitted == required:
        return entry | {"state": "matched"}

    route = effective_route(bound, bound.grants[index])
    violations = [
        profile_index
        for profile_index, (permits, profile) in enumerate(
            zip(domain.table(route), domain.rows, strict=True)
        )
        if permits and profile["suspended"] != required
    ]
    state = "omitted" if submitted is None else "conflicting"
    if not violations:
        state = f"masked_{state}"
    return entry | {
        "state": state,
        "violating_profiles": violations,
        "witness": domain.rows[violations[0]] if violations else None,
    }


def _diagnose(source, manifest, admitted):
    receipt = {
        "protocol": PROTOCOL,
        "declarations_sha256": digest(stable(manifest)),
        "observations": [],
    }
    if not manifest["grants"]:
        return receipt | {"status": "no_declarations"}
    if admitted["status"] != "complete":
        return receipt | {"status": "unavailable"}

    enumeration = admitted["enumeration"]
    if enumeration["source_sha256"] != manifest["source_sha256"]:
        raise ValueError("admitted readings belong to a different source")
    inventory = reader.sentence_inventory(source)
    labels = "\n".join(map(reader.anchor, inventory))
    domain = cedar_domain()
    observations = receipt["observations"]
    for _, decision_class in sorted(enumeration["alternatives"].items()):
        for alternative in decision_class["readings"]:
            binding_sha256 = digest(stable(alternative["bindings"]))
            reading = reader.Reading.model_validate(alternative["reading"])
            bound = reader.compile_reading(reading, reading.name, inventory, labels)
            observations.extend(
                _observe(reading, bound, grant, domain) | {"binding_sha256": binding_sha256}
                for grant in manifest["grants"]
            )
    if not observations:
        raise ValueError("complete admission has no materialized bindings")
    return receipt | {"status": "checked"}


def diagnose(source, declarations, admitted):
    """Compare declarations with every materialized binding from a prior admission."""
    return _diagnose(source, checked_declarations(source, declarations), admitted)


def admit(raw, issued, *, declarations, limit=targets.MAX_ASSIGNMENTS):
    """Run category admission and attach a diagnostic for the operator."""
    source = issued["source"]
    manifest = checked_declarations(source, declarations)
    result, compiled = review.admit(raw, issued, limit=limit)
    return result | {"activity_diagnostic": _diagnose(source, manifest, result)}, compiled


def reviews(root, declarations):
    """Add diagnostics to all results from a re-attested Cedar category capture."""
    root = Path(root)
    results = capture.reviews(root)
    first = next(iter(results))
    packet = (root / first / "packet.json").read_bytes()
    if digest(packet) != results[first]["packet_sha256"]:
        raise ValueError("attested category packet changed during activity review")
    source = DECODER.decode(packet.decode("utf-8"))["source"]
    manifest = checked_declarations(source, declarations)
    return {
        slot: result | {"activity_diagnostic": _diagnose(source, manifest, result)}
        for slot, result in results.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("declarations", type=Path)
    args = parser.parse_args()
    print(stable(reviews(args.capture, read(args.declarations))).decode(), end="")


if __name__ == "__main__":
    main()
