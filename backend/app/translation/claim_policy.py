"""Claim-first translation and audited source scope over the existing kernel.

Scope exclusions are source interpretations, never automatic proof filters.
Every rule in the submitted claim module remains in consistency checking.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from app.translation.decision import (
    Citation,
    InputCitation,
    PublicInput,
    Record,
    Situation,
    fingerprint,
    refs,
)
from app.translation.direct_policy import (
    DocumentPolicy,
    QuestionProposal,
    decide_document,
    source_hash,
    validate_policy,
)
from app.translation.direct_service import COMMON, align_citations
from app.translation.route_compiler import identity, validate_route_goal
from app.translation.route_models import RouteGoal

PROTOCOL = "claim-policy-v1"


class SupportedClaim(Record):
    status: Literal["supported"]
    goal: RouteGoal
    evidence: tuple[Citation, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class RejectedClaim(Record):
    status: Literal["unsupported"]
    kind: Literal["non_boolean", "ambiguous_reference", "multiple_instances", "unsupported_logic"]
    evidence: tuple[Citation, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    unrepresentable_feature: str = Field(min_length=1)


class ClaimProposal(Record):
    claim: Annotated[SupportedClaim | RejectedClaim, Field(discriminator="status")]


class ClaimReview(Record):
    candidate_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    assessment: Literal["confirmed", "corrected"]
    proposal: ClaimProposal
    evidence: tuple[InputCitation, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class SourceExclusion(Record):
    exclusion_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    passage: Citation
    basis: Literal["actor", "action", "object", "decision_level", "narrative"]
    evidence: tuple[Citation, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class ClaimProgram(Record):
    claim_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy: DocumentPolicy
    exclusions: tuple[SourceExclusion, ...] = ()
    coverage_statement: str = Field(min_length=1)


class ClaimFinding(Record):
    kind: Literal["claim", "missing_governing_clause", "rule_semantics", "scope"]
    target_ids: tuple[str, ...] = Field(min_length=1)
    relevance: str = Field(min_length=1)
    evidence: tuple[InputCitation, ...] = Field(min_length=1)
    rule_ids: tuple[str, ...] = ()
    exclusion_ids: tuple[str, ...] = ()
    correction: str = Field(min_length=1)


class ClaimAudit(Record):
    claim_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    program_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    findings: tuple[ClaimFinding, ...] = ()
    interpretation: str = Field(min_length=1)


def validate_claim(public, response, answer_mode):
    proposal = ClaimProposal.model_validate(response)
    for citation in proposal.claim.evidence:
        citation.check(public.question)
    if isinstance(proposal.claim, SupportedClaim):
        validate_route_goal(public, proposal.claim.goal)
        if proposal.claim.goal.contract.answer_mode != answer_mode:
            raise ValueError("claim changed the requested answer mode")
    return proposal


def typed_claim(proposal):
    if not isinstance(proposal.claim, SupportedClaim):
        raise ValueError("a rejected claim cannot have a policy module")
    goal = proposal.claim.goal
    # No reference context, bindings, free-form interpretations or observations
    # are passed to source writing. The exact full claim remains hash-bound.
    return {
        "symbols": [s.model_dump(mode="json") for s in goal.symbols],
        "query": goal.query.model_dump(mode="json"),
        "targets": [identity(t).model_dump(mode="json") for t in goal.contract.targets],
        "answer_mode": goal.contract.answer_mode,
    }


def validate_program(text, bound_claim_sha256, bound, response):
    program = ClaimProgram.model_validate(response)
    if program.claim_sha256 != bound_claim_sha256:
        raise ValueError("program belongs to a different frozen claim")
    policy = validate_policy(text, program.policy.model_dump(mode="json"))
    symbols = {s.symbol_id: s.model_dump(mode="json") for s in policy.symbols}
    targets = {t.symbol_id: t.model_dump(mode="json") for t in policy.targets}
    if any(symbols.get(s["symbol_id"]) != s for s in bound["symbols"]):
        raise ValueError("policy changed a frozen claim symbol")
    if any(targets.get(t["symbol_id"]) != t for t in bound["targets"]):
        raise ValueError("policy changed a frozen claim identity")
    ids = [x.exclusion_id for x in program.exclusions]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate source exclusion identity")
    represented = [c for r in policy.rules for c in r.evidence]
    represented += [g.evidence for g in policy.gaps]
    represented += [c for g in policy.gaps for c in g.scope_evidence]
    represented += [c for d in policy.diagnostics for c in d.evidence]
    for exclusion in program.exclusions:
        exclusion.passage.check(text)
        for citation in exclusion.evidence:
            citation.check(text)
        if any(
            max(exclusion.passage.start, c.start) < min(exclusion.passage.end, c.end)
            for c in represented
        ):
            raise ValueError(
                "excluded passage overlaps represented rule, gap or diagnostic evidence"
            )
    return program


def validate_review(public, candidate, response, answer_mode):
    review = ClaimReview.model_validate(response)
    if review.candidate_sha256 != fingerprint(candidate):
        raise ValueError("rejection review belongs to a different claim")
    validate_claim(public, review.proposal.model_dump(mode="json"), answer_mode)
    unchanged = fingerprint(review.proposal) == fingerprint(candidate)
    if unchanged != (review.assessment == "confirmed"):
        raise ValueError("review assessment disagrees with its unchanged/corrected proposal")
    for citation in review.evidence:
        citation.check(getattr(public, citation.source))
    return review


def validate_audit(public, proposal, program, response):
    audit = ClaimAudit.model_validate(response)
    if audit.claim_sha256 != fingerprint(proposal) or audit.program_sha256 != fingerprint(program):
        raise ValueError("audit belongs to a different frozen claim or program")
    rule_ids = {r.rule_id for r in program.policy.rules}
    exclusion_ids = {x.exclusion_id for x in program.exclusions}
    claimed = {t.symbol_id for t in proposal.claim.goal.contract.targets}
    for finding in audit.findings:
        if (
            len(set(finding.target_ids)) != len(finding.target_ids)
            or not set(finding.target_ids) <= claimed
        ):
            raise ValueError(
                "audit finding must bind the frozen asked targets, not an unrelated right"
            )
        if (
            len(set(finding.rule_ids)) != len(finding.rule_ids)
            or not set(finding.rule_ids) <= rule_ids
        ):
            raise ValueError("audit names duplicate or absent rules")
        if (
            len(set(finding.exclusion_ids)) != len(finding.exclusion_ids)
            or not set(finding.exclusion_ids) <= exclusion_ids
        ):
            raise ValueError("audit names duplicate or absent source exclusions")
        for citation in finding.evidence:
            citation.check(getattr(public, citation.source))
            if finding.kind != "claim" and citation.source != "policy_text":
                raise ValueError("policy/scope findings must cite the source, never scenario facts")
    return audit


CLAIM_PROMPT = (
    COMMON
    + """
