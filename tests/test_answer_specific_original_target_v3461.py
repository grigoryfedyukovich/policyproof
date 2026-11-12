"""V3.4.6.1 fixes model-visible fields without changing native acceptance."""

import copy

import pytest
from test_answer_specific_original_target_v343 import raw
from test_answer_specific_original_target_v346 import prepare, review_reply

from bench import answer_specific_original_target_v346 as old
from bench import answer_specific_original_target_v3461 as P


def test_schema_forbids_source_self_identity_links():
    bundle, _, proposal, _ = prepare()
    req = P.prepare_review_request(bundle, proposal)
    for _fid, schema in req["response_schema"]["properties"]["fact_assessments"][
        "properties"
    ].items():
        assert schema["allOf"][-1]["properties"]["source_fact_id"] == {"const": None}
        assert schema["allOf"][-1]["properties"]["correspondence"] == {"const": None}
    P.verify_review_request(bundle, req)


def test_native_acceptance_and_resolution_are_unchanged_for_compliant_reply():
    bundle, _, proposal, native = prepare()
    req = P.prepare_review_request(bundle, proposal)
    data = raw(review_reply(req))
    a = old.validate_review(bundle, native, data)
    b = P.validate_review(bundle, req, data)
    assert b == {**a, "format": P.REVIEW_FORMAT, "request_sha256": req["request_sha256"]}
    assert b["status"] == "valid"
    result = P.resolve_lanes(bundle, {"original": proposal}, {"original": (req, b)})
    assert result["original_target_primary"]["answer"] == "yes"


def test_old_rejected_self_link_is_still_rejected_not_adapted():
    bundle, _, proposal, native = prepare()
    req = P.prepare_review_request(bundle, proposal)
    reply = review_reply(req)
    reply["fact_assessments"]["a000"]["source_fact_id"] = "a000"
    data = raw(reply)
    assert old.validate_review(bundle, native, data)["status"] == "invalid"
    result = P.validate_review(bundle, req, data)
    assert result["status"] == "invalid" and result["raw_hex"] == data.hex()


@pytest.mark.parametrize("change", ["schema", "candidate"])
def test_request_reconstruction_remains_strict(change):
    bundle, _, proposal, _ = prepare()
    req = copy.deepcopy(P.prepare_review_request(bundle, proposal))
    if change == "schema":
        req["response_schema"]["properties"]["fact_assessments"]["properties"]["a000"][
            "allOf"
        ].pop()
    else:
        req["frozen_candidate"]["answer"] = "no"
    req.pop("request_sha256")
    req = old.legacy._seal(req)
    with pytest.raises(ValueError):
        P.verify_review_request(bundle, req)


def test_candidate_correspondence_fields_remain_available_only_in_candidate_row():
    bundle, _, proposal, _ = prepare(uncertainty="Whether these are formal training hours.")
    req = P.prepare_review_request(bundle, proposal)
    props = req["response_schema"]["properties"]["fact_assessments"]["properties"]
    assert len(props["u000"]["allOf"]) == 2
    assert len(props["a000"]["allOf"]) == 3
