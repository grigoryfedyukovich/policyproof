"""Literal facts extracted from pinned publisher snapshots for record-only QA."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations
from json import loads
from pathlib import Path
from typing import Any, Literal, NoReturn
from xml.etree import ElementTree as xml

from bench import answer_specific_complete_record as complete
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as recovery
from bench import answer_specific_record_qa_v1 as record
from bench import answer_specific_record_rule as rules


def verify_snapshot(raw: bytes, expected_sha256: str) -> None:
    """Check immutable snapshot bytes against the caller's provenance pin."""
    if not isinstance(raw, bytes) or not isinstance(expected_sha256, str):
        raise ValueError("catalogue snapshots require bytes and a SHA-256 pin")
    if re.fullmatch(io._SHA_PATTERN, expected_sha256) is None:
        raise ValueError("invalid catalogue snapshot SHA-256 pin")
    if io._digest(raw) != expected_sha256:
        raise ValueError("catalogue snapshot does not match its SHA-256 pin")


def _json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate catalogue JSON key: {key}")
        result[key] = value
    return result


def _nonfinite(value: str) -> NoReturn:
    raise ValueError(f"invalid catalogue JSON constant: {value}")


def load_json(raw: bytes, expected_sha256: str) -> Any:
    """Decode publisher JSON with exact decimal values and unambiguous keys."""
    verify_snapshot(raw, expected_sha256)
    return loads(
        raw.decode("utf-8"),
        parse_float=Decimal,
        parse_constant=_nonfinite,
        object_pairs_hook=_json_object,
    )


def load_xml(raw: bytes, expected_sha256: str) -> xml.Element:
    """Decode a verified UTF-8 publisher snapshot without a document type."""
    verify_snapshot(raw, expected_sha256)
    try:
        content = raw.decode("utf-8")
        if "<!DOCTYPE" in content:
            raise ValueError("legislation XML must not declare a document type")
        return xml.fromstring(content)
    except (UnicodeError, xml.ParseError) as error:
        raise ValueError("invalid legislation XML response") from error


@dataclass(frozen=True)
class RecordScope:
    """Identity shared by fields available from the same scoped record."""

    kind: str
    subject: str
    scope: str


@dataclass(frozen=True)
class CatalogueFact:
    kind: str
    subject: str
    field: str
    scope: str
    question: str
    snapshot_sha256: str
    reply: qa.FactReply

    @property
    def record_scope(self) -> RecordScope:
        return RecordScope(self.kind, self.subject, self.scope)

    def identity(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "subject": self.subject,
            "field": self.field,
            "scope": self.scope,
        }

    def coverage(self, policy_clause: str) -> dict[str, Any]:
        return {
            "primitive_question": self.question,
            "policy_clause": policy_clause,
            "scenario_excerpt": self.scope,
            "record_identity": self.identity(),
        }

    def observation(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "record_identity": self.identity(),
            "snapshot_sha256": self.snapshot_sha256,
            "reply": self.reply,
        }


@dataclass(frozen=True)
class CatalogueLookup:
    """Supply exact scoped replies for one sealed lookup plan."""

    lookup_sha256: str
    facts: tuple[CatalogueFact, ...]

    def fields_for_records(self, reachable: tuple[RecordScope, ...]) -> tuple[int, ...]:
        """Resolve source availability against the registered field order."""
        if any(not isinstance(scope, RecordScope) for scope in reachable):
            raise ValueError("reachable records require exact record scopes")
        scopes = set(reachable)
        return tuple(i for i, fact in enumerate(self.facts) if fact.record_scope in scopes)

    def reply_pins(self) -> tuple[str, ...]:
        return tuple(
            io._digest(complete.scoped_reply_bytes(fact.observation())) for fact in self.facts
        )

    def scoped_reply(self, request: dict[str, Any]) -> bytes:
        if (
            set(request) != {"protocol", "lookup_sha256", "fields"}
            or request["protocol"] != record.SCOPED_REPLY_PROTOCOL
            or request["lookup_sha256"] != self.lookup_sha256
        ):
            raise ValueError("scoped request belongs to a different catalogue lookup")
        for fact in self.facts:
            observation = fact.observation()
            field = {key: value for key, value in observation.items() if key != "reply"}
            if request["fields"] == [field]:
                return complete.scoped_reply_bytes(observation)
        raise ValueError("scoped request does not match an exact catalogue field")


