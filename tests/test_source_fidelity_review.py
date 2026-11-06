import copy

import pytest
import test_commitment_repair as fixture
import test_commitment_repair_v33 as targets

from bench import source_fidelity_review as review


def prepared():
    source = review.source_request(fixture.PUBLIC, targets.sealed())
    inventory = dict(
        source_request_sha256=source["request_sha256"],
        clauses=[
            dict(
                clause_id="policy",
                interpretation="Review the policy condition in its stated direction.",
                evidence=[dict(source="policy_text", quote=fixture.PUBLIC["policy_text"])],
            )
        ],
    )
    return source, inventory


def bundle(source=None, inventory=None, **kwargs):
    s, i = prepared()
    return review.comparison_bundle(
        source or s,
        inventory or i,
        candidate=fixture.parent(),
        certificate_sha256="a" * 64,
        current_revocations=kwargs.get("revoked", []),
    )


def test_source_stage_has_no_candidate_or_certificate_and_does_not_mutate_inputs():
    public, target = copy.deepcopy(fixture.PUBLIC), targets.sealed()
    before = copy.deepcopy((public, target))
    s = review.source_request(public, target)
    assert (public, target) == before
    assert "historical_candidate" not in s and "historical_certificate_sha256" not in s


def test_current_revocation_state_is_honored_privately_and_does_not_leak_to_reviewer():
    live, revoked = bundle(), bundle(revoked=["a" * 64])
    assert live["request"] == revoked["request"]
    assert not live["operator_status"]["currently_revoked"]
    assert revoked["operator_status"]["currently_revoked"]
    assert revoked["operator_status"]["publication_authority"] == "none"
    assert revoked["operator_status"]["revocations_must_not_be_cleared"]


def test_foreign_inventory_and_changed_source_request_are_rejected():
    s, i = prepared()
    i["source_request_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="different source"):
        bundle(s, i)
    s["prompt"] += " changed"
    with pytest.raises(ValueError, match="binding"):
        bundle(s)


def test_invalid_quotes_and_duplicate_inventory_ids_fail():
    s, i = prepared()
    i["clauses"][0]["evidence"][0]["quote"] = "Absent source text"
    with pytest.raises(ValueError):
        bundle(s, i)
    s, i = prepared()
    i["clauses"] *= 2
    with pytest.raises(ValueError, match="duplicate"):
        bundle(s, i)


def test_operator_labels_in_candidate_cannot_enter_request():
    s, i = prepared()
    c = fixture.parent()
    c["source_fidelity"] = "defect"
    with pytest.raises(ValueError, match="operator"):
        review.comparison_bundle(
            s, i, candidate=c, certificate_sha256="a" * 64, current_revocations=[]
        )


def reply(request, *, suspend=True, target_only=False):
    finding = dict(
        clause_id="issue",
        interpretation="Review a possible scope distinction.",
        evidence=[dict(source="question", quote=fixture.PUBLIC["question"])],
    )
    return dict(
        comparison_request_sha256=request["request_sha256"],
        recommend_suspend=suspend,
        source_translation_findings=[] if target_only else [finding],
        target_interpretation_concerns=[finding] if target_only else [],
    )


def test_target_only_objection_is_separate_from_translation_detection():
    req = bundle()["request"]
    result = review.assess_recommendation(req, reply(req, target_only=True))
    assert result["finding_category"] == "target_interpretation_only"
    assert not result["semantic_truth_verified"]
    assert result["publication_authority"] == "none"


def test_foreign_candidate_reply_and_uncited_suspension_cannot_pass():
    req = bundle()["request"]
    raw = reply(req)
    raw["comparison_request_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="different candidate"):
        review.assess_recommendation(req, raw)
    raw = reply(req)
    raw["source_translation_findings"] = []
    with pytest.raises(ValueError, match="cited"):
        review.assess_recommendation(req, raw)


def test_retain_with_asserted_translation_defect_and_nonstrict_boolean_fail():
    req = bundle()["request"]
    with pytest.raises(ValueError, match="conflicts"):
        review.assess_recommendation(req, reply(req, suspend=False))
    raw = reply(req)
    raw["recommend_suspend"] = "true"
    with pytest.raises(ValueError):
        review.assess_recommendation(req, raw)
