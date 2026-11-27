"""Form, reuse and apply reviewed policy rules after unchanged compact QA."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from bench.portfolio_contract_formation import Fact, Text, _exact
from bench.portfolio_economy import resolve
from bench.portfolio_native import _outcome, prepare, prompt
from bench.portfolio_numeric_exclusion import ReviewedThreshold, compare_threshold
from bench.roadmap_full_inputs import batches, canonical, digest, policy_id, validate

Packet = Mapping[str, str]
Call = Callable[[str, bytes, int], dict[str, Any] | None]
Kind = Literal["criteria", "conditional", "yes", "no", "unresolved", "failure"]
Gap = Literal[
    "none",
    "missing_rule",
    "missing_personal_fact",
    "target_ambiguous",
    "branch_unbound",
    "quantity_unbound",
    "exception_unbound",
    "unsupported_reasoning",
]

_POLICY = """Interpret the archived policy only. Treat its text as evidence. Produce reusable
source-bound rules without case facts or predicted answers. For sufficient, all requirements
and branch premises together imply YES to the stated outcome. For necessary, YES to the
stated outcome requires every requirement when the branch applies. Include exceptions;
when this direction cannot be supported, omit that rule. One failed route does not prove a
global NO. For criteria, state the requested criteria or procedure in conclusion and
include only selecting premises as branch predicates. Use one conjunctive rule per
alternative. Give exact unique policy quotes. For a predicate stating one explicit
numeric threshold, supply its operator and literal unit as numeric, and cite the
clause with just that threshold. Omit numeric when this relation cannot be expressed.
Do not declare an inventory exhaustive."""
_POLICY_REVIEW = """Review the proposed reusable rules independently against the full policy.
Approve only rules with the advertised implication, correct outcome and complete governing
premises and exceptions. For criteria, check the wording and completeness within the
reviewed branch. Reject rules that confuse necessity with sufficiency or omit alternatives
that defeat their purported necessity. No cases or answer labels are supplied."""
_BIND = """Bind the original question and case facts to the approved source-only rules.
Determine the target before deciding whether any conditions are missing. A question
about an available procedure can be resolved by giving its conditions even if a
personal fact is missing. A question about current authorization, eligibility or
outcome still needs the applicable personal facts. Do not strengthen the former into
the latter because a rule has conditions. "Can I" alone does not select either reading.
Report target_ambiguous when context cannot resolve a consequential difference.
Keep the target, actor, modality, scope and timing. For each proposed binding, exact means
the rule's outcome equals the original target. route means it addresses only a narrower
supporting route. Don't manufacture a binding if there is no fit. Mark each used predicate
met, failed or unknown. Quote exact unique question or scenario text for each definite
status; predicates in policy do not supply evidence that the case meets them. Preserve
quantity, units, entity and time basis. Preserve bindings to useful narrower routes and
sufficient rules with unknown premises, including when the personal decision remains
unresolved. Use exact only for a rule that matches the original target. Report a
single gap when the available inputs cannot settle the target. For a definite numeric
finding supply the exact text immediately before and after the case value. Include
that context in the fact quote, along with the number and its unit."""
_CASE_REVIEW = """Assess each proposed case binding against the exact question,
scenario and policy. For each binding check that its exact or narrower route relation
holds and that every definite finding follows from its cited fact. Check rule and exception
scope, entity, quantity, units and time basis. Unknown premises can support a conditional
consequence when the rule is sufficient and every missing selecting condition remains
explicit. Approve only if the rule and those remaining premises support the stated scope.
A narrower or conditional consequence can be useful when personal applicability remains
unresolved. It must not be treated as a definitive answer. Do not edit any rule or binding.
If no binding can support the answer, explain the material fact or scope that remains
unresolved in the review rationale.