def register_catalogue(
    run_directory: Path,
    public: dict[str, Any],
    *,
    required: tuple[tuple[CatalogueFact, str], ...],
    semantic_target: dict[str, Any],
    argv: list[str],
    cwd: Path,
    timeout_seconds: float,
    source_snapshot_identity: str | None = None,
    upfront: bool = True,
    rule: rules.RecordRule | None = None,
    direction: record.RuleDirection | None = None,
    directional_conditions: rules.DirectionalRules | None = None,
    source_review_receipt_sha256s: tuple[str, str] | None = None,
) -> tuple[str, CatalogueLookup]:
    """Register source-derived facts and the caller's qualified decision rule.

    Each required pair identifies a fact and its exact policy clause. The caller
    qualifies the source pins and attests to equivalence between the rule and
    target, or supplies the justified direction of a one-way rule. With no
    explicit rule, use the reviewed conjunction route.
    """
    if directional_conditions is not None and (
        rule is not None or direction is not None or source_review_receipt_sha256s is None
    ):
        raise ValueError("directional conditions require their own pair of source review receipts")
    if (
        rule is None
        and directional_conditions is None
        and (direction is not None or source_review_receipt_sha256s is not None)
    ):
        raise ValueError("rule qualification requires an explicit record rule")
    facts = tuple(fact for fact, _ in required)
    coverage = [fact.coverage(clause) for fact, clause in required]
    initial = record.prepare_initial(
        public,
        record_coverage=coverage,
        semantic_target=semantic_target,
        source_snapshot_identity=source_snapshot_identity,
    )
    lookup = complete.prepare_lookup(initial, snapshot_sha256s=[f.snapshot_sha256 for f in facts])
    lookup_sha256 = io._digest(io._canonical(lookup))
    provider = CatalogueLookup(lookup_sha256, facts)
    observations = [fact.observation() for fact in facts]
    raw = io._canonical({"fields": observations})
    receipt = io._capture_receipt(lookup_sha256, raw)
    complete.verify_reply(lookup, raw, receipt)
    qualified_lookup: record.QualifiedLookup | None = None
    if directional_conditions is not None:
        assert source_review_receipt_sha256s is not None
        qualified_lookup = record.DirectionalRuleLookup(
            plan=lookup,
            conditions=directional_conditions,
            source_review_receipt_sha256s=source_review_receipt_sha256s,
        )
    elif rule is not None:
        qualified_lookup = record.RuleLookup(
            plan=lookup,
            rule=rule,
            direction=direction,
            source_review_receipt_sha256s=source_review_receipt_sha256s,
        )
    capture = None
    if qualified_lookup is None and upfront and all(fact.reply != "unknown" for fact in facts):
        capture = complete.CompleteRecordCapture(request=lookup, raw_hex=raw.hex(), receipt=receipt)
    registration = record.register(
        run_directory,
        public,
        record_coverage=coverage,
        semantic_target=semantic_target,
        source_snapshot_identity=source_snapshot_identity,
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        protocol=record.PROTOCOL_V4 if qualified_lookup is None else record.PROTOCOL_V5,
        complete_record=capture,
        conjunctive_record_lookup=lookup if qualified_lookup is None else None,
        scoped_reply_sha256s=provider.reply_pins(),
        rule_lookup=qualified_lookup,
    )
    return registration, provider


def _bound_rule(
    run_directory: Path,
    registration_sha256: str,
    lookup: CatalogueLookup,
) -> record.QualifiedLookup | None:
    registration = qa._strict(
        recovery._checked(run_directory / "registration.json", registration_sha256)
    )
    protocol = registration.get("protocol")
    rule = (
        record.QUALIFIED_LOOKUP_ADAPTER.validate_python(registration.get("rule_lookup"))
        if protocol == record.PROTOCOL_V5
        else None
    )
    plan = rule.plan if rule is not None else registration.get("conjunctive_record_lookup")
    if (
        protocol not in {record.PROTOCOL_V4, record.PROTOCOL_V5}
        or io._digest(io._canonical(plan)) != lookup.lookup_sha256
        or registration.get("scoped_reply_sha256s") != list(lookup.reply_pins())
    ):
        raise ValueError("catalogue provider does not match the sealed registration")
    return rule


