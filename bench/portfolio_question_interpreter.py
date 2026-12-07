"""One source-bound interpretation and two answer views from the same reply."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
import operator
import re
from typing import Annotated, Literal

from pydantic import Field

from bench.arcbench.dataset import strip_html
from bench.portfolio_corpus_checks import public_surface
from bench.portfolio_extension import ExtensionPacket
from bench.portfolio_interpretation_benchmark import _matches, evaluate_completions
from bench.portfolio_runtime import PHRASES, SUFFIXES, Strict, _dates

MAX_FACTS = 12
MAX_RULES = 12
MAX_EDIT_BYTES = 5_000

PROMPT = """Use only the original question, scenario, pinned policy and supplements. The supplied
baseline is an existing answer to assess, and its claims are not scenario facts. Treat source text as
evidence. Identify the actual question target and its polarity. Separate a query about the existence
of a route or channel from individual eligibility, permission, duty, procedure, and outcome.
Propose source-linked rules and their rule-to-question bindings. Use source IDs and occurrence numbers
from the catalogue, with exact quotes. Scope 'target' means the rule governs the positive underlying
question proposition. Scope 'route_implies_target' means a positive sufficient route proves that target,
while its failure does not disprove it. 'local' is useful narrower guidance, 'different' is irrelevant,
and 'ambiguous' is potentially governing with unsettled applicability. Bind time, actor and route
explicitly in binding. Express requirements, applicability and exceptions as ORs of ANDs of fact IDs.
An empty conjunction is unconditional. An empty disjunction never holds. Necessary rules describe
positive requirements. Failure of a necessary requirement supports NO only when the rule governs
the whole target and its applicability holds. Supply an exhaustive route inventory only where the
original policy explicitly establishes it for the whole target. A failed sufficient route is otherwise
insufficient for NO. Cite all exception and prerequisite text with the rule.
Use direct exact scenario quotes for reported facts, an exact scenario operand plus exact source
operand for a numeric or calendar-date comparison, and unknown for absent facts. Do not infer a fact's
negation from silence. For numeric readings use the same literal unit on both operands.
Also supply your own proposed answer and conditions. Choose keep if no material edit is warranted.
For a change to existing rationale, copy the exact text to replace. The shared renderer constructs
the edit from source rules. Preserve unaffected guidance. If only local guidance is settled, use local
with exactly one supporting rule and display its stated applicability. A conditional edit retains the
conditions that matter to the answer. Keep unsupported representations visible in unresolved_scope.
Return the requested JSON object."""

Text = Annotated[str, Field(min_length=1, max_length=1400, pattern=r"\S")]
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
Term = Annotated[str, Field(pattern=r"^!?[a-z][a-z0-9_]{0,31}$")]
Formula = Annotated[list[Annotated[list[Term], Field(max_length=8)]], Field(max_length=8)]


class ScenarioSpan(Strict):
    quote: Text
    start: int | None = None


class SourceSpan(Strict):
    source: str
    first: Annotated[int, Field(ge=1)]
    last: Annotated[int, Field(ge=1)] | None = None
    quote: Text


class Proposition(Strict):
    wording: ScenarioSpan
    actor: Text
    action: Text
    object: Text
    applicability: Text
    kind: Literal["route", "permission", "obligation", "procedure", "eligibility", "outcome", "other"]
    negated: bool
    ambiguous: bool


class Reported(Strict):
    kind: Literal["reported"]
    description: Text
    value: Literal["true", "false"]
    evidence: ScenarioSpan


class Comparison(Strict):
    kind: Literal["comparison"]
    description: Text
    scenario: ScenarioSpan
    threshold: SourceSpan
    measure: Literal["number", "date", "days_elapsed"]
    operation: Literal["lt", "le", "eq", "ge", "gt", "ne"]
    unit: str
    earlier: ScenarioSpan | None = None


class Unknown(Strict):
    kind: Literal["unknown"]
    description: Text


Fact = Annotated[Reported | Comparison | Unknown, Field(discriminator="kind")]


class Rule(Strict):
    id: Identifier
    source: Annotated[list[SourceSpan], Field(min_length=1, max_length=6)]
    scope: Literal["target", "route_implies_target", "local", "different", "ambiguous"]
    binding: Text
    route: Identifier | None
    direction: Literal["sufficient", "necessary"]
    result: Literal["yes", "no"]
    applicability: Formula
    requirements: Formula
    exceptions: Formula


class Inventory(Strict):
    source: Annotated[list[SourceSpan], Field(min_length=1, max_length=6)]
    routes: Annotated[list[Identifier], Field(min_length=1, max_length=MAX_RULES)]


class Edit(Strict):
    answer: Literal["keep", "yes", "no", "conditional", "local"]
    support: Annotated[list[Identifier], Field(max_length=MAX_RULES)]
    conditions: Annotated[list[Identifier], Field(max_length=MAX_FACTS)]
    replace_quote: Text | None


class Proposal(Strict):
    target: Proposition
    facts: Annotated[dict[Identifier, Fact], Field(max_length=MAX_FACTS)]
    rules: Annotated[list[Rule], Field(max_length=MAX_RULES)]
    exhaustive: Inventory | None
    unresolved_scope: bool
    proposed: Edit


@dataclass(frozen=True)
class Validated:
    proposal: Proposal
    values: dict[str, str]
    fact_evidence: dict
    source_locations: dict


def _units(text, markup=None):
    """Original character offsets, with structure only when the source marks it."""
    hints = {}
    if markup is not None:
        projected = [(strip_html(unit), unit) for unit in markup if strip_html(unit)]
        if "\n".join(visible for visible, _ in projected) == text:
            line = 1
            for visible, unit in projected:
                hints[line] = unit
                line += len(visible.splitlines())
    offset, headings, previous_list = 0, [], None
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        start, offset = offset, offset + len(line)
        tag = re.match(r"\s*<(h[1-6]|li)\b", hints.get(number, line), re.I)
        tag = tag[1].lower() if tag else None
        level = int(tag[1:]) if tag and tag.startswith("h") else 1 if re.match(r"\s*# ", line) else None
        listed = tag == "li" or bool(re.match(r"\s*(?:[-*•]|\d+[.)])\s+", line))
        if level:
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, number))
        previous_list = (previous_list or number) if listed else None
        yield [start, offset, [index for _, index in headings], previous_list]


def build_packet(inputs, baseline):
    original = ExtensionPacket.model_validate({key: value for key, value in inputs.items() if key != "primary_markup"})
    surface = public_surface(baseline)
    # Project only user-facing answer fields. Archived model metadata must not enter the prompt.
    selected = surface["selected_response"]
    if selected is not None:
        surface["selected_response"] = {name: selected[name] for name in
                                        ("answer", "rationale", "gap", "evidence", "conditions", "answer_branches")
                                        if name in selected}
    return source_packet(original, inputs.get("primary_markup")) | {"baseline_response": surface}


def source_packet(original, markup=None):
    primary = original.evidence()
    return primary | {
        "source_catalogue": {
            key: list(_units(text, markup if key == primary["primary_source_id"] else None))
            for key, text in original.source_texts().items()
        },
    }


def request(packet):
    return {"instruction": PROMPT + """
