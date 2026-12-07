"""Opt-in, action-specific answer edits for the source-bound interpreter."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from bench.portfolio_occurrence_binding import (
    BindingError,
    LocatedProposal,
    SourceCatalogue,
    _proposal_payload,
    proposal_request,
)
from bench.portfolio_question_interpreter import (
    MAX_FACTS,
    MAX_RULES,
    Edit,
    Identifier,
    _rationale,
    build_packet,
    select,
)
from bench.portfolio_runtime import Strict

PROTOCOL = "policyproof-action-specific-interpretation-edit-v1"
_OLD_EDIT_INSTRUCTIONS = """Also supply your own proposed answer and conditions. Choose keep if no material edit is warranted.
For a change to existing rationale, copy the exact text to replace. The shared renderer constructs
the edit from source rules. Preserve unaffected guidance. If only local guidance is settled, use local
with exactly one supporting rule and display its stated applicability. A conditional edit retains the
conditions that matter to the answer. Keep unsupported representations visible in unresolved_scope."""
_EDIT_INSTRUCTIONS = """Choose exactly one proposed action. Use {"answer":"keep"} to preserve the answer.
Record relevant evidence for that action in the interpretation's rules.
For yes or no, supply supporting rule IDs and use replace_target only to select an offered baseline
rationale span that needs to change. When replacing an existing yes or no with the opposite answer,
choose its affected span if a rationale exists. Keep unrelated guidance. If no offered span identifies
the affected text, choose keep.
For conditional, append guidance to an existing abstention. Supply rule IDs in support and unknown
fact IDs in conditions. For local, supply the one rule ID supporting useful narrower guidance.
Keep unsupported representations visible in unresolved_scope."""
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_MAX_TARGET_BYTES = 1400


class Keep(Strict):
    answer: Literal["keep"]


class BinaryEdit(Strict):
    answer: Literal["yes", "no"]
    support: Annotated[list[Identifier], Field(min_length=1, max_length=MAX_RULES)]
    replace_target: Annotated[str, Field(pattern=r"^r[1-9][0-9]*$")] | None = None


class ConditionalEdit(Strict):
    answer: Literal["conditional"]
    support: Annotated[list[Identifier], Field(min_length=1, max_length=MAX_RULES)]
    conditions: Annotated[list[Identifier], Field(min_length=1, max_length=MAX_FACTS)]


class LocalEdit(Strict):
    answer: Literal["local"]
    rule: Identifier


class ActionProposal(LocatedProposal):
    proposed: Annotated[Keep | BinaryEdit | ConditionalEdit | LocalEdit, Field(discriminator="answer")]


def rationale_targets(baseline: dict) -> dict[str, str]:
    """Offer uniquely addressable sentences and, when small, the full rationale."""
    rationale = _rationale(baseline)
    offered = dict.fromkeys([*_SENTENCE_END.split(rationale), rationale])
    unique = [text for text in offered if text.strip() and len(text.encode()) <= _MAX_TARGET_BYTES
              and rationale.count(text) == 1]
    return {f"r{index}": text for index, text in enumerate(unique, 1)}


def request(inputs: dict, baseline: dict) -> dict:
    """Prepare the existing quote-binding request with an explicit edit schema."""
    original = proposal_request(inputs, baseline)
    targets = rationale_targets(baseline)
    schema = ActionProposal.model_json_schema()
    domains = [{"type": "string", "enum": list(targets)}] if targets else []
    schema["$defs"]["BinaryEdit"]["properties"]["replace_target"]["anyOf"] = [
        *domains, {"type": "null"}
    ]
    return {
        "instruction": original["instruction"].replace(_OLD_EDIT_INSTRUCTIONS, _EDIT_INSTRUCTIONS),
        "schema": schema,
        "inputs": original["inputs"] | {"rationale_targets": targets},
    }


def edit_payload(edit: Keep | BinaryEdit | ConditionalEdit | LocalEdit, baseline: dict) -> Edit:
    """Translate only typed fields and exact baseline addresses into the existing edit."""
    support, conditions, quote = [], [], None
    if isinstance(edit, BinaryEdit):
        support = edit.support
        if edit.replace_target is not None:
            targets = rationale_targets(baseline)
            if edit.replace_target not in targets:
                raise ValueError("unknown baseline rationale target")
            quote = targets[edit.replace_target]
    elif isinstance(edit, ConditionalEdit):
        support, conditions = edit.support, edit.conditions
    elif isinstance(edit, LocalEdit):
        support = [edit.rule]
    return Edit(answer=edit.answer, support=support, conditions=conditions, replace_quote=quote)


def select_proposal(
    inputs: dict, baseline: dict, raw: object, *, capture_status: str = "present"
) -> dict:
    """Validate action and bindings before reusing the original executor and selector."""
    if capture_status != "present":
        return select(inputs, baseline, raw, capture_status=capture_status)
    try:
        proposal = ActionProposal.model_validate(raw)
    except ValidationError:
        return select(inputs, baseline, None, capture_status="invalid") | {
            "contract": PROTOCOL, "contract_failure": "action_proposal_schema"
        }
    try:
        edit = edit_payload(proposal.proposed, baseline)
        payload = _proposal_payload(SourceCatalogue(build_packet(inputs, baseline)), proposal)
    except BindingError as error:
        return select(inputs, baseline, None, capture_status="invalid") | {
            "contract": PROTOCOL, "binding_failure": error.reason
        }
    except ValueError as error:
        return select(inputs, baseline, None, capture_status="invalid") | {
            "contract": PROTOCOL, "contract_failure": str(error)
        }
    payload["proposed"] = edit.model_dump()
    return select(inputs, baseline, payload) | {"contract": PROTOCOL}