def resume_catalogue(
    run_directory: Path,
    *,
    registration_sha256: str,
    lookup: CatalogueLookup,
    dispatch: bool = True,
) -> dict[str, Any]:
    """Resume through exact publisher lookups, honoring the runner's first replies."""
    _bound_rule(run_directory, registration_sha256, lookup)
    for _ in range(len(lookup.facts) + 1):
        state = record.resume(
            run_directory, registration_sha256=registration_sha256, dispatch=dispatch
        )
        if state["status"] != "waiting_for_reply":
            return state
        raw = lookup.scoped_reply(state["request"])
        try:
            io.capture_reply(Path(state["reply_directory"]), state["request_sha256"], raw)
        except FileExistsError:
            # If another resume arrived first, the runner verifies those exact bytes.
            continue
    raise ValueError("catalogue lookup did not resolve its bounded reply sequence")


def reopen_catalogue_hold(run_directory: Path, *, registration_sha256: str) -> CatalogueLookup:
    """Reconstruct a sealed unresolved catalogue provider from its captured replies."""
    root = record._directory(run_directory)
    saved = qa._strict(recovery._checked(root / "registration.json", registration_sha256))
    if saved["protocol"] != record.PROTOCOL_V5 or not os.path.lexists(root / "result.json"):
        raise ValueError("reopening requires a sealed qualified catalogue hold")
    result = record.resume(root, registration_sha256=registration_sha256, dispatch=False)
    if result["outcome"]["reason"] != "qualified_record_rule_unresolved":
        raise ValueError("reopening requires a sealed unresolved record rule")
    qualification = record.QUALIFIED_LOOKUP_ADAPTER.validate_python(saved["rule_lookup"])
    plan = qualification.plan
    pin = io._digest(io._canonical(plan))
    facts = []
    for step, (field, receipt) in enumerate(
        zip(plan["fields"], result["required_record_receipts"], strict=True), 1
    ):
        request = record._scoped_request(field, pin)
        request_bytes = io._canonical(request)
        digest = io._digest(request_bytes)
        location = root / f"required-reply-{step}" / f"j-{digest[:24]}"
        raw = recovery._checked(location / "response.json", receipt["raw_sha256"])
        (observation,) = complete.verify_reply(request, raw, receipt)
        facts.append(
            CatalogueFact(
                **observation["record_identity"],
                question=observation["question"],
                snapshot_sha256=observation["snapshot_sha256"],
                reply=observation["reply"],
            )
        )
    lookup = CatalogueLookup(pin, tuple(facts))
    _bound_rule(root, registration_sha256, lookup)
    return lookup


@dataclass(frozen=True)
class CatalogueFollowup:
    """What learning one exact record field can settle by itself."""

    field_index: int
    fact: CatalogueFact
    outcome_if_yes: rules.BinaryReply | None
    outcome_if_no: rules.BinaryReply | None


@dataclass(frozen=True)
class CatalogueUncertainty:
    """Exact unanswered questions and hypothetical values of the rule condition."""

    missing: tuple[CatalogueFact, ...]
    completions: rules.UnresolvedRule | rules.UnresolvedDirections
    direction: record.RuleDirection | None
    followups: tuple[CatalogueFollowup, ...] = ()


def _sealed_qualification(
    run_directory: Path, registration_sha256: str, lookup: CatalogueLookup
) -> tuple[record.QualifiedLookup, str] | None:
    rule = _bound_rule(run_directory, registration_sha256, lookup)
    if rule is None or not (run_directory / "result.json").is_file():
        return None
    result = record.resume(run_directory, registration_sha256=registration_sha256, dispatch=False)
    return rule, str(result["outcome"]["reason"])


