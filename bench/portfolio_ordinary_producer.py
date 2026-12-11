"""Compile one source-linked ordinary reply into the existing interpretation contract."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, ValidationError

from bench.portfolio_interpretation_edit_contract import rationale_targets
from bench.portfolio_occurrence_binding import (
    QUOTE_INSTRUCTION,
    BindingError,
    LocatedFact,
    QuoteRef,
    SourceCatalogue,
)
from bench.portfolio_question_interpreter import (
    MAX_FACTS,
    MAX_RULES,
    Proposition,
    Text,
    build_packet,
    derive,
    select,
    validate,
)
from bench.portfolio_runtime import Strict
from bench.roadmap_full_inputs import canonical

PROTOCOL = "policyproof-ordinary-producer-v1"
PROMPT = """Answer the original question using its scenario and pinned sources. The baseline is an
existing answer, not a source of facts. Propose keep if no material supported change is warranted.
If you cannot bind the answer to the question and source, return status no_supported_binding with
your answer and a short reason. Keep genuinely absent information unknown.

For a bound reply, state the underlying question target and link each rule to it in binding.
Distinguish whole-target permission, eligibility, obligation and outcome from a narrower route.
Give its exact policy evidence, implication direction, result, applicability, requirements and
exceptions. Formulas are lists of alternative conjunctions. Refer to facts by their 1-based
positions: use 1 for the first fact and -1 for its negation. [[]] holds unconditionally and []
never holds. List all genuinely material predicates, including multiple unknowns. Reported facts
need exact scenario quotes. Comparisons need the original operands and literal unit. Necessary
requirements apply to the whole positive target: failing them can imply no, passing them does not
imply yes. A sufficient route that fails does not imply no. Provide exhaustive_source only when
the source explicitly establishes that the listed positive routes exhaust the target.

