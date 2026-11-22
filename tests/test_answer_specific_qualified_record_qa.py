"""Verify the qualified record-rule release through registration and replay."""

from dataclasses import replace
from json import loads
from pathlib import Path

import pytest

from bench import answer_specific_catalogue_records as catalogue
from bench import answer_specific_complete_record as complete
from bench import answer_specific_experiment_io as io
from bench import answer_specific_prediction_recovery as recovery
from bench import answer_specific_record_qa_v1 as record
from bench import repair_evaluation_v2 as evaluation
from bench.answer_specific_record_rule import RecordRule
from tests.test_answer_specific_complete_record import SCOPE, initial
from tests.test_answer_specific_prediction_recovery import forbid_dispatch

OR = RecordRule.model_validate(
    {"any_of": [[{"field_index": 0, "equals": "yes"}], [{"field_index": 1, "equals": "yes"}]]}
)


def register(tmp_path, replies, rule=OR, *, direction=None, condition=None, subjects=None):
    request = initial()
    qualification = {
        None: "if and only if",
        "necessary": "only if",
        "sufficient": "if",
    }[direction]
    if condition is None:
        condition = "the room is open or a manager has recorded an override"
    public = {
        **request["public"],
        "policy_text": f"Members may reserve the room {qualification} {condition}.",
    }
    target = evaluation.seal_target(public, request["semantic_target"]["target"])
    observations = (
        ("open", "Is the room open?"),
        ("override", "Has a manager recorded an override?"),
        ("certificate", "Does this reservation have a valid certificate?"),
    )
    if subjects is None:
        subjects = ("the stated room and member",) * len(replies)
    required = tuple(
        (
            catalogue.CatalogueFact(
                "reservation register",
                subject,
                field,
                SCOPE,
                question,
                io._digest(b"reservation register"),
                reply,
            ),
            public["policy_text"],
        )
        for (field, question), reply, subject in zip(
            observations[: len(replies)], replies, subjects, strict=True
        )
    )
    return catalogue.register_catalogue(
        tmp_path,
        public,
        required=required,
        semantic_target=target,
        argv=["unused-model"],
        cwd=tmp_path,
        timeout_seconds=10,
        rule=rule,
        direction=direction,
    )


@pytest.mark.parametrize(
    ("replies", "answer", "support", "receipts"),
    [
        (("yes", "unknown"), "yes", [0], 1),
        (("unknown", "yes"), "yes", [1], 2),
        (("no", "no"), "no", [0, 1], 2),
        (("no", "unknown"), "abstain", [], 2),
    ],
)
def test_rule_releases_only_invariant_answers(
    tmp_path, monkeypatch, replies, answer, support, receipts
):
    digest, lookup = register(tmp_path, replies)
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    state = catalogue.resume_catalogue(tmp_path, registration_sha256=digest, lookup=lookup)
    assert state["route"] == "qualified_record_rule" and state["status"] == "finished"
    assert state["outcome"]["answer"] == answer
    assert not state["stages"]
    captured = state["required_record_receipts"]
    assert len(captured) == receipts
    witnessed = state["outcome"].get("support", [])
    assert [item["field_index"] for item in witnessed] == support
    for item, index in zip(witnessed, support, strict=True):
        assert item["observation"] == lookup.facts[index].observation()
        assert item["receipt_sha256"] == io._digest(io._canonical(captured[index]))
    assert record.resume(tmp_path, registration_sha256=digest) == state
    assert (tmp_path / "required-reply-2").exists() == (receipts == 2)


def test_rule_will_hold_an_opposite_reply_under_the_same_scope(tmp_path, monkeypatch):
    digest, lookup = register(tmp_path, ("no", "no"))
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    pending = record.resume(tmp_path, registration_sha256=digest)
    raw = complete.scoped_reply_bytes({**lookup.facts[0].observation(), "reply": "yes"})
    io.capture_reply(Path(pending["reply_directory"]), pending["request_sha256"], raw)
    outcome = catalogue.resume_catalogue(tmp_path, registration_sha256=digest, lookup=lookup)
    assert outcome["outcome"] == {"answer": "abstain", "reason": "scoped_record_reply_invalid"}
    assert not outcome["stages"] and not outcome["required_record_receipts"]