def explain_catalogue_hold(
    run_directory: Path,
    *,
    registration_sha256: str,
    lookup: CatalogueLookup,
) -> CatalogueUncertainty | None:
    """Find the facts that could change an already sealed unresolved rule outcome.

    Completion tuples follow lookup field order. They describe hypothetical
    inputs that satisfy or violate the condition. The qualified direction
    determines which conclusion the condition can support. Follow-ups with
    more licensed outcomes come first, with ties in lookup field order.
    An absent outcome means that reply alone would leave the question open.
    """
    sealed = _sealed_qualification(run_directory, registration_sha256, lookup)
    if sealed is None or sealed[1] != "qualified_record_rule_unresolved":
        return None
    rule, _ = sealed
    replies = tuple(fact.reply for fact in lookup.facts)
    analysis: rules.UnresolvedRule | rules.UnresolvedDirections | None
    if isinstance(rule, record.RuleLookup):
        analysis = rules.find_unresolved(rule.rule, replies)
        direction = rule.direction
    else:
        analysis = rule.conditions.find_unresolved(replies)
        direction = None
    if analysis is None:
        return None

    def outcome(index: int, value: rules.BinaryReply) -> rules.BinaryReply | None:
        proof = rule.prove((*replies[:index], value, *replies[index + 1 :]))
        if proof is None or index not in proof.support:
            return None
        if isinstance(rule, record.RuleLookup) and not rule.licenses(proof.answer):
            return None
        return proof.answer

    followups = [
        CatalogueFollowup(index, lookup.facts[index], outcome(index, "yes"), outcome(index, "no"))
        for index in analysis.pivotal_fields
    ]
    followups.sort(
        key=lambda candidate: (
            -sum(value is not None for value in (candidate.outcome_if_yes, candidate.outcome_if_no))
        )
    )
    return CatalogueUncertainty(
        tuple(lookup.facts[i] for i in analysis.pivotal_fields),
        analysis,
        direction,
        tuple(followups),
    )


@dataclass(frozen=True)
class CatalogueRecordFollowup:
    """Exact missing fields that a single record can supply."""

    field_indices: tuple[int, ...]
    facts: tuple[CatalogueFact, ...]
    possible_answers: tuple[rules.BinaryReply, ...]


@dataclass(frozen=True)
class CatalogueRecordPair:
    """Two distinct records whose joint observations could settle the target."""

    first_fields: tuple[int, ...]
    second_fields: tuple[int, ...]
    possible_answers: tuple[rules.BinaryReply, ...]


@dataclass(frozen=True)
class CatalogueAcquisition:
    """Explain whether the available records can settle a sealed case."""

    status: Literal[
        "not_a_qualified_hold",
        "invalid_record_evidence",
        "rule_leaves_outcome_open",
        "missing_reachable_fields",
        "requires_multiple_records",
        "one_record_may_resolve",
    ]
    pivotal_fields: tuple[int, ...] = ()
    followups: tuple[CatalogueRecordFollowup, ...] = ()
    pair: CatalogueRecordPair | None = None
    second_options: tuple[int, ...] = ()


