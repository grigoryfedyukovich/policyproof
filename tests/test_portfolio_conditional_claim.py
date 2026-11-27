from dataclasses import replace

import pytest

from bench.portfolio_conditional_claim import ClaimCertificate, ClaimContract, check_claim

ELIGIBILITY = "eligibility_given"
OUTSIDE_NI = "outside_ni"
OUTSIDE_SCOTLAND = "outside_scotland"
GUARD = frozenset({OUTSIDE_NI, OUTSIDE_SCOTLAND})
TARGET = ClaimContract(
    "contact",
    "ordinary_phone_route",
    True,
    GUARD | {ELIGIBILITY},
    {
        "England or Wales": GUARD | {ELIGIBILITY},
        "Northern Ireland": frozenset({OUTSIDE_SCOTLAND, ELIGIBILITY}),
        "Scotland": frozenset({OUTSIDE_NI, ELIGIBILITY}),
    },
)


def certificate(*conditions, target="contact"):
    return ClaimCertificate(target, "ordinary_phone_route", frozenset(conditions))


def test_qualified_route_preserved_without_reopening_given_eligibility():
    result = check_claim(TARGET, certificate(*GUARD))
    assert result.disposition == "qualified_yes"
    assert set(result.supporting_guard) == GUARD
    assert result.discharged_omissions == (ELIGIBILITY,)


def test_same_qualified_rule_does_not_settle_personal_submission():
    personal = replace(TARGET, target="submit", accepts_qualified=False)
    held = check_claim(personal, certificate(*GUARD, target="submit"))
    assert held.disposition == "hold" and set(held.supporting_guard) == GUARD
    assert check_claim(personal, certificate(target="submit")).reason == "unsupported_promotion"
    assert check_claim(personal, certificate(*GUARD)).reason == "claim_substitution"


def test_scotland_omission_only_matters_when_it_broadens_the_claim():
    omission = certificate(OUTSIDE_NI)
    rejected = check_claim(TARGET, omission)
    assert rejected.disposition == "reject" and rejected.counterexample == "Scotland"
    england_wales = replace(
        TARGET, alternatives={"England or Wales": TARGET.alternatives["England or Wales"]}
    )
    justified = check_claim(england_wales, omission)
    assert justified.disposition == "yes"
    assert OUTSIDE_SCOTLAND in justified.discharged_omissions


def test_unrelated_approval_and_deadline_variants_do_not_block_contact():
    worlds = {
        f"{region}/{index}": facts | extra
        for region, facts in TARGET.alternatives.items()
        for index, extra in enumerate((set(), {"approved"}, {"timely"}, {"approved", "timely"}))
    }
    varied = replace(TARGET, alternatives=worlds)
    assert check_claim(varied, certificate(*GUARD)) == check_claim(TARGET, certificate(*GUARD))
    assert (
        check_claim(varied, certificate(*GUARD, "approved")).reason == "extra_unreviewed_condition"
    )


def test_no_applicable_ordinary_route_does_not_disprove_a_helpline():
    scotland = replace(TARGET, alternatives={"Scotland": TARGET.alternatives["Scotland"]})
    result = check_claim(scotland, certificate(*GUARD))
    assert result.disposition == "hold"
    assert result.supporting_guard == ()
    with pytest.raises(ValueError, match="admissible"):
        check_claim(replace(TARGET, alternatives={}), certificate(*GUARD))
