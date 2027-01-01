"""Ground Cedar grant categories in explicit, source-bound declarations."""

import re
from collections import Counter
from typing import Annotated

from app.dsl.ast import FrozenModel
from pydantic import Field, StrictBool

from . import r88_reader_contract as reader
from . import r89_source_alternatives as targets
from . import r814_structured_review as structured
from . import r816_waiver_review as waivers
from .authoring import parse_json
from .study import digest, stable

PROTOCOL = "policyproof-r818-declared-category-review-v1"
INSTRUCTIONS = (
    " An operator has declared the document category for specific grant clauses. "
    "Use each declared restricted value for the single grant whose first citation is that sentence. "
    "If a declaration could name several grants, record the sentence as unresolved. "
    "Preserve the grant's other conditions. "
    "These declarations apply to grants. Interpret restrictions and waivers from their source clauses."
)


class GrantCategory(FrozenModel):
    sentence_id: reader.Text
    phrase: reader.Text
    restricted: StrictBool


class CategoryDeclarations(FrozenModel):
    source_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    grants: tuple[GrantCategory, ...]


def checked_declarations(source, declarations):
    """Bind each declared grant condition to the exact source and quoted phrase."""
    manifest = CategoryDeclarations.model_validate(declarations)
    if manifest.source_sha256 != digest(source.encode()):
        raise ValueError("category declarations belong to a different source")
    inventory = reader.sentence_inventory(source)
    by_sentence = {}
    for item in manifest.grants:
        if item.sentence_id in by_sentence:
            raise ValueError(f"duplicate category declaration for {item.sentence_id}")
        sentence = inventory.get(item.sentence_id)
        quote = rf"(?<!\w){re.escape(item.phrase)}(?!\w)"
        if sentence is None or re.search(quote, sentence["text"]) is None:
            raise ValueError(
                f"declared category phrase is absent from its issued sentence: {item.sentence_id}"
            )
        by_sentence[item.sentence_id] = item.model_dump(mode="json")
    return {
        "source_sha256": manifest.source_sha256,
        "grants": [by_sentence[key] for key in sorted(by_sentence)],
    }


def packet(source, slot, capture_id, *, declarations):
    issued = structured.packet(source, slot, capture_id)
    return issued | {
        "protocol": PROTOCOL,
        "instructions": issued["instructions"] + INSTRUCTIONS,
        "category_declarations": checked_declarations(source, declarations),
    }


def _grant_bindings(grants, declarations):
    uses, bindings, issues = Counter(), [], []
    for index, grant in enumerate(grants):
        condition = grant["when"]
        anchors = sorted(declarations.keys() & set(condition["sentence_ids"]))
        if not anchors:
            continue
        uses.update(anchors)
        values = {declarations[key] for key in anchors}
        entry = {"grant": f"grant/{index + 1}", "sentence_ids": anchors}
        if len(values) != 1:
            issues.append(entry | {"reason": "conflicting_category_declarations"})
            continue
        if anchors != condition["sentence_ids"][:1]:
            issues.append(entry | {"reason": "category_declaration_requires_unique_grant_anchor"})
            continue
        (declared,) = values
        supplied = condition["terms"]["restricted"]
        if supplied is not None and supplied != declared:
            issues.append(
                entry
                | {
                    "reason": "review_conflicts_with_category_declaration",
                    "declared_restricted": declared,
                    "reviewed_restricted": supplied,
                }
            )
            continue
        bindings.append((index, entry | {"restricted": declared, "reviewed_restricted": supplied}))
    for anchor in sorted(declarations):
        if uses[anchor] == 0:
            issues.append({"reason": "declared_grant_missing", "sentence_ids": [anchor]})
        elif uses[anchor] > 1:
            issues.append({"reason": "declared_grant_ambiguous", "sentence_ids": [anchor]})
    return bindings, issues


def admit(raw, issued, *, limit=targets.MAX_ASSIGNMENTS):
    """Apply only declared grant conditions and preserve the original reply binding."""
    source, slot, capture_id = (issued[key] for key in ("source", "reviewer", "capture_id"))
    declarations = issued.get("category_declarations")
    if issued != packet(source, slot, capture_id, declarations=declarations):
        raise ValueError("category review packet changed")
    receipt = {
        "protocol": PROTOCOL,
        "packet_sha256": digest(stable(issued)),
        "response_sha256": digest(raw),
        "category_declarations_sha256": digest(stable(declarations)),
    }
    base_packet = structured.packet(source, slot, capture_id)
    original, compiled = structured.admit(raw, base_packet, limit=limit)
    if compiled is None:
        return original | receipt, compiled

    envelope = parse_json(raw)
    grants = envelope["response"]["frame"]["grants"]
    categories = {item["sentence_id"]: item["restricted"] for item in declarations["grants"]}
    bindings, issues = _grant_bindings(grants, categories)
    grounding = {"original_status": original["status"]}
    if issues:
        return original | receipt | {
            "status": "incomplete",
            "enumeration": original["enumeration"] | {"status": "incomplete", "alternatives": {}},
            "category_grounding": grounding | {"issues": issues},
        }, None

    changes = [item for item in bindings if item[1]["reviewed_restricted"] is None]
    for index, item in changes:
        grants[index]["when"]["terms"]["restricted"] = item["restricted"]
    grounded = stable(envelope) if changes else raw
    result, compiled = waivers.admit(grounded, base_packet, limit=limit)
    return result | receipt | {
        "category_grounding": grounding
        | {
            "grounded_response_sha256": digest(grounded),
            "bindings": [item for _, item in bindings],
        },
    }, compiled
