"""Synthetic chronological controls for the train-395 failure shape.

This does not replace or rescore the frozen train-395 reference.  It checks the
representation boundary described by the pilot: a timely route, an explicitly
late ordinary route, and an unknown result-return anchor.
"""

import copy

import test_commitment_repair_v34_controls as fixture

from bench import source_condition_contract as contract
from bench import source_fidelity_review_v3 as review


def truth():
    return dict(op="bool", bool_value=True)


def both(*args):
    return dict(op="and", args=list(args))


def temporal_case():
    public = dict(
        id="reconstructed-petition-route-temporal-boundary",
        policy_text=(
            "The ordinary petition route is available within 21 days after the result is returned "
            "to the Clerk. A late petition route is available only when late permission is granted."
        ),
        scenario="I want to act during the next ten days, but the result-return date is not supplied.",
        question="Is a petition route available to me?",
    )
    target = fixture.target(public, mode="available_route")
    declarations = [
        fixture.declaration("requested_window_within_deadline"),
        fixture.declaration("late_permission_granted"),
        fixture.declaration("available_route", "decision"),
    ]
    candidate = dict(
        declarations=declarations,
        rules=[
            dict(
                rule_id="timely_route",
                assertion=fixture.implies(
                    fixture.ref("requested_window_within_deadline"),
                    fixture.ref("available_route"),
                ),
                evidence=[],
            ),
            dict(
                rule_id="late_route",
                assertion=fixture.implies(
                    both(
                        fixture.neg(fixture.ref("requested_window_within_deadline")),
                        fixture.ref("late_permission_granted"),
                    ),
                    fixture.ref("available_route"),
                ),
                evidence=[],
            ),
            dict(
                rule_id="late_without_permission",
                assertion=fixture.implies(
                    both(
                        fixture.neg(fixture.ref("requested_window_within_deadline")),
                        fixture.neg(fixture.ref("late_permission_granted")),
                    ),
                    fixture.neg(fixture.ref("available_route")),
                ),
                evidence=[],
            ),
        ],
        premise=truth(),
        query=fixture.ref("available_route"),
        outputs=["available_route"],
        interpretation="Synthetic available-route chronology control.",
        uncertainties=[],
        premise_evidence=[],
        question_evidence=[],
    )
    source = review.source_request(public, target)
    policy_id = next(e["citation_id"] for e in source["citation_catalog"] if e["source"] == "policy_text")
    question_id = next(e["citation_id"] for e in source["citation_catalog"] if e["source"] == "question")
    draft = dict(
        candidate_query=fixture.ref("available_route"),
        predicates=[
            dict(predicate_id="within_deadline", symbol_id="requested_window_within_deadline", role="fact", sort="Bool", interpretation="The requested next-ten-day window is within the source deadline measured from its anchor.", source_quote_ids=[policy_id]),
            dict(predicate_id="late_permission", symbol_id="late_permission_granted", role="fact", sort="Bool", interpretation="Late permission has been granted.", source_quote_ids=[policy_id]),
            dict(predicate_id="route", symbol_id="available_route", role="decision", sort="Bool", interpretation="A petition route is available.", source_quote_ids=[question_id]),
        ],
        target_parts=[dict(part_id="answer", mode="available_route", polarity="positive", positive_expression=fixture.ref("available_route"), predicate_ids=["route"], source_quote_ids=[question_id], interpretation="Frozen available-route target.")],
        world_tests=[
            dict(world_id="timely_route", part_id="answer", commitment_id="petition_chronology", world=fixture.ref("requested_window_within_deadline"), expectation="admit_positive", predicate_ids=["within_deadline"], source_quote_ids=[policy_id], interpretation="A timely ordinary route remains possible."),
            dict(world_id="late_ordinary_without_permission", part_id="answer", commitment_id="petition_chronology", world=both(fixture.neg(fixture.ref("requested_window_within_deadline")), fixture.neg(fixture.ref("late_permission_granted"))), expectation="refute_positive", predicate_ids=["within_deadline", "late_permission"], source_quote_ids=[policy_id], interpretation="An explicitly late ordinary route without late permission is not licensed."),
            dict(world_id="late_with_permission", part_id="answer", commitment_id="petition_chronology", world=both(fixture.neg(fixture.ref("requested_window_within_deadline")), fixture.ref("late_permission_granted")), expectation="admit_positive", predicate_ids=["within_deadline", "late_permission"], source_quote_ids=[policy_id], interpretation="A separately granted late route remains possible."),
        ],
        source_interpretation="Synthetic chronology boundary; it does not adjudicate the frozen train-395 reference.",
    )
    sealed = contract.seal_contract(public, target, candidate, source, draft)
    return public, target, source, candidate, sealed


def probe_with(candidate, premise):
    changed = copy.deepcopy(candidate)
    changed["premise"] = premise
    return contract.v1.probe(changed, timeout_ms=2000, support=False)


def test_temporal_contract_separates_timely_and_late_routes_without_changing_target_mode():
    public, target, source, candidate, sealed = temporal_case()
    assert contract.qualify(public, target, candidate, source, sealed, candidate)["status"] == "qualified"
    assert probe_with(candidate, fixture.ref("requested_window_within_deadline"))["answer"] == "yes"
    assert probe_with(
        candidate,
        both(
            fixture.neg(fixture.ref("requested_window_within_deadline")),
            fixture.neg(fixture.ref("late_permission_granted")),
        ),
    )["answer"] == "no"
    assert probe_with(
        candidate,
        both(
            fixture.neg(fixture.ref("requested_window_within_deadline")),
            fixture.ref("late_permission_granted"),
        ),
    )["answer"] == "yes"


def test_unknown_result_return_anchor_does_not_invent_deadline_relation_or_permission():
    _, _, _, candidate, _ = temporal_case()
    result = probe_with(candidate, truth())
    assert result["answer"] == "abstain" and result["finding"] == "OPEN", result