Interpret exactly the proposition that YES would affirm, BEFORE writing policy
rules. Read the complete source for its actor roles and decision levels. Declare
the asked symbols and typed targets directly; there is no preselected source
inventory and no missing_target status. Missing vocabulary or factual inputs
do not make a Boolean question unsupported. Compose signed and compound queries
with ref/not/and/or; preserve which action, actor, object and level is asked.
Context resolves pronouns/referents only through cited ReferenceBindings. Never
put contextual observations, eligibility conclusions or assumed facts in a goal.
The contract answer_mode must equal the supplied mode. Cite the actual question.
Return ClaimProposal using its discriminated supported/unsupported schema. A
rejection needs a specific kind and the exact unrepresentable feature, not a
generic canned explanation. Descriptive Boolean questions may use factual
targets. Amount/list/duration requests, unresolved meanings and multiple distinct
instances must not be guessed into a Boolean answer. A rejection receives an
independent review before it can terminate. No preferred answer is available.
"""
)

REVIEW_PROMPT = (
    CLAIM_PROMPT
    + """
Independently audit the candidate REJECTION. Missing source vocabulary, missing
scenario facts or an unfamiliar phrasing are not grounds to reject an otherwise
representable Boolean claim. Check the complete source and exact question.
Return ClaimReview. Confirm only by copying the exact candidate unchanged.
Otherwise supply a complete corrected proposal with the actual typed Boolean
meaning when representable; do not invent a claim or a desired answer. Explain
the specific evidence. A changed unsupported proposal is still a rejection and
must identify its exact unrepresentable feature. No self-retry or proof result.
"""
)

POLICY_PROMPT = (
    COMMON
    + """