def test_rule_that_needs_no_record_proof_is_held(tmp_path, monkeypatch):
    tautology = RecordRule.model_validate(
        {
            "any_of": [
                [{"field_index": 0, "equals": "yes"}],
                [{"field_index": 0, "equals": "no"}, {"field_index": 1, "equals": "yes"}],
                [{"field_index": 1, "equals": "no"}],
            ]
        }
    )
    digest, lookup = register(tmp_path, ("yes", "no"), tautology)
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    outcome = catalogue.resume_catalogue(tmp_path, registration_sha256=digest, lookup=lookup)
    assert outcome["outcome"] == {
        "answer": "abstain",
        "reason": "qualified_record_rule_no_fact_support",
    }
    assert not outcome["stages"] and not outcome["required_record_receipts"]


def test_reopening_a_sealed_catalogue_hold_needs_no_publication_or_saved_provider(
    tmp_path, monkeypatch
):
    pin, lookup = register(tmp_path, ("no", "unknown"))
    with pytest.raises(ValueError, match="sealed qualified catalogue hold"):
        catalogue.reopen_catalogue_hold(tmp_path, registration_sha256=pin)
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    result = catalogue.resume_catalogue(tmp_path, registration_sha256=pin, lookup=lookup)
    with monkeypatch.context() as guard:
        guard.setattr(recovery, "_publish", forbid_dispatch)
        guard.setattr(Path, "mkdir", forbid_dispatch)
        reopened = catalogue.reopen_catalogue_hold(tmp_path, registration_sha256=pin)
        assert lookup == reopened
        assert record.resume(tmp_path, registration_sha256=pin, dispatch=False) == result

    (reply,) = (tmp_path / "required-reply-1").glob("j-*/response.json")
    reply.write_bytes(b'{"fields":[]}')
    with pytest.raises(ValueError, match="frozen bytes changed"):
        catalogue.reopen_catalogue_hold(tmp_path, registration_sha256=pin)


@pytest.mark.parametrize(
    ("direction", "facts", "expected"),
    [
        ("necessary", ("no", "no"), "no"),
        ("necessary", ("yes", "unknown"), "abstain"),
        ("sufficient", ("yes", "unknown"), "yes"),
        ("sufficient", ("no", "no"), "abstain"),
    ],
)
def test_one_way_rules_never_infer_the_converse(tmp_path, monkeypatch, direction, facts, expected):
    digest, lookup = register(tmp_path, facts, direction=direction)
    registration = recovery._checked(tmp_path / "registration.json", digest)
    assert b'"direction":' in registration
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    state = catalogue.resume_catalogue(tmp_path, registration_sha256=digest, lookup=lookup)
    outcome = state["outcome"]
    assert outcome["answer"] == expected
    if expected == "abstain":
        assert outcome["reason"] == "qualified_record_rule_missing_converse"
        assert outcome["direction"] == direction
    else:
        assert outcome["reason"] == "qualified_record_rule_proved"


@pytest.mark.parametrize(
    ("direction", "when_yes", "when_no"),
    [(None, "yes", "no"), ("necessary", None, "no"), ("sufficient", "yes", None)],
)
def test_unresolved_rule_explains_only_pivotal_facts_without_changing_evidence(
    tmp_path, monkeypatch, direction, when_yes, when_no
):
    digest, lookup = register(tmp_path, ("no", "unknown"), direction=direction)
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    assert (
        catalogue.explain_catalogue_hold(tmp_path, registration_sha256=digest, lookup=lookup)
        is None
    )
    result = catalogue.resume_catalogue(tmp_path, registration_sha256=digest, lookup=lookup)
    assert result["outcome"]["reason"] == "qualified_record_rule_unresolved"
    result_path = tmp_path / "result.json"
    previous = result_path.read_bytes()
    plan = catalogue.explain_catalogue_hold(tmp_path, registration_sha256=digest, lookup=lookup)
    assert plan is not None and plan.missing == (lookup.facts[1],)
    assert plan.completions.yes_completion == ("no", "yes")
    assert plan.completions.no_completion == ("no", "no")
    assert plan.followups == (catalogue.CatalogueFollowup(1, lookup.facts[1], when_yes, when_no),)
    assert result_path.read_bytes() == previous


