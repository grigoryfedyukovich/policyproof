"""Exercise independently supported one-way conditions through native proof."""

from dataclasses import replace

import pytest

from bench import answer_specific_catalogue_records as catalogue
from bench import answer_specific_directional_rule_qualification as directional
from bench import answer_specific_experiment_io as io
from tests.test_answer_specific_complete_record import initial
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