Compile the FROZEN ASKED CLAIM from the complete original source. Build one
compact claim module, using all governing routes, restrictions, exceptions,
inherited headings, definitions and cross-references for that claim. Preserve
alternative positive and explicit negative routes. An unrelated topic is not a
global gap. A potentially governing uncertainty remains a gap and blocks this
claim unless its complete source-supported target/factual scope is established.
Give evidence-backed SourceExclusion entries for potentially confusable passages
excluded by actor/action/object/decision level or narrative status. Exclusions
are interpretations to audit; they never remove a rule from a submitted module.
Do not reconstruct every unrelated right in the document or require its global
approval. Read all source text nevertheless; do not cherry-pick an affirmative
sentence. List all governing uncertainty rather than guessing a narrow scope.
Return ClaimProgram with the unchanged claim_sha256 and a full DocumentPolicy.
Copy every frozen symbol/typed identity exactly. Additional source declarations
are allowed. Keep approval, award, application, eligibility and possibility
distinct. A source-identifiable target need not have a sufficient grant.
Use one complete condition per SourceRule, with signed heads and code-owned
sufficient C=>H, necessary H=>C, or explicit equivalent C<=>H. Include NOT of an
exception once in that condition. Join remote necessary conditions to the same
signed target. No unconditional shortcut for a qualified source statement and
no negative answer from absence of an open grant. Every numeric fact has units.
Factual definitions may chain acyclically. Declare primitive inputs for later
scenario grounding; this source-writing request supplies no scenario context.
DocumentGap unknown scope uses affected_targets=null; known scope needs nonempty
valid target IDs and exact scope_evidence. Factual applies_when needs source
scope evidence and primitive factual symbols. Do not drop a genuine gap to get
an answer. All submitted rules remain in consistency checking. Unrelated
inconsistency is not silently erased after the module has been submitted.
The coverage_statement explains completeness for this claim, not whole-document
formalization. An independent audit reads the entire source and frozen claim.
"""
)

AUDIT_PROMPT = (
    COMMON
    + """