def test_followup_prioritizes_a_record_that_could_resolve_the_hold_alone(tmp_path, monkeypatch):
    specification = RecordRule.model_validate(
        {
            "any_of": [
                [{"field_index": 0, "equals": "yes"}, {"field_index": 1, "equals": "yes"}],
                [{"field_index": 2, "equals": "yes"}],
            ]
        }
    )
    digest, lookup = register(
        tmp_path,
        ("unknown", "unknown", "unknown"),
        specification,
        condition="the room is open with a manager override, or the reservation has a certificate",
    )
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    initial = catalogue.resume_catalogue(tmp_path, registration_sha256=digest, lookup=lookup)
    assert initial["outcome"]["reason"] == "qualified_record_rule_unresolved"
    plan = catalogue.explain_catalogue_hold(tmp_path, registration_sha256=digest, lookup=lookup)
    assert plan is not None and plan.missing == lookup.facts
    assert plan.followups == (
        catalogue.CatalogueFollowup(2, lookup.facts[2], "yes", None),
        catalogue.CatalogueFollowup(0, lookup.facts[0], None, None),
        catalogue.CatalogueFollowup(1, lookup.facts[1], None, None),
    )


@pytest.mark.parametrize(
    ("direction", "subjects", "expected"),
    [
        (None, ("room", "room"), [((0, 1), ("yes", "no"))]),
        (None, ("room", "different room"), [((0,), ("yes",)), ((1,), ("yes",))]),
        ("necessary", ("room", "room"), [((0, 1), ("no",))]),
        ("necessary", ("room", "different room"), []),
        ("sufficient", ("room", "room"), [((0, 1), ("yes",))]),
    ],
)
def test_one_record_can_resolve_fields_that_would_require_two_distinct_replies(
    tmp_path, monkeypatch, direction, subjects, expected
):
    pin, lookup = register(tmp_path, ("unknown", "unknown"), direction=direction, subjects=subjects)
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    catalogue.resume_catalogue(tmp_path, registration_sha256=pin, lookup=lookup)
    assessment = catalogue.assess_catalogue_acquisition(
        tmp_path, registration_sha256=pin, lookup=lookup, reachable_fields=(1, 0)
    )
    status = "one_record_may_resolve" if expected else "requires_multiple_records"
    assert assessment.status == status and assessment.pivotal_fields == (0, 1)
    result = catalogue.plan_catalogue_record_followups(
        tmp_path, registration_sha256=pin, lookup=lookup, reachable_fields=(1, 0)
    )
    assert result == assessment.followups
    assert [(plan.field_indices, plan.possible_answers) for plan in result] == expected
    assert all(plan.facts == tuple(lookup.facts[i] for i in plan.field_indices) for plan in result)
    with pytest.raises(ValueError, match="reachable"):
        catalogue.plan_catalogue_record_followups(
            tmp_path, registration_sha256=pin, lookup=lookup, reachable_fields=(10,)
        )


def test_acquisition_reason_separates_missing_records_and_a_rule_gap(tmp_path, monkeypatch):
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    pending, only_needed = tmp_path / "pending", tmp_path / "already_observed"
    pending.mkdir()
    only_needed.mkdir()
    pin, lookup = register(pending, ("no", "unknown"))
    assert (
        catalogue.assess_catalogue_acquisition(
            pending, registration_sha256=pin, lookup=lookup, reachable_fields=(0, 1)
        ).status
        == "not_a_qualified_hold"
    )
    catalogue.resume_catalogue(pending, registration_sha256=pin, lookup=lookup)
    assert catalogue.assess_catalogue_acquisition(
        pending, registration_sha256=pin, lookup=lookup, reachable_fields=(0,)
    ) == catalogue.CatalogueAcquisition("missing_reachable_fields", (1,))

    pin, lookup = register(only_needed, ("yes", "unknown"), direction="necessary")
    catalogue.resume_catalogue(only_needed, registration_sha256=pin, lookup=lookup)
    assert catalogue.assess_catalogue_acquisition(
        only_needed, registration_sha256=pin, lookup=lookup, reachable_fields=(0, 1)
    ) == catalogue.CatalogueAcquisition("rule_leaves_outcome_open")


