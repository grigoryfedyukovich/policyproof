"""State-machine safety properties independent of policies and benchmark labels."""

import json

import pytest
from app.refinement.controller import (
    Budget,
    Controller,
    Reason,
    RefinementStopped,
    State,
    ValidationReceipt,
    fingerprint,
)
from app.refinement.planner import Owner
from pydantic import ValidationError


def started(total=6, per_owner=2):
    return Controller.start(
        fingerprint("public inputs"), fingerprint("A"), Budget(total=total, per_owner=per_owner)
    )


def receipt(controller, candidate):
    return ValidationReceipt(
        context_hash=controller.state.context_hash,
        candidate_hash=fingerprint(candidate),
        schema_valid=True,
        inputs_bound=True,
        generation_valid=True,
    )


def accept(controller, request, candidate):
    controller.prepare((request.request_id,), receipt(controller, candidate))
    controller.finish(fingerprint(candidate))


def test_reservation_is_idempotent_across_process_serialization():
    controller = started()
    first = controller.reserve(Owner.CAR, "supported-defect", fingerprint("missing scope"))
    restarted = Controller(State.model_validate_json(controller.state.model_dump_json()))
    assert restarted.reserve(Owner.CAR, "supported-defect", fingerprint("missing scope")) == first
    assert len(restarted.state.requests) == 1


def test_noop_is_terminal_and_invalidates_other_pending_reviews():
    controller = started()
    request = controller.reserve(Owner.SCENARIO, "omitted fact", fingerprint("fact"))
    controller.reserve(Owner.QUESTION, "target", fingerprint("target"))
    accept(controller, request, "A")
    assert controller.state.stop_reason == Reason.NO_PROGRESS
    assert [r.status for r in controller.state.requests] == ["noop", "invalidated"]
    with pytest.raises(RefinementStopped):
        controller.reserve(Owner.CAR, "new defect", fingerprint("different"))


def test_cycle_is_rejected_before_a_live_transition_is_prepared():
    controller = started()
    first = controller.reserve(Owner.CAR, "scope", fingerprint("one"))
    accept(controller, first, "B")
    second = controller.reserve(Owner.QUESTION, "target", fingerprint("two"))
    with pytest.raises(RefinementStopped, match="cycle"):
        controller.prepare((second.request_id,), receipt(controller, "A"))
    assert controller.state.current_generation == fingerprint("B")
    assert controller.state.in_flight is None


def test_total_budget_bounds_different_defects_and_owners():
    controller = started(total=2)
    for n, owner in enumerate((Owner.CAR, Owner.SCENARIO)):
        request = controller.reserve(owner, "defect", fingerprint(n))
        accept(controller, request, f"generation-{n}")
    with pytest.raises(RefinementStopped, match="exhausted"):
        controller.reserve(Owner.QUESTION, "another", fingerprint("last"))
    assert len(controller.state.requests) == 2


def test_owner_budget_applies_even_when_total_budget_remains():
    controller = started(per_owner=1)
    request = controller.reserve(Owner.CAR, "defect", fingerprint("one"))
    accept(controller, request, "B")
    with pytest.raises(RefinementStopped, match="exhausted"):
        controller.reserve(Owner.CAR, "different", fingerprint("two"))


@pytest.mark.parametrize("field", ["schema_valid", "inputs_bound", "generation_valid"])
def test_invalid_receipts_cannot_prepare_an_application(field):
    controller = started()
    request = controller.reserve(Owner.CAR, "scope", fingerprint("scope"))
    invalid = receipt(controller, "B").model_copy(update={field: False})
    with pytest.raises(RefinementStopped, match="rejected"):
        controller.prepare((request.request_id,), invalid)
    assert controller.state.current_generation == fingerprint("A")
    assert controller.state.in_flight is None


def test_stale_context_receipt_fails_closed():
    controller = started()
    request = controller.reserve(Owner.CAR, "scope", fingerprint("scope"))
    invalid = receipt(controller, "B").model_copy(
        update={"context_hash": fingerprint("different source")}
    )
    with pytest.raises(RefinementStopped, match="rejected"):
        controller.prepare((request.request_id,), invalid)


def test_journal_recovers_complete_write_and_refuses_partial_write():
    controller = started()
    request = controller.reserve(Owner.SCENARIO, "fact", fingerprint("fact"))
    controller.prepare((request.request_id,), receipt(controller, "B"))
    journal = controller.state.model_dump_json()
    incomplete = Controller(State.model_validate_json(journal))
    with pytest.raises(ValueError, match="partial/untracked"):
        incomplete.reconcile(fingerprint("half a batch"))
    complete = Controller(State.model_validate_json(journal))
    complete.reconcile(fingerprint("B"))
    assert complete.state.current_generation == fingerprint("B")
    assert complete.state.in_flight is None
    unchanged = Controller(State.model_validate_json(journal))
    unchanged.reconcile(fingerprint("A"))
    assert unchanged.state.in_flight is None and unchanged.state.requests[0].status == "pending"


def test_untracked_base_edit_is_not_accepted_as_progress():
    with pytest.raises(ValueError, match="untracked base edit"):
        started().reconcile(fingerprint("manual rewrite"))


def test_budget_cannot_be_bypassed_by_editing_counts_in_persisted_state():
    controller = started()
    controller.reserve(Owner.CAR, "scope", fingerprint("scope"))
    raw = json.loads(controller.state.model_dump_json())
    raw["budget"]["total"] = 0
    with pytest.raises(ValidationError, match="budget"):
        State.model_validate(raw)


@pytest.mark.parametrize("field", ["gold", "score", "finding", "desired_answer"])
def test_acceptance_contract_has_no_answer_condition(field):
    raw = receipt(started(), "B").model_dump()
    raw[field] = "VALID"
    with pytest.raises(ValidationError):
        ValidationReceipt.model_validate(raw)


@pytest.mark.parametrize(
    "reason",
    [
        Reason.UNKNOWN_INFORMATION,
        Reason.UNSUPPORTED,
        Reason.SOURCE_REVIEW,
        Reason.NO_TARGET,
        Reason.INCONSISTENT,
    ],
)
def test_real_information_limits_are_distinct_terminal_outcomes(reason):
    controller = started()
    controller.terminal(reason)
    with pytest.raises(RefinementStopped) as caught:
        controller.reserve(Owner.CAR, "guess", fingerprint("missing"))
    assert caught.value.reason == reason
