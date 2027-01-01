"""Resolve an invalid approval waiver locator from explicit local source evidence."""

import argparse
import re
from copy import deepcopy
from pathlib import Path

from . import r88_reader_contract as reader
from . import r89_source_alternatives as targets
from . import r812_frame_inline as locators
from . import r812_frame_inline_targets as inline
from . import r825_vacuous_target_review as prior
from .authoring import DECODER, parse_json
from .study import digest, stable

PROTOCOL = "policyproof-r827-source-bound-waiver-locator-v1"
INVALID_PHRASE = "the target phrase does not occur in its cited source"
INVALID_LOCATOR = "source locator is missing or ambiguous:"
GRANT_NAME = r"[a-z]+(?:[ -][a-z]+)*? grant"
APPROVAL = r"(?:temporary )?approval (?:waives|clears|lifts)"
NAMED_WAIVER = re.compile(
    rf"{APPROVAL} the (?P<kind>bar|ownership restriction) on the (?P<name>{GRANT_NAME})\.",
    re.IGNORECASE,
)
GROUP_WAIVER = re.compile(
    rf"{APPROVAL} that suspension restriction on both (?P<action>reading|editing) grants\.",
    re.IGNORECASE,
)
NAMED_BAR = re.compile(
    rf"(?:(?:members|owners) are|(?P<ownership>a requester who does not own the [a-z]+) is) "
    rf"barred from using the (?P<name>{GRANT_NAME})(?: to (?:read|edit) "
    r"(?:restricted|unrestricted) [a-z]+(?: [a-z]+)?)?\.",
    re.IGNORECASE,
)
GROUP_BAR = re.compile(
    rf"suspension bars use of both the (?P<first>{GRANT_NAME}) and the (?P<second>{GRANT_NAME})\.",
    re.IGNORECASE,
)
GRANT_LABEL = re.compile(
    rf"\b(?:may|can) (?P<action>read|edit) [^.?!]+? (?:through|under) (?:the|an?) (?P<name>{GRANT_NAME})\.$",
    re.IGNORECASE,
)


def _typed_frame(frame):
    semantic = deepcopy(frame)
    for kind in ("grants", "barriers", "waivers"):
        for rule in semantic[kind]:
            terms = rule["when"]["terms"]
            rule["when"]["terms"] = {
                key: value for key, value in terms.items() if value is not None
            }
    return inline.InlineFrame.model_validate(semantic)


def _lookup(locator, rules):
    try:
        return locators.resolve(locator, rules)
    except ValueError:
        return None


def _selected(references, rules):
    indices = {_lookup(locator, rules) for locator in references}
    return indices if None not in indices and len(indices) == len(references) else None


def _antecedent(inventory, anchor):
    paragraph = anchor.rpartition(".")[0]
    prior_sentences = [
        key
        for key, row in inventory.items()
        if key.rpartition(".")[0] == paragraph and row["end"] <= inventory[anchor]["start"]
    ]
    source = inventory[anchor]["text"]
    if waiver := NAMED_WAIVER.fullmatch(source):
        name = waiver["name"].casefold()
        mentions = [
            key
            for key, row in inventory.items()
            if key != anchor
            and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", row["text"], re.IGNORECASE)
            and GRANT_LABEL.search(row["text"]) is None
        ]
        if len(mentions) != 1 or mentions[0] not in prior_sentences:
            return None
        (restriction,) = mentions
        bar = NAMED_BAR.fullmatch(inventory[restriction]["text"])
        if (
            bar
            and bar["name"].casefold() == name
            and (waiver["kind"].casefold() == "bar" or bar["ownership"] is not None)
        ):
            return restriction, (name,), None, "explicit_named_local_restriction"
    elif (waiver := GROUP_WAIVER.fullmatch(source)) and prior_sentences:
        candidates = [
            (key, bar)
            for key in prior_sentences
            if (bar := GROUP_BAR.fullmatch(inventory[key]["text"])) is not None
        ]
        if len(candidates) == 1 and candidates[0][0] == prior_sentences[-1]:
            restriction, bar = candidates[0]
            names = {bar["first"].casefold(), bar["second"].casefold()}
            duplicate = any(
                sentence != restriction
                and (other := GROUP_BAR.fullmatch(row["text"])) is not None
                and {other["first"].casefold(), other["second"].casefold()} == names
                for sentence, row in inventory.items()
            )
            if len(names) == 2 and not duplicate:
                action = waiver["action"].casefold().removesuffix("ing")
                return restriction, tuple(sorted(names)), action, "adjacent_named_suspension_group"
    return None


