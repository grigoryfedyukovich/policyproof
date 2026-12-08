"""Distinguish an available exemption from an underlying rule being excluded."""

import pytest

from bench.portfolio_corpus_checks import Capture
from bench.portfolio_direct_contract import prepare, request
from bench.portfolio_fresh_selection import collect_batch
from bench.portfolio_route_admission import admit_route_finding, review_request
from bench.roadmap_full_inputs import canonical, digest

POLICY = "The visitor charge does not apply to attendees at orientation."
SCENARIO = "I am attending orientation."
CASE = {"question": "Do I have to pay the visitor charge?", "scenario": SCENARIO, "url": "policy"}
INPUTS = request(CASE, POLICY)["inputs"]
PRIMARY = {"answer": "no", "rationale": POLICY, "evidence": {"source": INPUTS["policy_id"], "quote": POLICY},
           "gap": None}
EXCLUSION = {
    "route": "Visitor charge", "subject": "rule", "status": "excluded", "condition": "Attending orientation.",
    "scenario_quote": SCENARIO, "policy_evidence": PRIMARY["evidence"],
}
REVIEW = {
    "coherence": "coherent", "scope": "applicable", "coverage": "complete",
    "governing_rule": {"first": "p0001"},
    "prerequisites": [{"condition": "Attending orientation", "policy_evidence": {"first": "p0001"},
                       "state": "established", "scenario_quote": {"first": "s0001"}}],
    "reason": "The exclusion applies when attending orientation.",
}


def collect(finding, *, typed=True):
    batch, = prepare({"c": CASE}, {"policy": POLICY}, with_route_status=True,
                     with_rule_applicability=typed)["batches"]
    identity, = batch["members"]
    reply = f"CASE {identity} ".encode() + canonical(PRIMARY | {"route_finding": finding})
    return collect_batch("direct", batch["members"], batch["wire"].encode(), reply)["cases"]["c"]


def review(finding, votes, *, use_signed_prerequisites=False, use_passage_ids=True):
    primary = {"status": "valid", "surface": PRIMARY}
    route = collect(finding)
    options = {"use_passage_ids": use_passage_ids, "use_signed_prerequisites": use_signed_prerequisites}
    offered = review_request(INPUTS, primary, INPUTS, route, **options)
    pin = digest(canonical(offered))
    captures = [Capture(f"reader-{i}", pin, canonical(raw), "gpt-6-luna") for i, raw in enumerate(votes)]
    return admit_route_finding(INPUTS, primary, INPUTS, route, captures, **options)


def test_explicit_subject_has_its_own_status_domain():
    schema = request(CASE, POLICY, with_rule_applicability=True)["schema"]
    procedure, rule, null = schema["properties"]["route_finding"]["anyOf"]
    assert procedure["properties"]["subject"]["const"] == "route"
    assert rule["properties"]["status"]["enum"] == ["applies", "excluded", "conditional"]
    assert null == {"type": "null"}
    assert collect(EXCLUSION)["surface"] == PRIMARY | {"route_finding": EXCLUSION}
    assert collect(EXCLUSION, typed=False)["route_finding_status"] == "invalid"


@pytest.mark.parametrize("edits", [
    {"subject": "rule", "status": "available"},
    {"subject": "route", "status": "excluded"},
    {"subject": "unknown"},
    {"scenario_quote": None},
])
def test_invalid_subject_status_or_fact_remain_visible_without_overwriting_primary(edits):
    result = collect(EXCLUSION | edits)
    assert result["route_finding_status"] == "invalid"
    assert result["surface"] == PRIMARY | {"route_finding": None}


def test_same_established_fact_supports_excluded_rule_and_available_exemption_route():
    one = REVIEW | {"rule_effect": "excluded"}
    selected = review(EXCLUSION, [one, one])
    assert selected["route_admission"]["status"] == "admitted"
    assert selected["surface"]["route_finding"]["status"] == "excluded"
    exemption = EXCLUSION | {"subject": "route", "route": "Orientation exemption", "status": "available"}
    selected = review(exemption, [REVIEW, REVIEW])
    assert selected["route_admission"]["status"] == "admitted"
    assert selected["surface"] == PRIMARY | {"route_finding": exemption}


def test_failed_exclusion_does_not_by_itself_prove_applicability():
    fact = REVIEW["prerequisites"][0] | {"state": "contradicted"}
    against = REVIEW | {"rule_effect": "excluded", "prerequisites": [fact]}
    attempted = EXCLUSION | {"status": "applies"}
    result = review(attempted, [against, against])
    assert result["surface"] == PRIMARY
    assert result["route_admission"]["reviews"][0]["blockers"] == ["rule_effect_unproven"]

    supported_exclusion = REVIEW | {"rule_effect": "excluded"}
    result = review(attempted, [supported_exclusion, REVIEW])
    assert result["route_admission"]["status"] == "withheld"
    assert [vote["blockers"] for vote in result["route_admission"]["reviews"]] == [
        ["rule_applicability_unsupported"], ["missing_or_invalid_rule_effect"],
    ]