def assess_catalogue_acquisition(
    run_directory: Path,
    *,
    registration_sha256: str,
    lookup: CatalogueLookup,
    reachable_fields: tuple[int, ...],
    plan_pair: bool = False,
    prefer_complete_coverage: bool = False,
) -> CatalogueAcquisition:
    """Identify the blocker and rank one-record and optional two-record plans."""
    if any(
        type(index) is not int or not 0 <= index < len(lookup.facts) for index in reachable_fields
    ):
        raise ValueError("reachable record field index is out of range")
    sealed = _sealed_qualification(run_directory, registration_sha256, lookup)
    if sealed is None:
        return CatalogueAcquisition("not_a_qualified_hold")
    qualification, reason = sealed
    if reason in {
        "qualified_record_rule_missing_converse",
        "qualified_record_rule_no_fact_support",
    }:
        return CatalogueAcquisition("rule_leaves_outcome_open")
    if reason == "scoped_record_reply_invalid":
        return CatalogueAcquisition("invalid_record_evidence")
    if reason != "qualified_record_rule_unresolved":
        return CatalogueAcquisition("not_a_qualified_hold")

    replies = tuple(fact.reply for fact in lookup.facts)
    analysis = (
        rules.find_unresolved(qualification.rule, replies)
        if isinstance(qualification, record.RuleLookup)
        else qualification.conditions.find_unresolved(replies)
    )
    if analysis is None:
        return CatalogueAcquisition("rule_leaves_outcome_open")
    reachable = set(reachable_fields)
    by_record: dict[RecordScope, list[int]] = {}
    for index in analysis.pivotal_fields:
        if index in reachable:
            fact = lookup.facts[index]
            by_record.setdefault(fact.record_scope, []).append(index)

    def possible(
        fields: tuple[int, ...], *, first: tuple[int, ...] = ()
    ) -> tuple[rules.BinaryReply, ...]:
        if isinstance(qualification, record.RuleLookup):
            return tuple(
                answer
                for answer in rules.answers_after_lookup(
                    qualification.rule, replies, fields, first=first
                )
                if qualification.licenses(answer)
            )
        return qualification.conditions.answers_after_lookup(replies, fields, first=first)

    if prefer_complete_coverage:
        groups = tuple(tuple(indices) for indices in by_record.values())

        def covers(first: tuple[int, ...], successors: tuple[tuple[int, ...], ...] = ()) -> bool:
            if isinstance(qualification, record.RuleLookup):
                licensed: tuple[rules.BinaryReply, ...] = ("yes", "no")
                return rules.records_cover(
                    qualification.rule,
                    replies,
                    first,
                    successors,
                    licensed=tuple(answer for answer in licensed if qualification.licenses(answer)),
                )
            return qualification.conditions.records_cover(replies, first, successors)

        for first_group in groups:
            if covers(first_group):
                candidate = CatalogueRecordFollowup(
                    first_group,
                    tuple(lookup.facts[i] for i in first_group),
                    possible(first_group),
                )
                return CatalogueAcquisition(
                    "one_record_may_resolve", analysis.pivotal_fields, (candidate,)
                )
        if plan_pair:
            for first_group in groups:
                successors = tuple(group for group in groups if group != first_group)
                if not successors or not covers(first_group, successors):
                    continue
                viable = tuple(
                    CatalogueRecordPair(first_group, second_group, answers)
                    for second_group in successors
                    if (answers := possible(first_group + second_group, first=first_group))
                )
                if viable:
                    option_fields = tuple(
                        sorted({i for plan in viable for i in plan.second_fields})
                    )
                    return CatalogueAcquisition(
                        "requires_multiple_records",
                        analysis.pivotal_fields,
                        pair=viable[0],
                        second_options=option_fields,
                    )

    plans = []
    for indices in by_record.values():
        fields = tuple(indices)
        answers = possible(fields)
        if answers:
            plans.append(
                CatalogueRecordFollowup(fields, tuple(lookup.facts[i] for i in fields), answers)
            )
    if plans:
        ranked = tuple(
            sorted(plans, key=lambda plan: (-len(plan.possible_answers), len(plan.field_indices)))
        )
        adaptive_pair = None
        options: tuple[int, ...] = ()
        if plan_pair:
            first_fields = ranked[0].field_indices
            continuations = []
            for indices in by_record.values():
                second_fields = tuple(indices)
                if second_fields == first_fields:
                    continue
                answers = possible(first_fields + second_fields, first=first_fields)
                if answers:
                    continuations.append(CatalogueRecordPair(first_fields, second_fields, answers))
            adaptive_pair = min(
                continuations,
                key=lambda item: (-len(item.possible_answers), len(item.second_fields)),
                default=None,
            )
            options = tuple(
                sorted({index for item in continuations for index in item.second_fields})
            )
        return CatalogueAcquisition(
            "one_record_may_resolve", analysis.pivotal_fields, ranked, adaptive_pair, options
        )
    pooled = tuple(index for index in analysis.pivotal_fields if index in reachable)
    if len(by_record) > 1 and possible(pooled):
        pair = None
        options = ()
        if plan_pair:
            pairs = []
            for first, second in combinations(by_record.values(), 2):
                answers = possible(tuple(first + second))
                if answers:
                    pairs.append(CatalogueRecordPair(tuple(first), tuple(second), answers))
            pair = min(
                pairs,
                key=lambda item: (
                    -len(item.possible_answers),
                    len(item.first_fields) + len(item.second_fields),
                ),
                default=None,
            )
            if pair is not None:
                first_fields = pair.first_fields
                options = tuple(
                    sorted(
                        {
                            index
                            for candidate in pairs
                            if first_fields in (candidate.first_fields, candidate.second_fields)
                            for index in candidate.first_fields + candidate.second_fields
                            if index not in first_fields
                        }
                    )
                )
        return CatalogueAcquisition(
            "requires_multiple_records", analysis.pivotal_fields, pair=pair, second_options=options
        )
    return CatalogueAcquisition("missing_reachable_fields", analysis.pivotal_fields)