Independently audit the frozen claim AND its complete claim module against the
ENTIRE original source. Context only resolves referents; no observations or
preferred verdict may be inferred. Check the actual asked actor/action/object,
decision level and polarity. Report a claim finding if that meaning is wrong.
Check every potentially governing restriction, exception, heading, definition,
alternative and cross-reference, including passages absent from all citations.
Inspect every SourceExclusion for source-backed relevance, rather than trusting
its explanation. Unknown governing scope stays blocking. Do not demand rules
for an unrelated right solely to complete a document-wide inventory. Missing
scenario facts are not missing policy semantics. Correctly represented gaps
may remain; approving them does not release a blocked answer.
Return ClaimAudit bound to both hashes. Findings must describe a material defect
for THIS claim, with exact evidence and existing rule/exclusion references when
available. Each finding names frozen asked target_ids and explains its specific
relevance; an unrelated right cannot be used as a target. Source/scope findings
cite policy_text only, never scenario facts;
claim findings may cite public referent context. Do not suppress a finding to
obtain coverage. Empty findings means no such defect was found, not certification
of English truth. Do not rewrite the policy, predict an answer or self-retry.
"""
)


def _request(phase, prompt, payload, schema):
    value = {
        "protocol": PROTOCOL,
        "phase": phase,
        "prompt": prompt,
        "payload": payload,
        "schema": schema.model_json_schema(),
    }
    return {**value, "request_sha256": fingerprint(value)}


def claim_request(public, answer_mode, *, failed=None, diagnostics=None):
    payload = {
        "policy_text": public.policy_text,
        "question": public.question,
        "reference_context": public.scenario,
        "answer_mode": answer_mode,
    }
    prompt, phase = CLAIM_PROMPT, "claim"
    if failed is not None:
        payload.update(previous_response=failed, diagnostics=diagnostics)
        prompt += "\nCorrect the complete invalid claim once; preserve the actual meaning."
        phase = "claim_shape"
    return _request(phase, prompt, payload, ClaimProposal)


def review_request(public, candidate, answer_mode):
    return _request(
        "claim_review",
        REVIEW_PROMPT,
        {
            "policy_text": public.policy_text,
            "question": public.question,
            "reference_context": public.scenario,
            "answer_mode": answer_mode,
            "candidate": candidate.model_dump(mode="json"),
            "candidate_sha256": fingerprint(candidate),
        },
        ClaimReview,
    )


def policy_request(
    public, proposal, *, previous=None, findings=None, failed=None, diagnostics=None
):
    payload = {
        "policy_text": public.policy_text,
        "source_sha256": source_hash(public.policy_text),
        "question": public.question,
        "claim_sha256": fingerprint(proposal),
        "typed_claim": typed_claim(proposal),
    }
    prompt, phase = POLICY_PROMPT, "claim_policy"
    if previous is not None:
        payload.update(previous_program=previous.model_dump(mode="json"), findings=findings)
        prompt += "\nOne semantic repair: address every cited claim-governing finding while retaining correct meanings."
        phase = "claim_policy_repair"
    if failed is not None:
        payload.update(previous_response=failed, diagnostics=diagnostics)
        prompt += "\nOne structural correction: correct the complete wrapper; do not invent source meanings."
        phase = "claim_policy_shape"
    return _request(phase, prompt, payload, ClaimProgram)


def audit_request(public, proposal, program):
    return _request(
        "claim_audit",
        AUDIT_PROMPT,
        {
            "policy_text": public.policy_text,
            "question": public.question,
            "reference_context": public.scenario,
            "claim": proposal.model_dump(mode="json"),
            "claim_sha256": fingerprint(proposal),
            "program": program.model_dump(mode="json"),
            "program_sha256": fingerprint(program),
        },
        ClaimAudit,
    )


def validate_response(frame, raw):
    """Public validator: needs only an exact request and its proposed response."""
    if (
        fingerprint({k: v for k, v in frame.items() if k != "request_sha256"})
        != frame["request_sha256"]
    ):
        raise ValueError("request hash changed")
    payload, phase = frame["payload"], frame["phase"]
    if phase == "scenario":
        text = payload["scenario"]
        aligned, changes = align_citations(raw, text, default_source="scenario")
        situation = Situation.model_validate(aligned)
        allowed = {s["symbol_id"] for s in payload["symbols"]}
        for observation in situation.observations:
            if not refs(observation.assertion) <= allowed:
                raise ValueError("scenario observation names a nonprimitive/unrequested symbol")
            for citation in observation.evidence:
                citation.check(text)
        for issue in situation.diagnostics:
            for citation in issue.evidence:
                if citation.source != "scenario":
                    raise ValueError("scenario diagnostic cites an unavailable input")
                citation.check(text)
        return situation, changes
    if frame["protocol"] != PROTOCOL:
        raise ValueError("wrong claim request protocol")
    public = PublicInput(
        policy_text=payload["policy_text"],
        question=payload["question"],
        scenario=payload.get("reference_context", ""),
    )
    if phase in {"claim_policy", "claim_policy_shape", "claim_policy_repair"}:
        aligned, changes = align_citations(raw, public.policy_text, default_source="policy_text")
        value = validate_program(
            public.policy_text, payload["claim_sha256"], payload["typed_claim"], aligned
        )
    else:
        aligned, changes = align_citations(raw, public.question, public=public)
        if phase in {"claim", "claim_shape"}:
            value = validate_claim(public, aligned, payload["answer_mode"])
        elif phase == "claim_review":
            candidate = ClaimProposal.model_validate(payload["candidate"])
            value = validate_review(public, candidate, aligned, payload["answer_mode"])
        elif phase == "claim_audit":
            value = validate_audit(
                public,
                ClaimProposal.model_validate(payload["claim"]),
                ClaimProgram.model_validate(payload["program"]),
                aligned,
            )
        else:
            raise ValueError("unknown claim phase")
    return value, changes


def decide_claim(public, proposal, program, situation):
    if not isinstance(proposal.claim, SupportedClaim):
        raise ValueError("rejected claims require review, not a policy decision")
    validate_program(
        public.policy_text,
        fingerprint(proposal),
        typed_claim(proposal),
        program.model_dump(mode="json"),
    )
    question = QuestionProposal(
        status="supported",
        goal=proposal.claim.goal,
        evidence=proposal.claim.evidence,
        reason=proposal.claim.reason,
    )
    result = decide_document(public, program.policy, question, situation)
    return {
        **result,
        "protocol": PROTOCOL,
        "claim_sha256": fingerprint(proposal),
        "program_sha256": fingerprint(program),
        "source_exclusions": [x.model_dump(mode="json") for x in program.exclusions],
        "module_scope": "audited claim module; all submitted rules retained",
    }