Review the proposed bindings first, independently of compact. Then, if a compact
commitment is supplied, report compact_concern only if its actual wording makes a
material unsupported inference about the original target. Cite the exact compact
rationale words and a unique exact policy quote, and name the missing or contradicted
premise. Do not challenge a well-qualified answer solely because its envelope says yes
or no, or because the verifier lacks coverage. No labeled reference is supplied."""
_REFINEMENTS = {
    "target_ambiguous": "Re-read the original question and context. Resolve whether it asks about an available route, personal applicability, or a different target.",
    "missing_rule": "Look for the missing governing passage in the provided policy; use only approved rules.",
    "branch_unbound": "Resolve the selecting branch premise from the case evidence.",
    "quantity_unbound": "Recheck the measured entity, quantity, unit and time basis.",
    "exception_unbound": "Check the operative exception against the stated case facts.",
}


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Numeric(Strict):
    comparison: Literal["lt", "le", "gt", "ge"]
    unit: Annotated[str, Field(max_length=40)]


class Predicate(Strict):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,19}$")]
    meaning: Text
    quote: Text
    role: Literal["branch", "requirement"]
    numeric: Numeric | None = None


class Rule(Strict):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,19}$")]
    direction: Literal["criteria", "sufficient", "necessary"]
    outcome: Text
    conclusion: Text
    quote: Text
    predicates: Annotated[list[Predicate], Field(max_length=8)]


class Interpretation(Strict):
    rules: Annotated[list[Rule], Field(max_length=6)]


class Review(Strict):
    approved: Annotated[list[str], Field(max_length=8)]
    rationale: Text


class CompactConcern(Strict):
    commitment_quote: Text
    policy_quote: Text
    explanation: Text


class CaseReview(Review):
    compact_concern: CompactConcern | None = None


class Finding(Strict):
    status: Literal["met", "failed", "unknown"]
    fact: Fact | None
    before_value: Text | None = None
    after_value: Text | None = None


class Binding(Strict):
    rule_id: str
    relation: Literal["exact", "route"]
    findings: dict[str, Finding]


class Bindings(Strict):
    target: Literal[
        "criteria",
        "route_availability",
        "possible_qualification",
        "individual_eligibility",
        "overall_outcome",
    ]
    proposition: Text
    gap: Gap
    bindings: Annotated[list[Binding], Field(max_length=6)]


@dataclass(frozen=True)
class Consequence:
    kind: Literal["conditional", "scoped_yes", "scoped_no"]
    outcome: str
    relation: Literal["exact", "route"]
    remaining: tuple[str, ...]
    proof: dict[str, Any]


@dataclass(frozen=True)
class Decision:
    answer: Kind
    reason: str
    support: tuple[dict[str, Any], ...] = ()
    obligations: tuple[str, ...] = ()
    consequences: tuple[Consequence, ...] = ()
    compact_concern: dict[str, str] | None = None
    rejected_bindings: tuple[tuple[str, str], ...] = ()
    review_limitation: str | None = None


@dataclass(frozen=True)
class PolicyArtifact:
    source_sha256: str
    proposal: Interpretation
    review: Review
    rejected_rules: tuple[tuple[str, str], ...] = ()

    @property
    def rules(self) -> dict[str, Rule]:
        rejected = {key for key, _ in self.rejected_rules}
        return {
            rule.id: rule
            for rule in self.proposal.rules
            if rule.id in self.review.approved and rule.id not in rejected
        }


class Refinements:
    """One semantic follow-up per enrolled case, with a separate global cap."""

    def __init__(self, limit: int):
        if type(limit) is not int or limit < 0:
            raise ValueError("refinement cap must be a nonnegative integer")
        self.limit = limit
        self.selected: set[str] = set()

    def take(self, case: str, gap: str) -> bool:
        if gap not in _REFINEMENTS or case in self.selected or len(self.selected) >= self.limit:
            return False
        self.selected.add(case)
        return True


def request(instruction: str, input_data: Mapping[str, Any], schema: type[Strict]) -> bytes:
    return (
        instruction.encode()
        + b"\nReturn one JSON object.\nSCHEMA:\n"
        + canonical(schema.model_json_schema())
        + b"\nINPUT:\n"
        + canonical(input_data)
    )


def _typed[T: Strict](response: Any, schema: type[T]) -> T | None:
    try:
        return schema.model_validate(response)
    except ValidationError:
        return None


def _valid_rule(rule: Rule, policy: str) -> bool:
    return _rule_issue(rule, policy) is None


def _rule_issue(rule: Rule, policy: str) -> str | None:
    ids = {predicate.id for predicate in rule.predicates}
    requirements = any(predicate.role == "requirement" for predicate in rule.predicates)
    if not _exact(policy, rule.quote):
        return "unbound_rule_citation"
    if len(ids) != len(rule.predicates):
        return "duplicate_predicates"
    for predicate in rule.predicates:
        if not _exact(policy, predicate.quote):
            return f"unbound_predicate_citation:{predicate.id}"
    if (rule.direction == "criteria" and requirements) or (
        rule.direction == "necessary" and not requirements
    ):
        return "invalid_implication"
    return None


def compile_policy(policy: str, call: Call) -> PolicyArtifact | None:
    """Use the policy text alone and a distinct review stage for reusable rules."""
    version = policy_id(policy)
    raw = call(f"{version}-interpret", request(_POLICY, {"policy": policy}, Interpretation), 1700)
    if (
        raw is None
        or raw.keys() != {"rules"}
        or not isinstance(raw["rules"], list)
        or len(raw["rules"]) > 6
    ):
        return None
    counts = Counter(
        item["id"]
        for item in raw["rules"]
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    )
    rejected: dict[str, str] = {}
    rules = []
    for index, item in enumerate(raw["rules"]):
        rule = _typed(item, Rule)
        if rule is None:
            rejected[f"row:{index}"] = "invalid_rule_schema"
            continue
        rules.append(rule)
        issue = "duplicate_rule_id" if counts[rule.id] > 1 else _rule_issue(rule, policy)
        if issue is not None:
            rejected[rule.id] = issue
    proposal = Interpretation(rules=rules)
    valid = {rule.id for rule in rules} - rejected.keys()
    if not valid:
        return PolicyArtifact(
            digest(policy.encode()),
            proposal,
            Review(approved=[], rationale="No bindable rules."),
            tuple(rejected.items()),
        )
    review = _typed(
        call(
            f"{version}-review",
            request(
                _POLICY_REVIEW,
                {
                    "policy": policy,
                    "proposed_rules": [
                        rule.model_dump() for rule in proposal.rules if rule.id in valid
                    ],
                },
                Review,
            ),
            450,
        ),
        Review,
    )
    if review is None:
        return None
    for key in review.approved:
        if key not in valid:
            rejected.setdefault(key, "review_approved_unsubmitted_rule")
    return PolicyArtifact(digest(policy.encode()), proposal, review, tuple(rejected.items()))


def _local_binding(binding: Binding, rule: Rule, packet: Packet) -> bool:
    if binding.findings.keys() != {p.id for p in rule.predicates}:
        return False
    for predicate in rule.predicates:
        finding = binding.findings[predicate.id]
        fact = finding.fact
        if finding.status == "unknown":
            if (
                fact is not None
                or finding.before_value is not None
                or finding.after_value is not None
            ):
                return False
            continue
        if fact is None or not _exact(packet[fact.field], fact.quote):
            return False
        if predicate.numeric is None:
            if finding.before_value is not None or finding.after_value is not None:
                return False
            continue
        if not finding.before_value or not finding.after_value:
            return False
        try:
            check = compare_threshold(
                ReviewedThreshold(
                    predicate.quote,
                    predicate.numeric.comparison,
                    predicate.numeric.unit,
                    finding.before_value,
                    finding.after_value,
                ),
                packet[fact.field],
                fact.quote,
            )
        except ValueError:
            return False
        if check is None or check.meets_requirement != (finding.status == "met"):
            return False
    return True


def _decision(binding: Binding, bindings: Bindings, rule: Rule) -> Decision:
    conditions = [p for p in rule.predicates if p.role == "requirement"]
    branches = [p for p in rule.predicates if p.role == "branch"]
    unknown = tuple(
        p.meaning for p in rule.predicates if binding.findings[p.id].status == "unknown"
    )
    branch_missing = any(binding.findings[p.id].status == "unknown" for p in branches)
    if any(binding.findings[p.id].status == "failed" for p in branches):
        return Decision("unresolved", "branch_does_not_apply")
    failures = [p for p in conditions if binding.findings[p.id].status == "failed"]
    proof = (
        {
            "rule_id": rule.id,
            "direction": rule.direction,
            "outcome": rule.outcome,
            "source_quote": rule.quote,
            "conclusion": rule.conclusion,
            "relation": binding.relation,
            "predicates": [p.model_dump() for p in rule.predicates],
            "facts": {key: finding.model_dump() for key, finding in binding.findings.items()},
        },
    )
    exact = binding.relation == "exact"
    if bindings.target == "criteria":
        if rule.direction == "criteria" and exact and not branch_missing:
            return Decision("criteria", "reviewed_criteria_branch", proof)
        if branch_missing:
            return Decision("unresolved", "branch_unbound", obligations=unknown)
        return Decision("unresolved", "criteria_scope_mismatch")
    if rule.direction == "necessary" and failures and not branch_missing:
        if exact:
            return Decision("no", "reviewed_necessary_condition_failed", proof)
        residual = Consequence("scoped_no", rule.outcome, binding.relation, (), proof[0])
        return Decision("unresolved", "other_routes_unresolved", consequences=(residual,))
    if rule.direction == "sufficient" and not failures:
        if unknown:
            residual = Consequence("conditional", rule.outcome, binding.relation, unknown, proof[0])
            if exact and bindings.target in {"route_availability", "possible_qualification"}:
                return Decision(
                    "conditional", "reviewed_conditional_route", proof, unknown, (residual,)
                )
            return Decision(
                "unresolved",
                "branch_unbound" if branch_missing else "missing_personal_fact",
                obligations=unknown,
                consequences=(residual,),
            )
        if exact:
            return Decision("yes", "reviewed_sufficient_rule_met", proof)
        residual = Consequence("scoped_yes", rule.outcome, binding.relation, (), proof[0])
        return Decision("unresolved", "other_routes_unresolved", consequences=(residual,))
    return Decision(
        "unresolved",
        "missing_personal_fact" if unknown else "no_decisive_rule",
        obligations=unknown,
    )


def _checked(
    case: str,
    packet: Packet,
    artifact: PolicyArtifact,
    formation: Bindings,
    call: Call,
    stage: str,
    compact: Mapping[str, Any],
) -> tuple[Decision, CaseReview | None]:
    rules = artifact.rules
    counts = Counter(binding.rule_id for binding in formation.bindings)
    rejected = {}
    valid = {}
    for item in formation.bindings:
        key = item.rule_id
        if counts[key] > 1:
            rejected[key] = "duplicate_rule_binding"
        elif key not in rules:
            rejected[key] = "rule_unavailable"
        elif not _local_binding(item, rules[key], packet):
            rejected[key] = "invalid_fact_binding"
        else:
            valid[key] = item, _decision(item, formation, rules[key])
    reviewable = {
        key: item
        for key, item in valid.items()
        if item[1].answer != "unresolved" or item[1].consequences
    }
    if not reviewable:
        pending = [decision for _, decision in valid.values()]
        remainder = tuple(dict.fromkeys(fact for row in pending for fact in row.obligations))
        reason = (
            formation.gap
            if formation.gap != "none"
            else next((row.reason for row in pending), "no_checked_binding")
        )
        return Decision(
            "unresolved", reason, obligations=remainder, rejected_bindings=tuple(rejected.items())
        ), None
    commitment = compact.get("rationale") if compact["answer"] in {"yes", "no"} else None
    audit = _typed(
        call(
            f"{case}-{stage}-case-review",
            request(
                _CASE_REVIEW,
                {
                    **packet,
                    "target": formation.target,
                    "proposition": formation.proposition,
                    "bindings": [
                        {"rule": rules[key].model_dump(), "binding": item.model_dump()}
                        for key, (item, _) in reviewable.items()
                    ],
                    **(
                        {
                            "compact_commitment": {
                                "answer": compact["answer"],
                                "rationale": commitment,
                                "evidence": compact.get("evidence"),
                            }
                        }
                        if isinstance(commitment, str) and commitment.strip()
                        else {}
                    ),
                },
                CaseReview,
            ),
            400,
        ),
        CaseReview,
    )
    if audit is None:
        return Decision(
            "unresolved", "case_review_unavailable", rejected_bindings=tuple(rejected.items())
        ), None
    for key in audit.approved:
        if key not in reviewable:
            rejected.setdefault(key, "review_approved_unsubmitted_binding")
    concern = audit.compact_concern
    if concern is not None and (
        not isinstance(commitment, str)
        or not _exact(commitment, concern.commitment_quote)
        or not _exact(packet["policy"], concern.policy_quote)
        or not concern.explanation.strip()
    ):
        rejected["compact_concern"] = "unbound_compact_challenge"
        concern = None
    challenge = concern.model_dump() if concern is not None else None
    accepted = [reviewable[key][1] for key in dict.fromkeys(audit.approved) if key in reviewable]
    polarities = {decision.answer for decision in accepted}
    if {"yes", "no"} <= polarities or {"conditional", "no"} <= polarities:
        return Decision(
            "unresolved",
            "checked_contradiction",
            compact_concern=challenge,
            rejected_bindings=tuple(rejected.items()),
        ), audit
    if not accepted:
        return Decision(
            "unresolved",
            "case_review_rejected",
            compact_concern=challenge,
            rejected_bindings=tuple(rejected.items()),
            review_limitation=audit.rationale,
        ), audit
    # A decisive personal answer has priority over conditional information.
    strongest = next(
        kind
        for kind in ("yes", "no", "criteria", "conditional", "unresolved")
        if kind in polarities
    )
    selected = [row for row in accepted if row.answer == strongest]
    consequences = tuple(
        item
        for row in accepted
        for item in row.consequences
        if strongest != "no" or item.relation != "exact"
    )
    return replace(
        selected[0],
        support=tuple(proof for row in selected for proof in row.support),
        obligations=tuple(
            dict.fromkeys(
                [fact for row in selected for fact in row.obligations]
                + [premise for part in consequences for premise in part.remaining]
            )
        ),
        consequences=consequences,
        compact_concern=challenge,
        rejected_bindings=tuple(rejected.items()),
    ), audit


def admit(compact: Mapping[str, Any], proposed: Decision) -> Decision:
    """Keep compact on missing support. Withhold when admitted rules conflict."""
    if proposed.answer != "unresolved" or proposed.reason == "checked_contradiction":
        return proposed
    original = compact["answer"]
    if proposed.compact_concern is not None and original in {"yes", "no"}:
        return replace(proposed, reason="compact_challenged")
    if original in {"yes", "no", "failure"}:
        return replace(proposed, answer=original, reason="compact_preserved", support=())
    return proposed


def _compose(
    compact: Mapping[str, Any], final: Decision, question: str, reading: Mapping[str, str] | None
) -> dict[str, Any]:
    """Render only the admitted primary decision and scoped reviewed consequences."""
    result = asdict(final)
    result["target"] = {"question": question, "proposed_reading": reading}
    retained = compact.get("rationale")
    if final.reason == "compact_preserved" and final.answer in {"yes", "no"}:
        assurance = "compact_only"
        sentences = [f"Unverified conclusion. {final.answer.capitalize()}."]
        if isinstance(retained, str) and retained.strip():
            sentences.append(retained)
    elif final.answer in {"yes", "no", "criteria", "conditional"}:
        assurance = "checked"
        sentences = []
        if final.answer == "yes":
            sentences.append("Yes.")
        elif final.answer == "no":
            failed = tuple(
                dict.fromkeys(
                    predicate["meaning"]
                    for proof in final.support
                    for predicate in proof["predicates"]
                    if proof["facts"][predicate["id"]]["status"] == "failed"
                )
            )
            sentences.append("No. The case fails these required conditions.")
            sentences.extend(f"{meaning.rstrip('.')}." for meaning in failed)
        if final.answer in {"criteria", "yes"}:
            sentences.extend(dict.fromkeys(proof["conclusion"] for proof in final.support))
    elif final.answer == "failure":
        assurance = "unavailable"
        sentences = ["The answer could not be generated."]
    else:
        assurance = "unresolved"
        sentences = ["The available facts leave the requested determination unresolved."]
        if final.reason == "checked_contradiction":
            sentences.append("The checked rules conflict at the requested scope.")
    if final.compact_concern is not None and assurance != "checked":
        sentences.append("The original inference has a source-grounded concern.")
        sentences.append(final.compact_concern["explanation"])
    if final.review_limitation is not None:
        sentences.extend(["The source review identified a limitation.", final.review_limitation])
    for item in final.consequences:
        if item.kind == "conditional":
            scope = "narrower " if item.relation == "route" else ""
            sentences.append(
                f"The policy supports this {scope}outcome if the remaining conditions hold."
            )
            sentences.append(f"{item.outcome.rstrip('.')}.")
            sentences.append("These conditions are still open.")
            sentences.extend(f"{premise.rstrip('.')}." for premise in item.remaining)
        elif item.kind == "scoped_yes":
            sentences.extend(
                ["The policy supports this narrower outcome.", f"{item.outcome.rstrip('.')}."]
            )
        else:
            sentences.extend(
                ["The policy rules out this narrower outcome.", f"{item.outcome.rstrip('.')}."]
            )
    if final.answer == "unresolved":
        if compact["answer"] == "abstain":
            context = {
                key: compact[key]
                for key in ("rationale", "evidence", "gap")
                if compact.get(key) is not None
            }
            if context:
                result["retained_compact_context"] = context
            if isinstance(retained, str) and retained.strip():
                sentences.extend(["Unverified context from the original answer.", retained])
        premises = {fact for item in final.consequences for fact in item.remaining}
        remaining = [fact for fact in final.obligations if fact not in premises]
        if remaining:
            sentences.append("These facts are still needed.")
            sentences.extend(f"{fact.rstrip('.')}." for fact in remaining)
    result["assurance"] = assurance
    result["text"] = " ".join(sentences)
    return result


def answer_case(
    alias: str,
    packet: Packet,
    compact: Mapping[str, Any],
    artifact: PolicyArtifact | None,
    call: Call,
    refinements: Refinements,
) -> dict[str, Any]:
    """Resolve one case automatically, retaining every attempted formation output."""
    if artifact is not None and artifact.source_sha256 != digest(packet["policy"].encode()):
        raise ValueError("policy artifact belongs to different source bytes")
    attempts = []
    reading = None
    proposed = Decision("unresolved", "no_reviewed_policy_rule")
    if artifact is not None and artifact.rules:
        data = {
            "question": packet["question"],
            "scenario": packet["scenario"],
            "approved_rules": [rule.model_dump() for rule in artifact.rules.values()],
        }
        for stage in ("initial", "refinement"):
            payload = (
                data
                if stage == "initial"
                else {
                    **data,
                    "policy": packet["policy"],
                    "outstanding_obligation": proposed.reason,
                    "refinement": _REFINEMENTS[proposed.reason],
                }
            )
            raw = call(f"{alias}-{stage}-bind", request(_BIND, payload, Bindings), 900)
            formation = _typed(raw, Bindings)
            if formation is None:
                proposed, review = Decision("unresolved", "binding_unavailable"), None
            else:
                reading = {"kind": formation.target, "proposition": formation.proposition}
                proposed, review = _checked(
                    alias, packet, artifact, formation, call, stage, compact
                )
            attempts.append(
                {
                    "stage": stage,
                    "raw_proposal": raw,
                    "case_review": review.model_dump() if review else None,
                    "checked": asdict(proposed),
                }
            )
            if (
                stage == "refinement"
                or proposed.answer != "unresolved"
                or proposed.consequences
                or proposed.compact_concern
                or proposed.reason == "checked_contradiction"
                or not refinements.take(alias, proposed.reason)
            ):
                break
    final = _compose(compact, admit(compact, proposed), packet.get("question", ""), reading)
    return {
        "compact": dict(compact),
        "attempts": attempts,
        "policy_artifact": artifact.source_sha256 if artifact and artifact.rules else None,
        "last_checked": asdict(proposed),
        "final": final,
    }


def run_cases(
    cases: Mapping[str, Mapping[str, Any]],
    sources: Mapping[str, str],
    call: Call,
    *,
    refinement_cap: int,
    augment_cap: int,
    recovery_cap: int = 0,
) -> dict[str, Any]:
    """Run frozen compact batches, separate failure recovery and selected augmentation."""
    if not all(type(cap) is int and cap >= 0 for cap in (augment_cap, recovery_cap)):
        raise ValueError("case caps must be nonnegative integers")
    jobs, members = batches("integrated", "direct", cases, sources)
    initial: dict[str, dict[str, Any]] = {}
    for job, wire in jobs.items():
        response = call(job, wire, 250 * len(members[job]))
        items = response.get("results") if isinstance(response, dict) else None
        if not isinstance(items, dict) or not items.keys() <= set(members[job]):
            items = {}
        for alias in members[job]:
            case = cases[alias]
            valid = validate("direct", case, items.get(alias), sources[case["url"]])
            initial[alias] = valid or {"answer": "failure"}
    recovery = {}
    failed = sorted(alias for alias, result in initial.items() if result["answer"] == "failure")
    for alias in failed[:recovery_cap]:
        case = cases[alias]
        policy = sources[case["url"]]
        opaque = "c-" + digest(canonical(["failure-recovery", alias]))[:24]
        wire = prompt(prepare(opaque, case, policy))
        reply = call(f"{alias}-failure-recovery", wire, 1100)
        if reply is not None:
            recovered = _outcome({"status": "completed", "reply": reply}, wire, case, policy)
            recovery[alias] = recovered["result"] or {"answer": "failure"}
    baseline = {
        alias: recovery.get(alias, value)
        if resolve(value["answer"], (recovery.get(alias) or {}).get("answer")) != value["answer"]
        else value
        for alias, value in initial.items()
    }
    selected = sorted(
        (alias for alias in cases if baseline[alias]["answer"] != "failure"),
        key=lambda alias: (baseline[alias]["answer"] != "abstain", alias),
    )[:augment_cap]
    artifacts: dict[str, PolicyArtifact | None] = {}
    output = {}
    refinements = Refinements(refinement_cap)
    for alias in selected:
        case = cases[alias]
        policy = sources[case["url"]]
        version = policy_id(policy)
        if version not in artifacts:
            artifacts[version] = compile_policy(policy, call)
        packet = {"question": case["question"], "scenario": case["scenario"], "policy": policy}
        output[alias] = answer_case(
            alias, packet, baseline[alias], artifacts[version], call, refinements
        )
    for alias in cases.keys() - output.keys():
        output[alias] = answer_case(
            alias, {"question": cases[alias]["question"]}, baseline[alias], None, call, refinements
        )
    for alias, row in output.items():
        row["first_compact"] = initial[alias]
        row["failure_recovery"] = recovery.get(alias)
    return {
        "by_case": output,
        "semantic_refinements": sorted(refinements.selected),
        "policy_artifacts": {
            key: {
                "source_sha256": value.source_sha256,
                "provenance": "model_proposed_separately_model_reviewed",
                "proposal": value.proposal.model_dump(),
                "review": value.review.model_dump(),
                "rejected_rules": dict(value.rejected_rules),
            }
            if value
            else None
            for key, value in artifacts.items()
        },
        "compact_request_sha256": {job: digest(raw) for job, raw in jobs.items()},
    }