def _scope_binding(frame, inventory, restriction, names, action):
    candidates = [
        i for i, barrier in enumerate(frame.barriers) if restriction in barrier.when.sentence_ids
    ]
    if len(candidates) != 1:
        return None
    (barrier_index,) = candidates
    barrier = frame.barriers[barrier_index]
    if barrier.when.sentence_ids != (restriction,) or not isinstance(
        barrier.scope, inline.LocalScope
    ):
        return None
    target = barrier.scope.target
    if not isinstance(target, inline.RuleTarget) or target.evidence.sentence_ids != (restriction,):
        return None
    if action and barrier.when.terms.get("suspended") is not True:
        return None
    named_grants = {}
    for name in names:
        labels = [
            (key, label["action"].casefold())
            for key, row in inventory.items()
            if (label := GRANT_LABEL.search(row["text"])) is not None
            and label["name"].casefold() == name
        ]
        if len(labels) != 1:
            return None
        ((anchor, source_action),) = labels
        if inventory[anchor]["end"] > inventory[restriction]["start"]:
            return None
        grants = [i for i, grant in enumerate(frame.grants) if anchor in grant.when.sentence_ids]
        if len(grants) != 1:
            return None
        (index,) = grants
        when = frame.grants[index].when
        if (
            when.sentence_ids != (anchor,)
            or when.action != source_action
            or (action and action != source_action)
        ):
            return None
        named_grants[index] = anchor
    if _selected(target.rules, frame.grants) != named_grants.keys():
        return None
    return barrier_index, named_grants


def _supported_quote(phrase, inventory, anchor, restriction):
    if phrase is None or len(phrase.split()) < 2 or phrase in inventory[restriction]["text"]:
        return None
    variants = (phrase, "that " + phrase[4:]) if phrase.startswith("the ") else (phrase,)
    matches = [
        (sentence, variant)
        for variant in variants
        for sentence, row in inventory.items()
        for _ in re.finditer(rf"(?<!\w){re.escape(variant)}(?!\w)", row["text"])
    ]
    if len(matches) == 1 and matches[0][0] == anchor:
        quote = matches[0][1]
        prefix = re.match(rf"{APPROVAL} ", inventory[anchor]["text"], re.IGNORECASE)
        if prefix and re.search(
            rf"(?<!\w){re.escape(quote)}(?!\w)", inventory[anchor]["text"][prefix.end() :]
        ):
            return quote
    return None


def _reference_evidence(target, frame, inventory, anchor, restriction, grant_indices, error):
    if isinstance(target, locators.BarrierTarget):
        if (
            error != INVALID_PHRASE
            or target.excludes
            or target.single_target is not None
            or target.sentence_ids != (restriction,)
        ):
            return None
        quote = _supported_quote(target.phrase, inventory, anchor, restriction)
        return {"verified_quote": quote} if quote is not None else None
    if isinstance(target, inline.RuleTarget) and (
        target.evidence.sentence_ids == (anchor,)
        and error
        in {
            f"BarrierTarget direct: {INVALID_LOCATOR} {locator.sentence_id}"
            for locator in target.rules
        }
        and {locator.sentence_id for locator in target.rules}.isdisjoint(
            barrier.when.sentence_ids[0] for barrier in frame.barriers
        )
        and _selected(target.rules, frame.grants) == grant_indices
    ):
        return {}
    if (
        isinstance(target, inline.SharedUse)
        and target.evidence.sentence_ids == (anchor,)
        and error == f"{INVALID_LOCATOR} {target.use.sentence_id}"
    ):
        index = _lookup(target.use, frame.grants)
        if (
            _lookup(target.use, frame.waivers) is None
            and index is not None
            and grant_indices == {index}
        ):
            return {}
    return None