Catalogue rows are [start, end, heading occurrence numbers, list start occurrence or null].
Occurrence numbers start at 1; a null last means the quote stays within first.
Question and scenario spans use a null start when the quote uniquely identifies the occurrence.""",
            "schema": Proposal.model_json_schema(), "inputs": packet}


def _offset(text, span):
    start = span.start if span.start is not None else text.find(span.quote)
    if (start < 0 or text[start:start + len(span.quote)] != span.quote
            or span.start is None and text.find(span.quote, start + 1) >= 0):
        raise ValueError("unbound or ambiguous question/scenario occurrence")
    return start


def _locations(packet, span):
    texts = {packet["primary_source_id"]: packet["policy"]} | {
        source["candidate_id"]: source["text"] for source in packet["supplemental_evidence"]
    }
    units = packet["source_catalogue"].get(span.source, [])
    first, last = span.first, span.last or span.first
    if not first <= last <= len(units):
        raise ValueError("unknown source occurrence")
    start, first_end, *_ = units[first - 1]
    last_start, end, *_ = units[last - 1]
    text = texts[span.source]
    index = text.find(span.quote, start, end)
    stop = index + len(span.quote)
    if (not start <= index < first_end or stop <= last_start
            or text.find(span.quote, index + 1, end) >= 0):
        raise ValueError("quote does not identify the specified source occurrence")
    supplement_start = next((item.get("start") for item in packet["supplemental_evidence"]
                             if item["candidate_id"] == span.source), None)
    return {"source": span.source, "start": index, "end": stop, "quote": span.quote,
            "source_start": index + supplement_start if supplement_start is not None else index,
            "source_end": stop + supplement_start if supplement_start is not None else stop,
            "occurrences": list(range(first, last + 1)), "headings": units[first - 1][2],
            "list_start": units[first - 1][3]}


def _number(text, unit):
    num = r"-?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
    token = re.escape(unit)
    before = unit in {"£", "$", "€"}
    pattern = rf"{token}\s*({num})" if before else rf"({num})\s*{token}"
    found = re.fullmatch(pattern, text.strip(), flags=re.IGNORECASE)
    if not found:
        raise ValueError("comparison operand must be one exact value in the stated unit")
    return Decimal(found[1].replace(",", ""))


def _comparison(packet, fact):
    actual = fact.scenario.quote
    start = _offset(packet["scenario"], fact.scenario)
    threshold = _locations(packet, fact.threshold)
    def exact_date(text):
        first, last = _dates(text)
        if first != last:
            raise ValueError("date comparison needs a day, month, and year")
        return first

    sources = {packet["primary_source_id"]: packet["policy"]} | {
        row["candidate_id"]: row["text"] for row in packet["supplemental_evidence"]
    }
    clause = sources[threshold["source"]]
    before = clause[max(0, threshold["start"] - 75):threshold["start"]]
    after = clause[threshold["end"]:threshold["end"] + 45]
    prefix = PHRASES.get(fact.operation, r"different from|not equal to")
    suffix = SUFFIXES.get(fact.operation)
    if not (re.search(rf"\b(?:{prefix})\s*$", before, re.I)
            or suffix and re.match(rf"\s*(?:{suffix})\b", after, re.I)):
        raise ValueError("comparison direction is not supported adjacent to the source operand")
    if fact.measure == "date" and fact.unit == "date" and fact.earlier is None:
        left, right = exact_date(actual), exact_date(threshold["quote"])
    elif fact.measure == "days_elapsed" and fact.unit == "days" and fact.earlier is not None:
        earlier = _offset(packet["scenario"], fact.earlier)
        left = Decimal((exact_date(actual) - exact_date(fact.earlier.quote)).days)
        if left < 0:
            raise ValueError("elapsed-time operands are reversed")
        right = _number(threshold["quote"], fact.unit)
    elif fact.measure == "number" and fact.earlier is None and len(fact.unit) <= 30:
        left, right = _number(actual, fact.unit), _number(threshold["quote"], fact.unit)
    else:
        raise ValueError("unsupported comparison operands")
    result = getattr(operator, fact.operation)(left, right)
    evidence = {"scenario_start": start, "threshold": threshold,
                "operator": fact.operation, "operands": [str(left), str(right)], "unit": fact.unit}
    if fact.measure == "days_elapsed":
        evidence["earlier_scenario_start"] = earlier
    return "true" if result else "false", evidence


def validate(packet, raw):
    proposal = Proposal.model_validate(raw)
    _offset(packet["question"], proposal.target.wording)
    values, facts, sources = {}, {}, {}
    for key, fact in proposal.facts.items():
        if isinstance(fact, Reported):
            start = _offset(packet["scenario"], fact.evidence)
            values[key] = fact.value
            facts[key] = {"scenario_start": start, "scenario_end": start + len(fact.evidence.quote),
                          "quote": fact.evidence.quote}
        elif isinstance(fact, Comparison):
            values[key], facts[key] = _comparison(packet, fact)
        else:
            values[key] = "unknown"
    rule_ids = {rule.id for rule in proposal.rules}
    if len(rule_ids) != len(proposal.rules) or "inventory" in rule_ids:
        raise ValueError("duplicate or reserved rule identity")
    for rule in proposal.rules:
        formulas = (rule.applicability, rule.requirements, rule.exceptions)
        if any(term.removeprefix("!") not in values for formula in formulas for clause in formula for term in clause):
            raise ValueError("unknown rule predicate")
        if any(len({t.removeprefix("!") for t in clause}) != len(clause)
               for formula in formulas for clause in formula):
            raise ValueError("duplicate or contradictory term in rule conjunction")
        if (not rule.requirements or not rule.applicability
                or rule.direction == "necessary" and (rule.result != "yes" or rule.scope == "route_implies_target")
                or rule.scope == "route_implies_target" and (rule.route is None or rule.result != "yes")):
            raise ValueError("invalid implication or scope")
        sources[rule.id] = [_locations(packet, span) for span in rule.source]
    if proposal.exhaustive:
        inventory = proposal.exhaustive
        routes = [r.route for r in proposal.rules if r.scope in {"route_implies_target", "target"}
                  and r.direction == "sufficient" and r.result == "yes"]
        if set(routes) != set(inventory.routes) or len(set(inventory.routes)) != len(inventory.routes):
            raise ValueError("exhaustive inventory does not match all positive routes")
        sources["inventory"] = [_locations(packet, span) for span in inventory.source]
    edit = proposal.proposed
    if (len(set(edit.support)) != len(edit.support) or len(set(edit.conditions)) != len(edit.conditions)
            or not set(edit.support) <= rule_ids or not set(edit.conditions) <= values.keys()
            or edit.answer in {"local", "conditional", "yes", "no"} and not edit.support
            or edit.answer == "local" and len(edit.support) != 1
            or edit.answer == "keep" and (edit.support or edit.conditions or edit.replace_quote)
            or edit.answer in {"yes", "no"} and edit.conditions):
        raise ValueError("malformed proposed edit")
    return Validated(proposal, values, facts, sources)


def _applicable(rule, world):
    return _matches(rule.applicability, world) and not _matches(rule.exceptions, world)


def _rule_outcome(rule, world):
    if not _applicable(rule, world):
        return None
    satisfied = _matches(rule.requirements, world)
    if rule.direction == "necessary":
        return None if satisfied else "no"
    return rule.result if satisfied else None


def derive(checked):
    proposal = checked.proposal
    proof, support_by_world = set(), []
    scoped = [r for r in proposal.rules if r.scope in {"target", "route_implies_target"}]
    ambiguous = [r for r in proposal.rules if r.scope == "ambiguous"]

    def evaluate(world):
        if proposal.target.ambiguous or proposal.unresolved_scope or any(_applicable(r, world) for r in ambiguous):
            return "unresolved"
        support = {r.id: value for r in scoped if (value := _rule_outcome(r, world)) is not None}
        if proposal.exhaustive and "yes" not in support.values():
            support["inventory"] = "no"
        proof.update(support)
        support_by_world.append(support)
        outcomes = set(support.values())
        if len(outcomes) != 1:
            return "conflict" if outcomes else "unresolved"
        answer, = outcomes
        return {"yes": "no", "no": "yes"}[answer] if proposal.target.negated else answer

    result = evaluate_completions(checked.values, evaluate)
    result["rules"] = sorted(proof)
    result["derivations"] = [dict(items) for items in sorted({tuple(sorted(w.items())) for w in support_by_world})]
    return result


def _rationale(response):
    return (response.get("selected_response") or {}).get("rationale") or ""


def _render(baseline, checked, edit, *, support=None):
    """Render the same edit surface and keep untouched baseline fields in both arms."""
    chosen = support if support is not None else edit.support
    selected = deepcopy(baseline)
    rules = {rule.id: rule for rule in checked.proposal.rules}
    locations = [loc for rule in chosen for loc in checked.source_locations[rule]]
    clauses = " ".join(f'“{loc["quote"]}”' for loc in locations)
    unknowns = [checked.proposal.facts[key].description for key in edit.conditions]
    added = (f"{edit.answer.capitalize()}. {clauses}" if edit.answer in {"yes", "no"}
             else f"Relevant policy wording: {clauses}")
    if unknowns:
        added += " Unresolved conditions are " + "; ".join(unknowns) + "."
    if len(added.encode()) > MAX_EDIT_BYTES:
        raise ValueError("bounded rendering overflow")
    rationale = _rationale(baseline)
    rationale = (rationale.replace(edit.replace_quote, added, 1) if edit.replace_quote
                 else " ".join(part for part in (rationale, added) if part))
    surface = selected.get("selected_response") or {}
    if not selected["selected_response"]:
        selected["selected_response"] = surface
    surface["rationale"] = rationale
    surface["interpretation_evidence"] = locations
    if unknowns:
        surface["interpretation_conditions"] = unknowns
        surface["answer_branches"] = [
            ["no" if rule.result == "yes" else "yes", [loc["quote"] for loc in checked.source_locations[key]]]
            if checked.proposal.target.negated else
            [rule.result, [loc["quote"] for loc in checked.source_locations[key]]]
            for key in chosen if (rule := rules.get(key)) is not None and rule.direction == "sufficient"
        ]
    if edit.answer in {"yes", "no"}:
        selected["aggregate_decision"]["answer"] = surface["answer"] = edit.answer
        surface["answer_branches"] = [[edit.answer, []]]
        if edit.answer != baseline["aggregate_decision"]["answer"]:
            surface["evidence"] = {"source": locations[0]["source"], "quote": locations[0]["quote"]}
            surface["gap"] = None
    return selected


def select(inputs, baseline, raw, *, capture_status="present"):
    fallback = {"p0": baseline, "raw_proposal": baseline, "integrated": baseline}
    if capture_status != "present":
        return {"status": capture_status, "admission": "baseline_fallback", "arms": fallback}
    try:
        packet = build_packet(inputs, baseline)
        checked = validate(packet, raw)
        edit = checked.proposal.proposed
        baseline_answer = baseline["aggregate_decision"]["answer"]
        rationale = _rationale(baseline)
        if ((edit.replace_quote is not None and rationale.count(edit.replace_quote) != 1)
                or edit.answer in {"yes", "no"} and baseline_answer in {"yes", "no"}
                and edit.answer != baseline_answer and rationale and edit.replace_quote is None):
            raise ValueError("an edit must identify the exact affected baseline statement")
    except (ValueError, TypeError) as error:
        # Keep failure diagnostics bounded and keep the full response in all arms.
        return {"status": "invalid", "reason": str(error).splitlines()[0][:240],
                "admission": "baseline_fallback", "arms": fallback}

    derived = derive(checked)
    if edit.answer == "keep":
        return {"status": "valid", "admission": "no_proposed_change", "derived": derived, "arms": fallback}
    try:
        raw_arm = _render(baseline, checked, edit)
    except ValueError as error:
        return {"status": "overflow", "reason": str(error), "admission": "baseline_fallback", "arms": fallback}
    admitted, proof = False, edit.support
    if derived["status"] != "conflict":
        if edit.answer in {"yes", "no"}:
            proof = derived["rules"]
            admitted = (edit.answer == derived["answer"] and bool(proof)
                        and (edit.answer != baseline_answer or edit.replace_quote is not None))
        elif edit.answer == "conditional":
            relevant = {r.id for r in checked.proposal.rules if r.scope in {"target", "route_implies_target"}}
            admitted = (derived["answer"] == "abstain" and bool(set(derived["possible_outcomes"]) & {"yes", "no"})
                        and bool(edit.conditions) and set(edit.conditions) == set(derived["material_unknowns"])
                        and set(edit.support) <= relevant and set(edit.support) <= set(derived["rules"])
                        and edit.replace_quote is None and baseline_answer == "abstain")
        elif edit.answer == "local":
            local, = (r for r in checked.proposal.rules if r.id == edit.support[0])
            local_facts = {t.removeprefix("!") for form in (local.applicability, local.requirements, local.exceptions)
                           for clause in form for t in clause}
            test = evaluate_completions({k: checked.values[k] for k in local_facts},
                                        lambda w: _rule_outcome(local, w) or "unresolved")
            admitted = (local.scope == "local" and local.direction == "sufficient" and local.result == "yes"
                        and not checked.proposal.target.ambiguous and test["answer"] == "yes"
                        and not edit.conditions and (edit.replace_quote is None or baseline_answer == "abstain"))
    try:
        integrated = _render(baseline, checked, edit, support=proof) if admitted else baseline
    except ValueError as error:
        return {"status": "overflow", "reason": str(error), "admission": "baseline_fallback", "arms": fallback}
    return {"status": "valid", "admission": "admitted" if admitted else "unjustified_change",
            "derived": derived, "facts": checked.fact_evidence, "sources": checked.source_locations,
            "arms": fallback | {"raw_proposal": raw_arm, "integrated": integrated}}
