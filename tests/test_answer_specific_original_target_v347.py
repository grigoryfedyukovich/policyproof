"""V3.4.7 typed compound uncertainty correspondence controls."""

import copy

from test_answer_specific_original_target_v343 import raw
from test_answer_specific_original_target_v346 import prepare, review_reply

from bench import answer_specific_original_target_v347 as P


def _mapped(
    *,
    uncertainty="Whether the worker is in the formal programme and these are formal training hours.",
):
    bundle, _, proposal, _ = prepare(uncertainty=uncertainty)
    request = P.prepare_review_request(bundle, proposal)
    reply = review_reply(request)
    # New version owns correspondence in the mapping table, never fact rows.
    reply["fact_assessments"]["u000"].update(source_fact_id=None, correspondence=None)
    return bundle, proposal, request, reply


def _mapping(
    *,
    ids=("a000", "a001"),
    operator="all_of",
    status="supported_complete",
    exception_id="e000",
    residual=None,
):
    return {
        "mapping_kind": "compound" if len(ids) > 1 else "atomic",
        "source_fact_ids": list(ids),
        "operator": operator if len(ids) > 1 else "single",
        "exception_id": exception_id,
        "status": status,
        "residual_uncertainty": residual,
        "reason": "The candidate uncertainty exactly tracks the cited source activation expression.",
        "evidence_ids": [],
    }


def _evidence(request):
    return [
        x["citation_id"]
        for x in request["citation_catalog"]
        if x["source"] in {"policy_text", "scenario"}
    ]


def test_complete_compound_mapping_delegates_unreported_exception_materiality():
    bundle, proposal, request, reply = _mapped()
    m = _mapping()
    m["evidence_ids"] = _evidence(request)
    reply["candidate_uncertainty_mappings"] = {"u000": m}
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result
    assert result["review_disposition"] == "retain"
    resolved = P.resolve_lanes(bundle, {"original": proposal}, {"original": (request, result)})
    assert resolved["original_target_primary"]["answer"] == "yes"


def test_partial_mapping_remains_blocking():
    bundle, _, request, reply = _mapped()
    m = _mapping(
        ids=("a000",), status="partial", residual="Training-hours predicate remains unmapped."
    )
    m["evidence_ids"] = _evidence(request)
    reply["candidate_uncertainty_mappings"] = {"u000": m}
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "retain conflicts" in result["error"]


def test_supported_complete_rejects_omitted_conjunct():
    bundle, _, request, reply = _mapped()
    m = _mapping(ids=("a000",), status="supported_complete")
    m["evidence_ids"] = _evidence(request)
    reply["candidate_uncertainty_mappings"] = {"u000": m}
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "omits or adds" in result["error"]


def test_supported_complete_rejects_and_or_substitution():
    bundle, _, request, reply = _mapped()
    m = _mapping(operator="any_of")
    m["evidence_ids"] = _evidence(request)
    reply["candidate_uncertainty_mappings"] = {"u000": m}
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "AND/OR" in result["error"]


def test_supported_complete_rejects_override_substitution():
    bundle, _, request, reply = _mapped()
    m = _mapping(ids=("a000", "a002"))
    m["evidence_ids"] = _evidence(request)
    reply["candidate_uncertainty_mappings"] = {"u000": m}
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "ordinary/override" in result["error"] or "omits or adds" in result["error"]


def test_compound_mapping_preserves_candidate_text_and_provenance():
    bundle, _, request, reply = _mapped()
    original = copy.deepcopy(next(x for x in request["fact_catalog"] if x["fact_id"] == "u000"))
    m = _mapping()
    m["evidence_ids"] = _evidence(request)
    reply["candidate_uncertainty_mappings"] = {"u000": m}
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid"
    assert next(x for x in request["fact_catalog"] if x["fact_id"] == "u000") == original


def test_unmapped_compound_candidate_remains_blocking():
    bundle, _, request, reply = _mapped()
    reply["candidate_uncertainty_mappings"] = {
        "u000": {
            "mapping_kind": "unmapped",
            "source_fact_ids": [],
            "operator": "none",
            "exception_id": None,
            "status": "unsupported",
            "residual_uncertainty": "The compound expression is not source-matched.",
            "reason": "No complete source expression correspondence is established.",
            "evidence_ids": _evidence(request),
        }
    }
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "retain conflicts" in result["error"]


def test_no_candidate_uncertainty_requires_empty_mapping_table():
    bundle, _, proposal, _ = prepare()
    request = P.prepare_review_request(bundle, proposal)
    reply = review_reply(request)
    reply["candidate_uncertainty_mappings"] = {}
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "valid", result


def test_unmapped_uncertainty_cannot_hide_unknown_citation_ids():
    bundle, _, request, reply = _mapped()
    reply["decision"] = "reject"
    reply["candidate_uncertainty_mappings"] = {
        "u000": {
            "mapping_kind": "unmapped",
            "status": "unsupported",
            "reason": "No complete correspondence.",
            "evidence_ids": ["c999"],
        }
    }
    result = P.validate_review(bundle, request, raw(reply))
    assert result["status"] == "invalid"
    assert "unknown or foreign citation identity" in result["error"]


def test_v3461_protocol_remains_distinct():
    from bench import answer_specific_original_target_v3461 as old

    assert P.REVIEW_PROTOCOL != old.REVIEW_PROTOCOL
