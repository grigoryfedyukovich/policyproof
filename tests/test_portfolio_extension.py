import pytest

from bench.portfolio_extension import ExtensionPacket, collect, generation_request, p0_first, run, verify_evidence
from bench.portfolio_extension_evaluation import REVIEW_ENUMS, evidence_outcomes, review_request, validate_review
from bench.roadmap_full_inputs import canonical, digest


SUPPLEMENT = "When staff have qualifying support, the employer must negotiate."


def packet(question):
    return ExtensionPacket.model_validate({
        "question": question,
        "scenario": "The employer has qualifying support and there is a verbal agreement.",
        "policy": "A verbal agreement can give employment rights. The processes differ by city.",
        "supplemental_evidence": [{"candidate_id": "supplement", "text": SUPPLEMENT,
                                   "source_sha256": digest(SUPPLEMENT.encode()), "source_url": "publisher"}],
    })


def reply(case, **overrides):
    return {"question": case.question, "relation": "contradicts", "scope": "whole",
            "rationale": "Explain the finding about the question.", "citations": [
                {"source": case.evidence()["primary_source_id"],
                 "quote": "A verbal agreement can give employment rights."}],
            "missing_facts": [], "conditions": []} | overrides


@pytest.mark.parametrize("question,source,quote", [
    ("Do I have no rights because the agreement was verbal?", "primary",
     "A verbal agreement can give employment rights."),
    ("Are the processes in both cities the same?", "primary", "The processes differ by city."),
    ("Can the employer choose not to negotiate?", "supplement", SUPPLEMENT),
])
def test_a_single_contradiction_derives_no_for_the_original_proposition(question, source, quote):
    case = packet(question)
    source = case.evidence()["primary_source_id"] if source == "primary" else source
    wire = canonical(generation_request(case))
    finding = reply(case, citations=[{"source": source, "quote": quote}])
    assert collect(case, wire, canonical(finding))["surface"]["answer"] == "no"
    assert collect(case, wire, canonical(finding | {"answer": "yes"}))["status"] == "malformed"
    assert collect(case, wire, canonical(finding | {"question": "Do rights apply?"}))["status"] == "question_mismatch"


def test_source_snapshot_is_used_for_generation_binding_and_assessment():
    case = packet("Can the employer decline to negotiate?")
    req = generation_request(case)
    prior = {"answer": "abstain", "qualified_or_criteria": [{"conditions": ["qualifying support"]}]}
    fresh = {"answer": "no"}
    review, aliases = review_request(case, "x", prior, fresh)
    assert req["inputs"] == review["inputs"] == case.evidence()
    assert review["variants"][next(k for k in aliases if aliases[k] == "baseline")] == prior
    altered = req["inputs"] | {"supplemental_evidence": []}
    with pytest.raises(ValueError, match="differs"):
        verify_evidence(case, altered)
    quoted = reply(case, citations=[{"source": "supplement", "quote": SUPPLEMENT}])
    assert collect(case, canonical(req | {"inputs": altered}), canonical(quoted))["status"] == "request_mismatch"
    assert collect(case, canonical(req), canonical(quoted))["status"] == "bound"
    fabricated = quoted | {"citations": [{"source": "another", "quote": SUPPLEMENT}]}
    assert collect(case, canonical(req), canonical(fabricated))["status"] == "citation_mismatch"


def test_blocked_local_route_and_unknown_material_fact_keep_conditional_guidance():
    case = packet("Am I eligible for any route?")
    prior = {"answer": "abstain", "qualified_or_criteria": [{"conditions": ["permit"]}]}
    assertions = [
        ("narrower", False, "narrower"),
        ("whole", True, "material_fact_unresolved"),
    ]
    for scope, material, status in assertions:
        finding = reply(case, scope=scope, conditions=["Permit applications are available."],
                        missing_facts=[{"description": "permit expired", "material": material}])
        result = run(case, lambda _: prior, lambda _: canonical(finding))
        assert result["selected"] == prior
        assert result["extension"]["status"] == status
        assert result["extension"]["surface"]["conditions"] == finding["conditions"]


def test_missing_fact_irrelevant_to_a_route_question_does_not_block():
    case = packet("Does the source offer any route to negotiate?")
    finding = reply(case, relation="supports", citations=[{"source": "supplement", "quote": SUPPLEMENT}],
                    missing_facts=[{"description": "employer location", "material": False}])
    execution = run(case, lambda _: {"answer": "abstain"}, lambda _: canonical(finding))
    assert execution["selected"]["answer"] == "yes"


def test_p0_first_retains_a_committed_answer_and_its_full_response():
    case = packet("Can the employer decline?")
    baseline = {"answer": "no", "qualified_or_criteria": [{"conditions": ["qualifying support"]}]}

    def unexpected(_):
        pytest.fail("committed baseline reached extension")

    assert run(case, lambda _: baseline, unexpected)["selected"] is baseline
    assert p0_first(baseline, {"answer": "yes"})["selected"] is baseline
    assert p0_first({"answer": "abstain"}, {"answer": "no"})["selected"]["answer"] == "no"


def test_missing_and_disagreeing_reviews_stay_visible():
    supported = {"adequacy": "adequate", "unsupported": "none", "strength": "qualified",
                 "partial_guidance": "useful", "unsupported_commitment": "absent", "additional_guidance": "absent"}
    unsupported = supported | {"unsupported_commitment": "present"}
    assert set(supported) == REVIEW_ENUMS.keys()
    assert validate_review({"variants": {"A": supported, "B": unsupported}})
    assert validate_review({"variants": {"A": {}, "B": unsupported}}) is None
    valid = {"baseline": supported, "extension": unsupported}
    row = {"votes": [valid, valid | {"extension": supported}],
           "outputs": {"baseline": {"answer": "abstain"}, "extension": {"answer": "yes"}}}
    score = evidence_outcomes([row, row | {"votes": [valid, None]}])
    assert score["pairs"]["enrolled"] == 2
    assert score["pairs"]["missing_pairs"] == 1
    assert score["pairs"]["new_unsupported_commitments"] == 1
    assert score["field_disagreements"]["extension"]["unsupported_commitment"] == 1
