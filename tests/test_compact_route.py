"""Exercise the optional compact route citation through prompt, collection, and rendering."""

from hashlib import sha256

import pytest

from bench.portfolio_conditional_claim import (
    ClaimCertificate,
    ClaimContract,
    ReviewedAnswer,
    ReviewedClaim,
    render_source_bound_claim,
)
from bench.roadmap_full_inputs import DIRECT_ROUTE_MODE, batches, policy_id, validate

ROUTE = "The registry accepts applications by phone."
CONDITION = "The phone procedure is available to county residents."
POLICY = f"{ROUTE}\n{CONDITION}"
SOURCE = policy_id(POLICY)
URL = "https://example.org/archive"
PACKET = {
    "url": URL,
    "question": "Is there a number she can call to apply?",
    "scenario": "She wants to apply.",
}
ABSTENTION = {
    "answer": "abstain",
    "gap": "The applicant's county of residence is unresolved.",
    "evidence": {"source": SOURCE, "quote": CONDITION},
    "rationale": "The phone procedure has a residence condition.",
}
ROUTE_CITATION = {"source": SOURCE, "quote": ROUTE}


def test_route_arm_uses_identical_case_bytes_and_requests_separate_evidence():
    kwargs = {"rows": {"q": PACKET}, "sources": {URL: POLICY}, "groups": [("q",)]}
    base_jobs, _ = batches("baseline", "direct", **kwargs)
    route_jobs, _ = batches("treatment", DIRECT_ROUTE_MODE, **kwargs)
    (base,) = base_jobs.values()
    (route,) = route_jobs.values()
    old_instruction, old_input = base.split(b"\n\nINPUT:\n", 1)
    new_instruction, new_input = route.split(b"\n\nINPUT:\n", 1)
    assert old_input == new_input
    assert b"route_evidence" not in old_instruction
    assert b"When abstaining, use route_evidence" in new_instruction


@pytest.mark.parametrize(
    "extra, expected_status",
    [
        ({}, "omitted"),
        ({"route_evidence": None}, "empty"),
        ({"route_evidence": ROUTE_CITATION}, "valid"),
        ({"route_evidence": {"source": SOURCE, "quote": ROUTE + " fabricated"}}, "invalid"),
        ({"route_evidence": {"source": "S", "quote": PACKET["scenario"]}}, "invalid"),
        ({"route_evidence": {"source": "supplement", "quote": ROUTE}}, "invalid"),
        ({"route_evidence": {"source": SOURCE, "quote": ROUTE, "rank": 1}}, "invalid"),
    ],
)
def test_optional_route_does_not_change_the_validated_primary_reply(extra, expected_status):
    supplemental = [{"candidate_id": "supplement", "text": ROUTE}]
    reviewed = validate(
        DIRECT_ROUTE_MODE, {**PACKET, "evidence": supplemental}, {**ABSTENTION, **extra}, POLICY
    )
    assert reviewed is not None
    assert reviewed["route_evidence_status"] == expected_status
    assert reviewed.pop("route_evidence") == (
        ROUTE_CITATION if expected_status == "valid" else None
    )
    reviewed.pop("route_evidence_status")
    assert reviewed == ABSTENTION


def test_route_does_not_override_a_binary_answer_or_supply_its_primary_citation():
    reply = {**ABSTENTION, "answer": "no", "gap": None, "route_evidence": ROUTE_CITATION}
    assert validate("direct", PACKET, reply, POLICY) is None
    result = validate(DIRECT_ROUTE_MODE, PACKET, reply, POLICY)
    assert result is not None and result["answer"] == "no" and result["grounded"]
    assert result["route_evidence"] is None and result["route_evidence_status"] == "invalid"
    assert validate(DIRECT_ROUTE_MODE, PACKET, {**reply, "evidence": None}, POLICY) is None


def test_separate_route_citation_can_recover_qualified_way_to_apply():
    residence = frozenset({"county_residence"})
    contract = ClaimContract(
        "contact_route",
        "phone_application",
        True,
        residence,
        {"resident": residence, "other": frozenset()},
    )
    reviewed = ReviewedClaim(
        contract,
        PACKET["question"],
        PACKET["scenario"],
        SOURCE,
        sha256(POLICY.encode()).hexdigest(),
        (0, len(ROUTE)),
        {"county_residence": (len(ROUTE) + 1, len(POLICY))},
    )
    answer = ReviewedAnswer(
        reviewed, "she can apply by phone", {"county_residence": "she lives in the county"}
    )
    certificate = ClaimCertificate(contract.target, contract.supporting_claim, residence)
    for route in (None, ROUTE_CITATION):
        collected = validate(
            DIRECT_ROUTE_MODE, PACKET, {**ABSTENTION, "route_evidence": route}, POLICY
        )
        assert collected is not None and collected["answer"] == "abstain"
        rendered = render_source_bound_claim(
            answer, certificate, packet=PACKET, policy=POLICY, collected=collected
        )
        assert rendered.check.disposition == ("hold" if route is None else "qualified_yes")
        if route:
            assert rendered.answer_text == "If she lives in the county, she can apply by phone."
