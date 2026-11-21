"""Validate binding, scope and implication in source-only rule drafting."""

from dataclasses import replace
from json import loads

import pytest

from bench import answer_specific_catalogue_records as catalogue
from bench import answer_specific_experiment_io as io
from bench import answer_specific_rule_qualification as qualify
from tests.test_answer_specific_complete_record import initial


def request(review_id, *, target=True):
    original = initial()
    policy = "Members may reserve the room if and only if it is open and they are not suspended."
    return qualify.prepare_review(
        {**original["public"], "policy_text": policy},
        semantic_target=original["semantic_target"] if target else None,
        record_coverage=[
            {**field, "policy_clause": policy} for field in original["record_coverage"]
        ],
        review_id="j-" + review_id * 24,
    )


def draft(request, *, direction=None, second="no", reverse=False):
    term = [{"field_index": 0, "equals": "yes"}, {"field_index": 1, "equals": second}]
    return {
        "rule": {"any_of": [term[::-1] if reverse else term]},
        "direction": direction,
        "policy_excerpt": request["public"]["policy_text"],
        "reason": "The rule applies to the exact room register.",
        "policy_evidence_ids": [
            row["citation_id"]
            for row in request["citation_catalog"]
            if row["source"] == "policy_text"
        ],
        "context_evidence_ids": [
            row["citation_id"]
            for row in request["citation_catalog"]
            if row["source"] != "policy_text"
        ],
    }


def capture(request, reply):
    body, raw = io._canonical(request), io._canonical(reply)
    return qualify.Capture(body, raw, io._capture_receipt(io._digest(body), raw))


def test_agreement_is_logical_and_cannot_strengthen_direction():
    a, b = request("a"), request("b")
    first = capture(a, draft(a))
    second = capture(b, draft(b, direction="necessary", reverse=True))
    assert qualify.agree(first, second).direction == "necessary"
    assert qualify.agree(first, capture(b, draft(b, second="yes"))) is None
    assert qualify.agree(capture(a, draft(a, direction="sufficient")), second) is None
    with pytest.raises(ValueError, match="distinct reviews"):
        qualify.agree(first, first)


def test_unsupported_scope_and_uncited_clauses_cannot_create_a_candidate():
    unbound = request("a", target=False)
    with pytest.raises(ValueError, match="explicit record-only target"):
        qualify.verify_review(capture(unbound, draft(unbound)))
    bound = request("a")
    response = draft(bound)
    response["policy_excerpt"] = "A manager can override the register."
    with pytest.raises(ValueError, match="operative rule"):
        qualify.verify_review(capture(bound, response))
    response = draft(bound)
    response["context_evidence_ids"] = [
        row["citation_id"] for row in bound["citation_catalog"] if row["source"] == "question"
    ]
    with pytest.raises(ValueError, match="original action and record scope"):
        qualify.verify_review(capture(bound, response))


def test_reply_is_bound_to_exact_request_bytes():
    a, b = request("a"), request("b")
    first = capture(a, draft(a))
    forged = qualify.Capture(io._canonical(b), first.reply_bytes, first.receipt)
    with pytest.raises(ValueError, match="does not bind"):
        qualify.verify_review(forged)


def test_agreed_reviews_bind_the_exact_facts_at_proof_registration(tmp_path):
    a, b = request("a"), request("b")
    first, second = capture(a, draft(a)), capture(b, draft(b))
    facts = tuple(
        catalogue.CatalogueFact(
            **field["record_identity"],
            question=field["primitive_question"],
            snapshot_sha256=io._digest(b"register"),
            reply=reply,
        )
        for field, reply in zip(a["fields"], ("yes", "no"), strict=True)
    )
    options = {"argv": ["/usr/bin/false"], "cwd": tmp_path, "timeout_seconds": 1}
    assert (
        qualify.register_reviewed_catalogue(
            tmp_path, first=first, second=capture(b, draft(b, second="yes")), facts=facts, **options
        )
        is None
    )
    wrong = (replace(facts[0], subject="other room"), facts[1])
    with pytest.raises(ValueError, match="does not match"):
        qualify.register_reviewed_catalogue(
            tmp_path, first=first, second=second, facts=wrong, **options
        )
    assert not list(tmp_path.iterdir())

    registered = qualify.register_reviewed_catalogue(
        tmp_path, first=first, second=second, facts=facts, **options
    )
    assert registered is not None
    pin, lookup = registered
    registration = loads((tmp_path / "registration.json").read_bytes())
    assert registration["rule_lookup"]["source_review_receipt_sha256s"] == [
        io._digest(io._canonical(review.receipt)) for review in (first, second)
    ]
    result = catalogue.resume_catalogue(tmp_path, registration_sha256=pin, lookup=lookup)
    assert result["outcome"]["answer"] == "yes"
    assert not result["stages"]


def test_selective_review_can_ignore_a_different_scope_but_cannot_lookup_it(tmp_path):
    original = request("a")
    fields = [
        {key: value for key, value in field.items() if key != "field_index"}
        for field in original["fields"]
    ]
    decoy = {
        **fields[0],
        "primitive_question": "Was the room open yesterday?",
        "scenario_excerpt": "yesterday's unrelated room register",
        "record_identity": {**fields[0]["record_identity"], "scope": "yesterday"},
    }
    offered = [fields[0], decoy, fields[1]]

    def review(review_id, protocol):
        return qualify.prepare_review(
            original["public"],
            semantic_target=original["semantic_target"],
            record_coverage=offered,
            review_id=review_id,
            protocol=protocol,
        )

    a = review("j-" + "a" * 24, qualify.PROTOCOL_V2)
    b = review("j-" + "b" * 24, qualify.PROTOCOL_V2)
    body = draft(a)
    body["rule"]["any_of"][0][1]["field_index"] = 2
    first, second = capture(a, body), capture(b, body)
    assert qualify.agree(first, second) is not None
    wide = review("j-" + "c" * 24, qualify.PROTOCOL)
    with pytest.raises(ValueError, match="must reference every required field"):
        qualify.verify_review(capture(wide, body))
    with pytest.raises(ValueError, match="scenario excerpts"):
        qualify.verify_review(capture(a, draft(a)))

    factual = tuple(
        catalogue.CatalogueFact(
            **field["record_identity"],
            question=field["primitive_question"],
            snapshot_sha256=io._digest(b"the current register"),
            reply=reply,
        )
        for field, reply in zip(fields, ("yes", "no"), strict=True)
    )
    registered = qualify.register_reviewed_catalogue(
        tmp_path,
        first=first,
        second=second,
        facts=(factual[0], None, factual[1]),
        argv=["/usr/bin/false"],
        cwd=tmp_path,
        timeout_seconds=1,
    )
    assert registered is not None
    digest, lookup = registered
    state = catalogue.resume_catalogue(tmp_path, registration_sha256=digest, lookup=lookup)
    assert state["outcome"]["answer"] == "yes"
    assert lookup.facts == factual
    assert [entry["field_index"] for entry in state["outcome"]["support"]] == [0, 1]