def test_unreported_fact_cannot_prove_a_definite_rule_effect():
    unknown = REVIEW["prerequisites"][0] | {"state": "unreported", "scenario_quote": None}
    vote = REVIEW | {"rule_effect": "excluded", "prerequisites": [unknown]}
    assert review(EXCLUSION, [vote, vote])["route_admission"]["status"] == "withheld"
    pending = EXCLUSION | {"status": "conditional", "scenario_quote": None}
    assert review(pending, [vote, vote])["route_admission"]["status"] == "admitted"


@pytest.mark.parametrize("indexed", [False, True])
@pytest.mark.parametrize("mode", [True, "effect_aligned"])
def test_signed_prerequisites_admit_equivalent_formulations_of_a_reported_fact(indexed, mode):
    fact = REVIEW["prerequisites"][0]
    base = REVIEW
    if not indexed:
        fact = fact | {"policy_evidence": PRIMARY["evidence"], "scenario_quote": SCENARIO}
        base = base | {"governing_rule": PRIMARY["evidence"]}
    affirmative = fact | {"required_truth": True}
    negative = fact | {"condition": "Missing orientation", "state": "contradicted", "required_truth": False}
    votes = [base | {"rule_effect": "excluded", "prerequisites": [item]} for item in (affirmative, negative)]
    result = review(EXCLUSION, votes, use_signed_prerequisites=mode, use_passage_ids=indexed)
    assert result["surface"] == PRIMARY | {"route_finding": EXCLUSION}
    assert result["route_admission"]["status"] == "admitted"
    assert [
        vote["assessment"]["prerequisites"][0]["required_truth"] for vote in result["route_admission"]["reviews"]
    ] == [True, False]


@pytest.mark.parametrize("effect", [None, "excluded"])
def test_signed_route_and_rule_share_the_review_schema(effect):
    exemption = EXCLUSION | {"subject": "route", "status": "available"}
    primary = {"status": "valid", "surface": PRIMARY}
    schemas = [review_request(INPUTS, primary, INPUTS, collect(finding), use_passage_ids=True,
                              use_signed_prerequisites=True)["schema"] for finding in (EXCLUSION, exemption)]
    assert schemas[0] == schemas[1]
    assert "rule_effect" in schemas[0]["required"]
    prerequisite = schemas[0]["$defs"]["ReferencedPrerequisite"]
    assert "required_truth" in prerequisite["required"]
    assert prerequisite["properties"]["required_truth"] == {"type": "boolean"}
    vote = REVIEW | {"rule_effect": effect, "prerequisites": [REVIEW["prerequisites"][0] | {"required_truth": True}]}
    result = review(exemption, [vote, vote], use_signed_prerequisites=True)
    assert result["surface"] == PRIMARY | {"route_finding": exemption}
    assert result["route_admission"]["reviews"][0]["rule_effect"] == effect


@pytest.mark.parametrize(("state", "scenario_quote", "blocker"), [
    ("established", {"first": "s0001"}, "rule_effect_unproven"),
    ("unreported", None, "rule_applicability_unsupported"),
])
@pytest.mark.parametrize("mode", [True, "effect_aligned"])
def test_required_false_still_needs_reported_evidence_of_absence(state, scenario_quote, blocker, mode):
    fact = REVIEW["prerequisites"][0] | {
        "state": state, "scenario_quote": scenario_quote, "required_truth": False,
    }
    vote = REVIEW | {"rule_effect": "excluded", "prerequisites": [fact]}
    result = review(EXCLUSION, [vote, vote], use_signed_prerequisites=mode)
    assert result["surface"] == PRIMARY
    assert result["route_admission"]["status"] == "withheld"
    assert result["route_admission"]["reviews"][0]["blockers"] == [blocker]


@pytest.mark.parametrize("sign", [{}, {"required_truth": 0}, {"required_truth": "false"}])
def test_signed_contract_rejects_missing_or_coerced_truth_values(sign):
    vote = REVIEW | {"rule_effect": "excluded", "prerequisites": [REVIEW["prerequisites"][0] | sign]}
    result = review(EXCLUSION, [vote, vote], use_signed_prerequisites=True)
    assert result["surface"] == PRIMARY
    assert result["route_admission"]["reviews"][0]["blockers"] == ["missing_or_invalid_required_truth"]


def test_signed_contract_requires_rule_effect_even_when_it_is_contextual():
    exemption = EXCLUSION | {"subject": "route", "status": "available"}
    vote = REVIEW | {"prerequisites": [REVIEW["prerequisites"][0] | {"required_truth": True}]}
    result = review(exemption, [vote, vote], use_signed_prerequisites=True)
    assert result["surface"] == PRIMARY
    assert result["route_admission"]["reviews"][0]["blockers"] == ["missing_or_invalid_rule_effect"]