def _proposal(frame, inventory, error):
    if len(frame["waivers"]) != 1 or frame["unresolved"]:
        return None
    typed = _typed_frame(frame)
    (waiver,) = typed.waivers
    if waiver.when.terms != {"approved": True} or len(waiver.when.sentence_ids) != 1:
        return None
    (anchor,) = waiver.when.sentence_ids
    if anchor not in inventory or (antecedent := _antecedent(inventory, anchor)) is None:
        return None
    restriction, names, action, pattern = antecedent
    if (binding := _scope_binding(typed, inventory, restriction, names, action)) is None:
        return None
    barrier, grant_anchors = binding
    if waiver.when.action != "any" and any(
        typed.grants[index].when.action != waiver.when.action for index in grant_anchors
    ):
        return None
    evidence = _reference_evidence(
        waiver.target, typed, inventory, anchor, restriction, grant_anchors.keys(), error
    )
    if evidence is None:
        return None
    locator = inline.rule_locators(typed.barriers)[barrier]
    target = {
        "kind": "direct",
        "rules": [locator.model_dump(mode="json")],
        "evidence": {
            "sentence_ids": [anchor, restriction],
            "reason": "The approval clause identifies this local restriction by its named grant scope.",
        },
    }
    return target, evidence | {
        "pattern": pattern,
        "waiver_anchor": anchor,
        "restriction_anchor": restriction,
        "grant_anchors": sorted(grant_anchors.values()),
        "evidence_spans": {
            key: inventory[key] for key in (anchor, restriction, *grant_anchors.values())
        },
    }


def _repairable(result):
    error = result.get("error", "")
    return result["status"] == "invalid" and (error == INVALID_PHRASE or INVALID_LOCATOR in error)


def _recover(raw, issued, original, limit):
    try:
        envelope = parse_json(raw)
        frame = envelope["response"]["frame"]
        proposal = _proposal(frame, reader.sentence_inventory(issued["source"]), original["error"])
    except (ValueError, RecursionError):
        return original, None
    if proposal is None:
        return original, None
    target, proof = proposal
    waiver = frame["waivers"][0]
    previous_target = waiver["target"]
    waiver["target"] = target
    resolved_raw = stable(envelope)
    resolved, compiled = prior.admit(resolved_raw, issued, limit=limit)
    if resolved["status"] != "complete":
        return original, None
    if resolved["packet_sha256"] != original["packet_sha256"] or resolved[
        "response_sha256"
    ] != digest(resolved_raw):
        raise ValueError("waiver resolution lost its packet or candidate response binding")
    return resolved | {
        "response_sha256": original["response_sha256"],
        "waiver_resolution": {
            "protocol": PROTOCOL,
            "original_status": original["status"],
            "original_error": original["error"],
            "original_semantic_reply_sha256": original["semantic_reply_sha256"],
            "resolved_response_sha256": resolved["response_sha256"],
            "resolved_semantic_reply_sha256": resolved["semantic_reply_sha256"],
            "original_target": previous_target,
            "resolved_target": target,
            "source_proof": proof,
        },
    }, compiled


def admit(raw, issued, *, limit=targets.MAX_ASSIGNMENTS):
    """Admit a uniquely grounded waiver repair through the established verifier."""
    original, compiled = prior.admit(raw, issued, limit=limit)
    if _repairable(original):
        return _recover(raw, issued, original, limit)
    return original, compiled


def reviews(root):
    """Apply source-bound resolution to an attested structured capture."""
    root = Path(root)
    results = prior.reviews(root)
    for slot, row in results.items():
        if not _repairable(row) or (binding := row.get("binding")) is None:
            continue
        folder = root / slot
        packet = (folder / "packet.json").read_bytes()
        raw = (folder / binding["attempt"] / "first-message.bin").read_bytes()
        if digest(packet) != binding["packet_sha256"] or digest(raw) != binding["response_sha256"]:
            raise ValueError(f"attested packet or reply changed for {slot}")
        admitted, _ = _recover(
            raw, DECODER.decode(packet.decode("utf-8")), row, targets.MAX_ASSIGNMENTS
        )
        results[slot] = row | admitted
        if "waiver_resolution" in admitted:
            results[slot].pop("error", None)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    print(stable(reviews(args.capture)).decode(), end="")


if __name__ == "__main__":
    main()
