"""Exercise independently supported one-way conditions through native proof."""

from dataclasses import replace

import pytest

from bench import answer_specific_catalogue_records as catalogue
from bench import answer_specific_directional_rule_qualification as directional
from bench import answer_specific_experiment_io as io
from bench import answer_specific_prediction_recovery as recovery
from bench import answer_specific_record_followup as followup
from tests.test_answer_specific_complete_record import initial
from tests.test_answer_specific_prediction_recovery import forbid_dispatch
from tests.test_answer_specific_rule_qualification import capture

POLICY = (
    "Only an open room can be reserved. A member who is not suspended may reserve an open room."
)


def request(nonce):
    original = initial()
    return directional.prepare_review(
        {**original["public"], "policy_text": POLICY},
        semantic_target=original["semantic_target"],
        record_coverage=[
            {**field, "policy_clause": POLICY} for field in original["record_coverage"]
        ],
        review_id="j-" + nonce * 24,
    )


def condition(*terms):
    return {
        "rule": {"any_of": [[{"field_index": i, "equals": v} for i, v in term] for term in terms]},
        "policy_excerpt": POLICY,
    }


def draft(request, *, weaker=False):
    return {
        "necessary": condition(((0, "yes"),), ((1, "yes"),))
        if weaker
        else condition(((0, "yes"),)),
        "sufficient": condition(((0, "yes"), (1, "no"))),
        "policy_evidence_ids": [
            entry["citation_id"]
            for entry in request["citation_catalog"]
            if entry["source"] == "policy_text"
        ],
        "context_evidence_ids": [
            entry["citation_id"]
            for entry in request["citation_catalog"]
            if entry["source"] != "policy_text"
        ],
        "reason": "An open room is required. Absence of suspension supplies a sufficient route.",
    }


def facts(request, replies):
    return tuple(
        catalogue.CatalogueFact(
            **field["record_identity"],
            question=field["primitive_question"],
            snapshot_sha256=io._digest(b"register"),
            reply=reply,
        )
        for field, reply in zip(request["fields"], replies, strict=True)
    )


@pytest.mark.parametrize(
    ("replies", "expected"),
    [
        (("no", "no"), "no"),
        (("yes", "no"), "yes"),
        (("yes", "unknown"), None),
        (("no", "unknown"), None),
    ],
)
def test_different_reviewed_conditions_only_release_their_shared_proof(tmp_path, replies, expected):
    a, b = request("a"), request("b")
    data = facts(a, replies)
    state = directional.register_reviewed_catalogue(
        tmp_path,
        first=capture(a, draft(a)),
        second=capture(b, draft(b, weaker=True)),
        facts=data,
        argv=["/usr/bin/false"],
        cwd=tmp_path,
        timeout_seconds=1,
    )
    if expected is None:
        assert state is None and not list(tmp_path.iterdir())
    else:
        assert state is not None
        pin, lookup = state
        result = catalogue.resume_catalogue(tmp_path, registration_sha256=pin, lookup=lookup)
        assert result["outcome"]["answer"] == expected
        assert lookup.facts == data
        assert not result["stages"]


def test_contradictory_implications_and_scope_mismatch_fail_closed(tmp_path):
    a, b = request("a"), request("b")
    bad = draft(a)
    bad["sufficient"] = condition(((0, "no"),))
    with pytest.raises(ValueError, match="must imply"):
        directional.verify_review(capture(a, bad))
    recorded = facts(a, ("no", "no"))
    other_scope = (recorded[0], replace(recorded[1], scope="a different day"))
    with pytest.raises(ValueError, match="reviewed field and scope"):
        directional.register_reviewed_catalogue(
            tmp_path,
            first=capture(a, draft(a)),
            second=capture(b, draft(b, weaker=True)),
            facts=other_scope,
            argv=["/usr/bin/false"],
            cwd=tmp_path,
            timeout_seconds=1,
        )
    assert not list(tmp_path.iterdir())


