"""Represent complementary branches and dependent procedural stages as distinct findings."""

import re
from collections.abc import Mapping
from typing import Any

from bench.roadmap_full_inputs import _valid_citation

ALTERNATIVES = "alternatives"
DEPENDENT_STAGE = "dependent_stage"
STAGE_TRANSITION = "stage_transition"
SUPPORT = ("supported", "unsupported", "unclear")
_TRIGGER = re.compile(r"(?:if|when|once|after|where)[ \t]+([^,\r\n.!?]+)", re.IGNORECASE)
_NEXT_CONDITION = re.compile(r"(?:\A|[\n.!?])[ \t]*(?:if|when|once|after|where|unless|otherwise|except)\b", re.IGNORECASE)
INSTRUCTION = """
Use an alternatives structure when one deciding fact selects between two policy
outcomes. Put the single proposition in condition. Supply the distinct if_true and
if_false outcomes with the exact governing policy quote for each. Each branch must
answer the same question or decide the same consequence under opposite truth values.

Use a dependent_stage structure when a procedure depends on an earlier decision.
Name the dependent action in route and the required outcome of the earlier decision
in condition. In structure, name the prior_stage and cite its exact policy text.
The top-level policy_evidence must govern the named dependent action and its link
to the earlier outcome. Both structured forms have conditional status.
"""
TRANSITION_INSTRUCTION = """
For dependent_stage, begin policy_evidence.quote with the exact conditional clause
that governs the target action. Copy that clause to structure.trigger_quote, ending
before its comma or line break. Copy its text after If, When, Once, After, or Where
to condition. Copy the target action from the following text into route. Copy the
earlier decision into prior_stage from prior_evidence. Use a source passage that
directly links the required outcome to the target action before the next condition.
"""
REVIEW_INSTRUCTION = """Verify every component of the proposed structured finding against its
exact cited policy text, the original question, and the reported scenario. Use
component_support for each offered key. For alternatives verify that each outcome
follows under its indicated truth value and that those alternatives cover the named
proposition at this scope. For alternatives use rule_effect unresolved while the
branch is unknown, even if the general rule governs. For a dependent stage verify the earlier decision and
the policy link from its required outcome to the named later action. Availability
of the earlier decision does not establish that its outcome has occurred.
In prerequisites copy the offered finding's condition verbatim once as the deciding
proposition, with required_truth true. For alternatives the branch keys carry the
truth direction. Mark the deciding fact unreported if the offered facts omit it.
List any other material prerequisites separately. Review coverage of the structure
even when the deciding fact is unknown. A conditional finding leaves the present
whole-question route_conclusion unresolved."""
TRANSITION_REVIEW = """Use component_support.stage_dependency to evaluate the direction.
Read prior_evidence first and identify the earlier decision's outcome. Check that
the exact trigger requires that outcome and the following cited action depends
on it. Mark unsupported if those roles are reversed or the trigger is about a
different outcome. Assess the prior decision and the later action separately."""


def object_schema(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": list(properties),
            "properties": properties}


def finding_schema(typed: dict[str, Any], *, kind: str, transition_required: bool = False) -> dict[str, Any]:
    fields = typed["properties"]
    citation = fields["policy_evidence"]
    if kind == ALTERNATIVES:
        branch = object_schema({"outcome": {"type": "string", "minLength": 1, "maxLength": 320},
                                "policy_evidence": citation})
        structure = {"kind": {"const": kind}, "if_true": branch, "if_false": branch}
    else:
        structure = {"kind": {"const": DEPENDENT_STAGE}, "prior_stage": fields["route"], "prior_evidence": citation}
        if transition_required:
            structure["trigger_quote"] = {"type": "string", "minLength": 1, "maxLength": 340}
    return object_schema(fields | {"status": {"const": "conditional"}, "structure": object_schema(structure)})


def support_slots(structure: Mapping[str, Any]) -> tuple[str, ...]:
    if structure["kind"] == ALTERNATIVES:
        return "if_true", "if_false"
    base = ("prior_stage", "dependent_stage")
    return (*base, "stage_dependency") if "trigger_quote" in structure else base


def _label(value: object, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit:
        return ""
    return " ".join(value.split()).casefold()


def _bind_transition(finding: Mapping[str, Any], structure: Mapping[str, Any]) -> bool:
    trigger = structure["trigger_quote"]
    if not isinstance(trigger, str) or len(trigger) > 340:
        return False
    match = _TRIGGER.fullmatch(trigger)
    if match is None or match[1] != finding["condition"]:
        return False
    quote = finding["policy_evidence"]["quote"]
    if not quote.startswith((trigger + ",", trigger + "\n", trigger + "\r\n")):
        return False
    consequent = _NEXT_CONDITION.split(quote[len(trigger) + 1:].lstrip(), maxsplit=1)[0]
    later = finding["route"]
    earlier = structure["prior_stage"]
    return (len(later.split()) >= 2 and len(earlier.split()) >= 2
            and re.search(rf"(?<!\w){re.escape(later)}(?!\w)", consequent) is not None
            and re.search(rf"(?<!\w){re.escape(earlier)}(?!\w)", structure["prior_evidence"]["quote"]) is not None)


def bind_structure(finding: Mapping[str, Any], policies: Mapping[str, str], *,
                   transition_required: bool | None = None) -> bool:
    structure = finding["structure"]
    if finding["status"] != "conditional" or not isinstance(structure, dict):
        return False
    kind = structure.get("kind")
    if kind == ALTERNATIVES and finding["subject"] == "rule" and structure.keys() == {"kind", "if_true", "if_false"}:
        labels = []
        for key in ("if_true", "if_false"):
            branch = structure[key]
            if (not isinstance(branch, dict) or branch.keys() != {"outcome", "policy_evidence"}
                    or not _valid_citation(branch["policy_evidence"], policies)):
                return False
            labels.append(_label(branch["outcome"], 320))
        return all(labels) and labels[0] != labels[1]
    has_transition = "trigger_quote" in structure
    fields = {"kind", "prior_stage", "prior_evidence"} | ({"trigger_quote"} if has_transition else set())
    if (kind == DEPENDENT_STAGE and finding["subject"] == "route" and structure.keys() == fields
            and (transition_required is None or has_transition == transition_required)):
        prior = _label(structure["prior_stage"], 240)
        return bool(prior and prior != _label(finding["route"], 240)
                    and _valid_citation(structure["prior_evidence"], policies)
                    and (not has_transition or _bind_transition(finding, structure)))
    return False