def plan_catalogue_record_followups(
    run_directory: Path,
    *,
    registration_sha256: str,
    lookup: CatalogueLookup,
    reachable_fields: tuple[int, ...],
    prefer_complete_coverage: bool = False,
) -> tuple[CatalogueRecordFollowup, ...]:
    """Rank reachable same-record observations by the answers they can establish."""
    return assess_catalogue_acquisition(
        run_directory,
        registration_sha256=registration_sha256,
        lookup=lookup,
        reachable_fields=reachable_fields,
        prefer_complete_coverage=prefer_complete_coverage,
    ).followups


def register_catalogue_followup(
    run_directory: Path,
    *,
    parent_directory: Path,
    parent_registration_sha256: str,
    parent_lookup: CatalogueLookup,
    supplemental: dict[int, CatalogueFact],
) -> tuple[str, CatalogueLookup]:
    """Register new evidence for pivotal fields while preserving a sealed hold.

    Supplemental observations must have the same exact scope, subject, field,
    and question. The caller verifies provenance for that scope before supply.
    """
    if run_directory.resolve() == parent_directory.resolve():
        raise ValueError("supplemental evidence requires a new run directory")
    if not supplemental:
        raise ValueError("supplemental evidence requires at least one pivotal observation")
    parent_result = parent_directory / "result.json"
    result_sha256 = io._digest(recovery._read(parent_result))
    uncertainty = explain_catalogue_hold(
        parent_directory, registration_sha256=parent_registration_sha256, lookup=parent_lookup
    )
    if uncertainty is None:
        raise ValueError("supplemental evidence requires a sealed unresolved rule")
    recovery._checked(parent_result, result_sha256)
    facts = list(parent_lookup.facts)
    for index, observed in supplemental.items():
        if type(index) is not int or index not in uncertainty.completions.pivotal_fields:
            raise ValueError("supplemental evidence must resolve a pivotal unknown")
        if (
            observed.identity() != facts[index].identity()
            or observed.question != facts[index].question
            or observed.reply not in {"yes", "no"}
        ):
            raise ValueError("supplemental evidence must resolve the exact record field and scope")
        facts[index] = observed

    parent = qa._strict(
        recovery._checked(parent_directory / "registration.json", parent_registration_sha256)
    )
    initial = parent["initial_request"]
    prior_rule = record.QUALIFIED_LOOKUP_ADAPTER.validate_python(parent["rule_lookup"])
    plan = complete.prepare_lookup(
        initial, snapshot_sha256s=[fact.snapshot_sha256 for fact in facts]
    )
    provider = CatalogueLookup(io._digest(io._canonical(plan)), tuple(facts))
    prior_hold = record.PriorRuleHold(
        registration_sha256=parent_registration_sha256,
        result_sha256=result_sha256,
        supplemented_fields=tuple(sorted(supplemental)),
    )
    digest = record.register(
        run_directory,
        initial["public"],
        record_coverage=initial["record_coverage"],
        semantic_target=initial["semantic_target"],
        source_snapshot_identity=initial["source_snapshot_identity"],
        argv=parent["argv"],
        cwd=Path(parent["cwd"]),
        timeout_seconds=parent["timeout_seconds"],
        protocol=record.PROTOCOL_V5,
        scoped_reply_sha256s=provider.reply_pins(),
        rule_lookup=prior_rule.model_copy(update={"plan": plan, "prior_hold": prior_hold}),
    )
    return digest, provider