def test_available_record_identity_survives_projection_of_reviewed_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    original = initial()
    parent, original_order, resolved_order, wrong_scope = (
        tmp_path / name for name in ("qualified", "inventory", "field-indices", "wrong-scope")
    )
    for directory in (parent, original_order, resolved_order, wrong_scope):
        directory.mkdir()
    offered = [
        {**field, "policy_clause": POLICY} for field in reversed(original["record_coverage"])
    ]
    reviews = []
    for nonce in ("a", "b"):
        request = directional.prepare_review(
            {**original["public"], "policy_text": POLICY},
            semantic_target=original["semantic_target"],
            record_coverage=offered,
            review_id="j-" + nonce * 24,
        )
        reply = {**draft(request), "necessary": condition(((1, "yes"),)), "sufficient": None}
        reviews.append(capture(request, reply))
    admitted = directional.register_prospective_catalogue(
        parent,
        first=reviews[0],
        second=reviews[1],
        facts=(None, None),
        argv=["/usr/bin/false"],
        cwd=parent,
        timeout_seconds=1,
    )
    assert admitted is not None
    pin, lookup = admitted
    assert tuple(fact.identity() for fact in lookup.facts) == (offered[1]["record_identity"],)
    catalogue.resume_catalogue(parent, registration_sha256=pin, lookup=lookup)
    binding = {
        "parent_directory": parent,
        "parent_registration_sha256": pin,
        "parent_lookup": lookup,
    }
    scope = lookup.facts[0].record_scope
    ticket = followup.prepare_record(original_order, **binding, reachable_records=(scope,))
    comparison = followup.prepare_record(resolved_order, **binding, reachable_fields=(0,))
    assert ticket.field_indices == comparison.field_indices == (0,)
    assert ticket.request_sha256 == comparison.request_sha256
    assert (
        followup.prepare_record(
            wrong_scope,
            **binding,
            reachable_records=(replace(scope, scope="a different room and day"),),
        )
        is None
    )
    assert not list(wrong_scope.iterdir())


@pytest.mark.parametrize(
    ("observations", "ranked", "values", "answer", "support"),
    [
        (
            ("yes", None),
            [(1, None, "yes")],
            {1: "no"},
            "yes",
            [0, 1],
        ),
        (
            (None, "no"),
            [(0, "yes", "no")],
            {0: "no"},
            "no",
            [0, 1],
        ),
        (
            ("no", None),
            [(1, None, "no")],
            {1: "yes"},
            "abstain",
            [],
        ),
        (
            (None, None),
            [(0, None, None), (1, None, None)],
            {0: "yes", 1: "no"},
            "yes",
            [0, 1],
        ),
    ],
)
def test_prospective_hold_and_record_followup(
    tmp_path, monkeypatch, observations, ranked, values, answer, support
):
    monkeypatch.setattr(recovery.subprocess, "run", forbid_dispatch)
    parent = tmp_path / "parent"
    parent.mkdir()
    a, b = request("a"), request("b")
    known = facts(a, tuple(value or "unknown" for value in observations))
    no_unobserved_pin = io._digest(b"register")
    supplied = tuple(
        fact if value is not None else None for value, fact in zip(observations, known, strict=True)
    )
    pin, lookup = directional.register_prospective_catalogue(
        parent,
        first=capture(a, draft(a)),
        second=capture(b, draft(b, weaker=True)),
        facts=supplied,
        argv=["/usr/bin/false"],
        cwd=tmp_path,
        timeout_seconds=1,
    )
    for fact, value in zip(lookup.facts, observations, strict=True):
        assert fact.reply == (value or "unknown")
        assert (fact.snapshot_sha256 == no_unobserved_pin) == (value is not None)
    held = catalogue.resume_catalogue(parent, registration_sha256=pin, lookup=lookup)
    assert held["outcome"]["reason"] == "qualified_record_rule_unresolved"
    plan = catalogue.explain_catalogue_hold(parent, registration_sha256=pin, lookup=lookup)
    assert plan is not None
    assert [
        (item.field_index, item.outcome_if_yes, item.outcome_if_no) for item in plan.followups
    ] == ranked
    before = {p: p.read_bytes() for p in parent.rglob("*") if p.is_file()}
    child = tmp_path / "followup"
    child.mkdir()
    child_pin, child_lookup = catalogue.register_catalogue_followup(
        child,
        parent_directory=parent,
        parent_registration_sha256=pin,
        parent_lookup=lookup,
        supplemental={
            index: replace(lookup.facts[index], reply=value, snapshot_sha256=io._digest(b"new"))
            for index, value in values.items()
        },
    )
    result = catalogue.resume_catalogue(child, registration_sha256=child_pin, lookup=child_lookup)
    assert result["outcome"]["answer"] == answer and not result["stages"]
    assert [row["field_index"] for row in result["outcome"].get("support", [])] == support
    assert all(path.read_bytes() == body for path, body in before.items())
    assert set(before) == {p for p in parent.rglob("*") if p.is_file()}