@pytest.mark.parametrize(
    ("direction", "observed_value", "answer"),
    [("necessary", "yes", "no"), ("sufficient", "no", "yes")],
)
def test_inverted_followup_matches_one_way_supplemental_proof(
    tmp_path, monkeypatch, direction, observed_value, answer
):
    specification = RecordRule.model_validate(
        {"any_of": [[{"field_index": 0, "equals": "yes"}, {"field_index": 1, "equals": "no"}]]}
    )
    parent, child = tmp_path / "parent", tmp_path / "followup"
    parent.mkdir()
    child.mkdir()
    pin, lookup = register(
        parent,
        ("yes", "unknown"),
        specification,
        direction=direction,
        condition="the room is open and a manager has not recorded an override",
    )
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    catalogue.resume_catalogue(parent, registration_sha256=pin, lookup=lookup)
    plan = catalogue.explain_catalogue_hold(parent, registration_sha256=pin, lookup=lookup)
    assert plan is not None and plan.followups == (
        catalogue.CatalogueFollowup(
            1,
            lookup.facts[1],
            "no" if direction == "necessary" else None,
            "yes" if direction == "sufficient" else None,
        ),
    )
    observed = replace(lookup.facts[1], reply=observed_value, snapshot_sha256=io._digest(b"reply"))
    child_pin, child_lookup = catalogue.register_catalogue_followup(
        child,
        parent_directory=parent,
        parent_registration_sha256=pin,
        parent_lookup=lookup,
        supplemental={1: observed},
    )
    child_result = catalogue.resume_catalogue(
        child, registration_sha256=child_pin, lookup=child_lookup
    )
    assert child_result["outcome"]["answer"] == answer
    assert child_result["outcome"]["reason"] == "qualified_record_rule_proved"


@pytest.mark.parametrize("reply", ["yes", "no"])
def test_supplemental_fact_creates_a_new_proof_with_the_same_target(tmp_path, monkeypatch, reply):
    parent, child = tmp_path / "original", tmp_path / "followup"
    parent.mkdir()
    child.mkdir()
    pin, lookup = register(parent, ("no", "unknown"))
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    original = catalogue.resume_catalogue(parent, registration_sha256=pin, lookup=lookup)
    assert original["outcome"]["answer"] == "abstain"
    previous = {path: path.read_bytes() for path in parent.rglob("*") if path.is_file()}
    added = replace(lookup.facts[1], reply=reply, snapshot_sha256=io._digest(b"supplement"))
    kwargs = {
        "parent_directory": parent,
        "parent_registration_sha256": pin,
        "parent_lookup": lookup,
        "supplemental": {1: added},
    }
    child_pin, child_lookup = catalogue.register_catalogue_followup(child, **kwargs)
    old = loads(previous[parent / "registration.json"])
    new = loads(recovery._checked(child / "registration.json", child_pin))
    assert old["initial_request"] == new["initial_request"]
    assert old["rule_lookup"]["rule"] == new["rule_lookup"]["rule"]
    assert new["rule_lookup"]["prior_hold"] == {
        "registration_sha256": pin,
        "result_sha256": io._digest(previous[parent / "result.json"]),
        "supplemented_fields": [1],
    }
    state = catalogue.resume_catalogue(child, registration_sha256=child_pin, lookup=child_lookup)
    assert state["outcome"]["answer"] == reply
    assert not state["stages"]
    assert catalogue.register_catalogue_followup(child, **kwargs) == (child_pin, child_lookup)
    assert {path: path.read_bytes() for path in parent.rglob("*") if path.is_file()} == previous


def test_supplement_cannot_replace_a_known_or_different_field(tmp_path, monkeypatch):
    parent, child = tmp_path / "original", tmp_path / "followup"
    parent.mkdir()
    child.mkdir()
    pin, lookup = register(parent, ("no", "unknown"))
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    catalogue.resume_catalogue(parent, registration_sha256=pin, lookup=lookup)
    kwargs = {
        "parent_directory": parent,
        "parent_registration_sha256": pin,
        "parent_lookup": lookup,
    }
    with pytest.raises(ValueError, match="pivotal unknown"):
        catalogue.register_catalogue_followup(
            child, supplemental={0: replace(lookup.facts[0], reply="yes")}, **kwargs
        )
    wrong = replace(lookup.facts[1], scope="another day", reply="yes")
    with pytest.raises(ValueError, match="exact record field and scope"):
        catalogue.register_catalogue_followup(child, supplemental={1: wrong}, **kwargs)
    assert not list(child.iterdir())