Propose keep, yes, no, conditional, or local using the evidence above. Support is a list of
1-based rule positions. For a polarity change that replaces an existing yes or no rationale,
choose its affected rationale target. Choose conditional for useful conditions on an abstention,
or local for an independently settled narrower rule. Python computes material unknowns.
Return one object matching the supplied schema."""
Position = Annotated[int, Field(ge=1, le=MAX_RULES)]
Term = Annotated[int, Field(ge=-MAX_FACTS, le=MAX_FACTS)]
Formula = Annotated[list[Annotated[list[Term], Field(max_length=8)]], Field(max_length=8)]
Citations = Annotated[list[QuoteRef], Field(min_length=1, max_length=6)]


class Rule(Strict):
    source: Citations
    scope: Literal["target", "route_implies_target", "local", "ambiguous"]
    binding: Text
    direction: Literal["sufficient", "necessary"]
    result: Literal["yes", "no"]
    applicability: Formula
    requirements: Formula
    exceptions: Formula = Field(default_factory=list)


class Edit(Strict):
    answer: Literal["keep", "yes", "no", "conditional", "local"]
    support: Annotated[list[Position], Field(max_length=MAX_RULES)] = Field(default_factory=list)
    replace_target: Annotated[str, Field(pattern=r"^r[1-9][0-9]*$")] | None = None


class Binding(Strict):
    status: Literal["bound"]
    target: Proposition
    facts: Annotated[list[LocatedFact], Field(max_length=MAX_FACTS)]
    rules: Annotated[list[Rule], Field(min_length=1, max_length=MAX_RULES)]
    exhaustive_source: Citations | None = None
    proposed: Edit


class NoBinding(Strict):
    status: Literal["no_supported_binding"]
    answer: Literal["yes", "no", "abstain"]
    reason: Text


class Reply(Strict):
    result: Annotated[Binding | NoBinding, Field(discriminator="status")]


def request(inputs, baseline):
    packet = SourceCatalogue(build_packet(inputs, baseline))
    return {"instruction": PROMPT + "\n\n" + QUOTE_INSTRUCTION,
            "schema": Reply.model_json_schema(),
            "inputs": packet.wire_packet() | {"rationale_targets": rationale_targets(baseline)}}


def _distinct(items, label):
    if len(set(items)) != len(items):
        raise ValueError(f"duplicate {label}")


def _formula(terms, fact_count):
    output = []
    for clause in terms:
        if any(not 1 <= abs(term) <= fact_count for term in clause):
            raise ValueError("fact position out of range")
        output.append([f"{'!' if term < 0 else ''}f{abs(term)}" for term in clause])
    _distinct([tuple(sorted(clause)) for clause in output], "formula alternative")
    return output


def _compile(packet, baseline, binding):
    if binding.target.ambiguous or any(rule.scope == "ambiguous" for rule in binding.rules):
        raise ValueError("ambiguous_applicability")
    catalogue = SourceCatalogue(packet)

    def citations(entries):
        coordinates = [catalogue.bind(ref)[0].model_dump() for ref in entries]
        _distinct([canonical(span) for span in coordinates], "source occurrence")
        return coordinates

    _distinct([" ".join(fact.description.casefold().split()) for fact in binding.facts], "fact")
    facts = {}
    for index, fact in enumerate(binding.facts, 1):
        data = fact.model_dump()
        if fact.kind == "comparison":
            data["threshold"], = citations([fact.threshold])
        facts[f"f{index}"] = data
    rules, fingerprints = [], []
    for index, rule in enumerate(binding.rules, 1):
        data = rule.model_dump() | {"id": f"r{index}", "route": f"route{index}", "source": citations(rule.source)}
        for field in ("applicability", "requirements", "exceptions"):
            data[field] = _formula(getattr(rule, field), len(facts))
        key = {k: data[k] for k in ("scope", "direction", "result")}
        key["source"] = sorted(canonical(item).decode() for item in data["source"])
        for field in ("applicability", "requirements", "exceptions"):
            key[field] = sorted(sorted(clause) for clause in data[field])
        fingerprints.append(canonical(key))
        rules.append(data)
    _distinct(fingerprints, "rule")
    if binding.exhaustive_source:
        routes = [r["route"] for r in rules if r["result"] == "yes" and r["direction"] == "sufficient"
                  and r["scope"] in {"target", "route_implies_target"}]
        inventory = {"routes": routes, "source": citations(binding.exhaustive_source)}
    else:
        inventory = None
    edit = binding.proposed
    targets = rationale_targets(baseline)
    if edit.replace_target is not None and edit.replace_target not in targets:
        raise ValueError("unknown baseline rationale target")
    result = {
        "target": binding.target.model_dump(), "facts": facts, "rules": rules, "exhaustive": inventory,
        "unresolved_scope": False,
        "proposed": {"answer": edit.answer, "support": [f"r{pos}" for pos in edit.support],
                     "conditions": [], "replace_quote": targets.get(edit.replace_target)},
    }
    return result


def execute(inputs, baseline, raw, capture_status="present"):
    """Keep distinct counts for structural admission and actual verifier execution."""
    if capture_status != "present":
        return select(inputs, baseline, None, capture_status=capture_status) | {
            "structurally_admitted": False, "reached_executor": False,
        }
    try:
        reply = Reply.model_validate(raw).result
    except ValidationError as error:
        return select(inputs, baseline, None, capture_status="proposal_schema") | {
            "structurally_admitted": False, "reached_executor": False,
            "contract_errors": [{"path": error["loc"], "type": error["type"]} for error in error.errors()],
        }
    if isinstance(reply, NoBinding):
        return select(inputs, baseline, None, capture_status="no_supported_binding") | {
            "structurally_admitted": True, "reached_executor": False, "unbound_reply": reply.model_dump(),
        }
    try:
        packet = build_packet(inputs, baseline)
        payload = _compile(packet, baseline, reply)
        checked = validate(packet, payload)
    except (ValueError, TypeError) as error:
        reason = error.reason if isinstance(error, BindingError) else str(error).splitlines()[0][:240]
        return select(inputs, baseline, None, capture_status="binding_rejected") | {
            "structurally_admitted": True, "reached_executor": False, "reason": reason,
        }
    execution = derive(checked)
    if reply.proposed.answer == "conditional":
        payload["proposed"]["conditions"] = execution["material_unknowns"]
    selected = select(inputs, baseline, payload)
    return selected | {"structurally_admitted": True, "reached_executor": True,
                       "execution": execution, "missing_fact": bool(execution["material_unknowns"])}