def test_one_sided_review_cannot_license_the_other_reviewers_outcome(tmp_path):
    a, b = request("a"), request("b")
    left, right = draft(a), draft(b)
    right["sufficient"] = None
    pin, lookup = directional.register_prospective_catalogue(
        tmp_path,
        first=capture(a, left),
        second=capture(b, right),
        facts=(None, None),
        argv=["/usr/bin/false"],
        cwd=tmp_path,
        timeout_seconds=1,
    )
    assert len(lookup.facts) == 1
    catalogue.resume_catalogue(tmp_path, registration_sha256=pin, lookup=lookup)
    plan = catalogue.explain_catalogue_hold(tmp_path, registration_sha256=pin, lookup=lookup)
    assert plan is not None and plan.completions.yes_completion is None
    assert plan.completions.no_completion == ("no",)
    assert plan.followups == (catalogue.CatalogueFollowup(0, lookup.facts[0], None, "no"),)


def test_disjoint_rule_clauses_do_not_require_citing_intervening_text(tmp_path):
    original = initial()
    required = "Only an open room can be reserved."
    unrelated = "For equipment reservations, see the help desk."
    sufficient = "A member who is not suspended may reserve an open room."
    policy = "\n\n".join((required, unrelated, sufficient))

    def build(protocol, nonce="b"):
        return directional.prepare_review(
            {**original["public"], "policy_text": policy},
            semantic_target=original["semantic_target"],
            record_coverage=[
                {**field, "policy_clause": clause}
                for field, clause in zip(
                    original["record_coverage"], (required, sufficient), strict=True
                )
            ],
            review_id="j-" + nonce * 24,
            protocol=protocol,
        )

    def cited(request):
        reply = draft(request)
        reply["policy_evidence_ids"] = [
            entry["citation_id"]
            for entry in request["citation_catalog"]
            if entry["source"] == "policy_text" and entry["quote"] != unrelated
        ]
        return reply

    old = build(directional.PROTOCOL)
    old_reply = cited(old)
    old_reply["necessary"]["policy_excerpt"] = required
    old_reply["sufficient"]["policy_excerpt"] = policy
    with pytest.raises(ValueError, match="operative rule and field clauses"):
        directional.verify_review(capture(old, old_reply))

    new = build(directional.PROTOCOL_V4)
    new_reply = cited(new)
    for name, quotes in [("necessary", [required]), ("sufficient", [required, sufficient])]:
        new_reply[name].pop("policy_excerpt")
        new_reply[name]["policy_excerpts"] = quotes
    _, result = directional.verify_review(capture(new, new_reply))
    assert result.sufficient.policy_excerpts == (required, sufficient)
    second = build(directional.PROTOCOL_V4, nonce="c")
    pin, lookup = directional.register_reviewed_catalogue(
        tmp_path,
        first=capture(new, new_reply),
        second=capture(second, new_reply),
        facts=facts(new, ("yes", "no")),
        argv=["/usr/bin/false"],
        cwd=tmp_path,
        timeout_seconds=1,
    )
    proof = catalogue.resume_catalogue(tmp_path, registration_sha256=pin, lookup=lookup)
    assert proof["outcome"]["answer"] == "yes" and not proof["stages"]
    for wrong in ([], [required + " " + sufficient], [required, sufficient, unrelated]):
        new_reply["sufficient"]["policy_excerpts"] = wrong
        with pytest.raises(ValueError):
            directional.verify_review(capture(new, new_reply))
