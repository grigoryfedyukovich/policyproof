"""An honest named gap is accounted coverage; its semantics still block proofs."""

import pytest
from app.translation import construct_review as review
from app.translation import construct_service as service
from app.translation.decision import fingerprint

from bench.construct_controls import fixture
from bench.construct_review_controls import approved_review, envelope, seeds

OBSERVED = {"registered": True, "age": 20, "local": True, "active": True, "suspended": False}


def gap_fixture(observed=None, *, scoped=False):
    public, goal, base, scenario = fixture(OBSERVED if observed is None else observed)
    line = "Suspended participation has an unresolved source qualification."
    start = len(public.policy_text) + 1
    public = public.model_copy(update={"policy_text": public.policy_text + "\n" + line})
    citation = {"start": start, "end": start + len(line), "quote": line}
    raw = base.model_dump(mode="json")
    gap = {
        "gap_id": "qualification",
        "evidence": citation,
        "reason": "The qualification cannot be represented by the supplied executable rules.",
        "affects_query": True,
    }
    if scoped:
        gap.update(applies_when={"op": "ref", "symbol_id": "suspended"}, scope_evidence=[citation])
    raw["gaps"] = [gap]
    raw["units"].append(
        {
            "unit_ids": ["u0006"],
            "disposition": "unsupported",
            "bindings": [{"kind": "gap", "owner_id": "gap:qualification"}],
            "reason": "Explicitly preserved unsupported source qualification.",
        }
    )
    policy = service.validate_response("policy", public, raw, goal)
    assessed = approved_review(base).model_dump(mode="json")
    assessed["candidate_sha256"] = fingerprint(policy)
    assessed["assessments"].append(
        {
            "unit_ids": ["u0006"],
            "target_ids": ["allowed"],
            "relevance": "unresolved",
            "roles": ["unsupported"],
            "owner_ids": ["gap:qualification"],
            "exclusion_basis": None,
            "source_description": line,
            "target_description": "The participant's requested permission",
            "rationale": "This qualification is explicitly represented as a query-relevant gap; it is not asserted away or treated as a grant.",
        }
    )
    return public, goal, policy, scenario, assessed


@pytest.mark.parametrize("observed", [OBSERVED, {}, {**OBSERVED, "active": False}])
def test_unconditional_gap_stops_before_any_scenario_request(observed):
    public, goal, policy, scenario, assessed = gap_fixture(observed)
    assert service.decide_routes(public, goal, policy, scenario)["answer"] == "abstain"
    calls = []

    def take(name, request):
        calls.append(name)
        return envelope(request, assessed)

    result = review.run_reviewed(public, take, seeds=seeds(public, goal, policy, scenario))
    assert result["status"] == "completed" and result["answer"] == "abstain"
    assert result["stop_code"] == "unconditional_source_gap" and calls == ["policy_review"]
    assert result["source_gaps"][0]["gap_id"] == "qualification"
    assert result["repair_plan"]["owner"] == "policy"
    assert not any(e["phase"] == "scenario" for e in result["refinement"]["events"])


@pytest.mark.parametrize(
    "suspended,expected", [(False, "yes"), (True, "abstain"), (None, "abstain")]
)
def test_scoped_gap_reaches_the_existing_observation_only_scope_check(suspended, expected):
    observed = {k: v for k, v in OBSERVED.items() if k != "suspended"}
    if suspended is not None:
        observed["suspended"] = suspended
    public, goal, policy, scenario, assessed = gap_fixture(observed, scoped=True)
    result = review.run_reviewed(
        public,
        lambda name, request: envelope(request, assessed),
        seeds=seeds(public, goal, policy, scenario),
    )
    assert result["answer"] == expected
    assert result["gap_dispositions"][0]["blocking"] is (suspended is not False)
    assert any(e["phase"] == "scenario" for e in result["refinement"]["events"])


@pytest.mark.parametrize("defect", ["missing_owner", "wrong_owner", "exclusion", "missing_role"])
def test_unowned_or_evaded_unknowns_still_cannot_approve_a_policy(defect):
    public, goal, policy, _, assessed = gap_fixture()
    last = assessed["assessments"][-1]
    if defect == "missing_owner":
        last["owner_ids"] = []
    elif defect == "wrong_owner":
        last["owner_ids"] = ["gap:invented"]
    elif defect == "exclusion":
        last["exclusion_basis"] = "scope"
    else:
        last["roles"] = ["context"]
    with pytest.raises(ValueError, match="unresolved source units"):
        review.validate_review(public, goal, policy, assessed)


def test_explicit_gap_does_not_resolve_an_unresolved_review_finding():
    public, goal, policy, _, assessed = gap_fixture()
    assessed["findings"] = [
        {
            "kind": "omitted_scope",
            "unit_ids": ["u0006"],
            "reason": "The review finding itself has not been resolved by a faithful representation.",
            "resolved": False,
        }
    ]
    with pytest.raises(ValueError, match="unresolved findings"):
        review.validate_review(public, goal, policy, assessed)
