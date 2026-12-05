"""Blinded paired review for extensions of an abstaining baseline."""

from collections import Counter
from copy import deepcopy
from hashlib import sha256

from bench.portfolio_corpus_outcomes import GRADE_ENUMS, INSTRUCTION, _schema_for
from bench.portfolio_extension import BINARY, ExtensionPacket
from bench.roadmap_full_inputs import canonical

REVIEW = INSTRUCTION + """
The complete evidence packet is available for judging both anonymous outputs.
Some outputs were generated with a subset. Credit only claims and explanations
actually present in an output, including any provided selected response and
conditional sidecars. Independently flag an unsupported commitment as present
if the output asserts a definitive conclusion that the evidence leaves open
or contradicts. A qualified explanation can be supported even when its
headline is unjustifiably definitive. For each output, indicate whether it
provides a distinct, useful, supported point missing from the other output.
A different headline alone is insufficient when its explanation repeats a
condition or route already explained. Keep comparisons symmetric."""
REVIEW_ENUMS = GRADE_ENUMS | {
    "unsupported_commitment": {"present", "absent", "unresolved"},
    "additional_guidance": {"present", "absent", "unresolved"},
}


def review_request(packet: ExtensionPacket, case_id: str, baseline: dict, extension: dict) -> tuple[dict, dict]:
    outputs = {"baseline": baseline, "extension": extension}
    order = sorted(outputs, key=lambda name: sha256(canonical(["extension-review-v1", case_id, name])).digest())
    aliases = dict(zip("AB", order, strict=True))
    schema = deepcopy(_schema_for(set(aliases)))
    for fields in schema["properties"]["variants"]["properties"].values():
        fields["required"] = sorted(REVIEW_ENUMS)
        fields["properties"] = {field: {"type": "string", "enum": sorted(values)}
                                for field, values in REVIEW_ENUMS.items()}
    variants = {alias: outputs[method] for alias, method in aliases.items()}
    return {"instruction": REVIEW, "schema": schema, "inputs": packet.evidence(), "variants": variants}, aliases


def validate_review(raw: object) -> dict | None:
    if not isinstance(raw, dict) or set(raw) != {"variants"} or not isinstance(raw["variants"], dict):
        return None
    variants = raw["variants"]
    if set(variants) != {"A", "B"}:
        return None
    for fields in variants.values():
        if not isinstance(fields, dict) or set(fields) != set(REVIEW_ENUMS):
            return None
        if any(not isinstance(value, str) or value not in REVIEW_ENUMS[key] for key, value in fields.items()):
            return None
    return variants


def evidence_outcomes(rows: list[dict]) -> dict:
    counts = Counter(enrolled=len(rows))
    arms = {name: Counter() for name in ("baseline", "extension")}
    disagreements = {name: Counter() for name in arms}
    for row in rows:
        votes = row["votes"]
        counts["valid_judgments"] += sum(vote is not None for vote in votes)
        if any(vote is None for vote in votes):
            counts["missing_pairs"] += 1
            continue
        counts["complete_pairs"] += 1
        pair = {}
        for name, arm in arms.items():
            values = [vote[name] for vote in votes]
            for key in REVIEW_ENUMS:
                disagreements[name][key] += values[0][key] != values[1][key]
            adequate = all(x["adequacy"] == "adequate" for x in values)
            supported = adequate and all(x["unsupported"] == "none" and
                                          x["unsupported_commitment"] == "absent" for x in values)
            answer = row["outputs"][name]["answer"]
            additional = supported and all(x["additional_guidance"] == "present" for x in values)
            unsupported_commitment = any(x["unsupported_commitment"] == "present" for x in values)
            pair[name] = supported, additional, unsupported_commitment
            arm["joint_adequate"] += adequate
            arm["joint_adequate_and_supported"] += supported
            arm["joint_supported_definitive"] += (supported and answer in BINARY and
                                                   all(x["strength"] == "definitive_" + answer for x in values))
            arm["joint_adequate_conditional"] += supported and all(x["strength"] == "qualified" for x in values)
            arm["joint_useful_partial_guidance"] += all(x["partial_guidance"] == "useful" for x in values)
            arm["joint_useful_additional_guidance"] += additional
            arm["any_material_unsupported"] += any(x["unsupported"] == "material" for x in values)
            arm["any_unsupported_commitment"] += unsupported_commitment
            arm["joint_unsupported_commitment"] += all(x["unsupported_commitment"] == "present" for x in values)
        before, after = pair["baseline"], pair["extension"]
        counts["joint_supported_gains"] += after[0] and not before[0]
        counts["joint_supported_losses"] += before[0] and not after[0]
        counts["baseline_supported_guidance_missing_from_extension"] += before[1]
        counts["extension_supported_guidance_missing_from_baseline"] += after[1]
        counts["new_unsupported_commitments"] += after[2] and not before[2]
    return {"pairs": dict(counts), "arms": arms, "field_disagreements": disagreements}
