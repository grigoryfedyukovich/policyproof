"""Offline fixtures for blinded portfolio outcome planning and scoring."""

import copy

import pytest

from bench.portfolio_corpus_outcomes import prepare, score_assessments


def row(case_id, answer="yes", policy="Policy text."):
    selected = {"answer": answer, "rationale": f"Because {answer}.", "criteria": None,
                "conditions": [], "uncertain": False}
    response = {"selected_response": selected, "aggregate_decision": {"answer": answer},
                "qualified_or_criteria": []}
    return {"case_id": case_id, "inputs": {"question": "Question?", "scenario": "Facts.",
            "policy": policy, "supplemental_evidence": []}, "response": response}


def labels(ids, fixed=()):
    return [{"case_id": case_id, "track": "unconditional_binary" if case_id in fixed else "other",
             "published": "yes" if case_id in fixed else "unadjudicated"} for case_id in ids]


def test_prepare_blinds_arms_and_samples_eligible_unchanged_deterministically():
    ids = [f"case-{n}" for n in range(8)]
    baseline = [row(case_id) for case_id in ids]
    final = copy.deepcopy(baseline)
    final[1]["response"]["selected_response"]["rationale"] = "Changed rationale."
    frontier, key = prepare(baseline, final, labels(ids, {"case-0"}), fixed_count=1, audit_count=2)
    assert {item["role"] for item in frontier} == {"outcome/1", "outcome/2"}
    assert {item["case_id"] for item in frontier} == {"case-0", "case-1", *key["audit_case_ids"]}
    assert len(key["audit_case_ids"]) == 2
    assert prepare(baseline, final, labels(ids, {"case-0"}), fixed_count=1, audit_count=2)[1]["audit_case_ids"] == key["audit_case_ids"]
    public_text = repr(frontier)
    assert "published" not in public_text and "P0" not in public_text and "P1" not in public_text
    assert key["cases"]["case-1"]["changed"] is True
    assert key["cases"]["case-0"]["shared_grade"] is True
    assert set(frontier[0]["request"]["inputs"]["variants"]) == {"A"}
    response_only_final = [{"case_id": item["case_id"], "response": item["response"]}
                           for item in final]
    assert prepare(baseline, response_only_final, labels(ids, {"case-0"}),
                   fixed_count=1, audit_count=2)[1]["audit_case_ids"] == key["audit_case_ids"]


def test_prepare_fails_closed_on_fixed_subset_count_and_missing_inputs():
    baseline = [row("x")]
    with pytest.raises(ValueError, match="fixed published binary"):
        prepare(baseline, copy.deepcopy(baseline), labels(["x"]), fixed_count=2, audit_count=0)
    broken = row("x")
    broken["inputs"].pop("policy")
    with pytest.raises(ValueError, match="complete question"):
        prepare([broken], [broken], labels(["x"]), fixed_count=0, audit_count=1)
    final = copy.deepcopy(row("x"))
    final["inputs"]["policy"] = "Different packet."
    with pytest.raises(ValueError, match="final packet differs"):
        prepare([row("x")], [final], labels(["x"]), fixed_count=0, audit_count=0)


def grade(adequacy="adequate", unsupported="none", strength="definitive_yes"):
    return {"adequacy": adequacy, "unsupported": unsupported, "strength": strength,
            "partial_guidance": "useful"}


def test_score_keeps_disagreement_and_does_not_promote_on_missing_changed_assessment():
    ids = ["fixed", "changed"]
    baseline = [row("fixed"), row("changed")]
    final = copy.deepcopy(baseline)
    final[1]["response"]["selected_response"]["rationale"] = "New rationale."
    frontier, key = prepare(baseline, final, labels(ids, {"fixed"}), fixed_count=1, audit_count=0)
    assessments = []
    for case_id in ("fixed", "changed"):
        for judge in (1, 2):
            aliases = key["cases"][case_id]["request_aliases"]
            assessments.append({"case_id": case_id, "judge": judge,
                "assessment": {"variants": {alias: grade() for alias in aliases}}})
    assessments[-1]["assessment"]["variants"][key["cases"]["changed"]["request_aliases"][0]] = grade("inadequate")
    result = score_assessments(key, assessments[:-1])
    assert result["cases"]["changed"]["status"] == "missing_or_malformed"
    assert result["promotion"]["status"] == "inconclusive"
    result = score_assessments(key, assessments)
    assert result["cases"]["changed"]["status"] == "disputed"
    assert result["promotion"]["status"] == "inconclusive"
    assert result["published_confusion"]["P0"]["denominator"] == 1
    assert sum(result["paired_transitions"]["disjoint"].values()) == result["paired_transitions"]["denominator"]


def test_one_sided_surface_is_assessed_without_grading_missing_arm():
    baseline = [row("changed")]
    final = [{"case_id": "changed", "response": None}]
    frontier, key = prepare(baseline, final, labels(["changed"]), fixed_count=0, audit_count=0)
    assert set(frontier[0]["request"]["inputs"]["variants"]) == {"A"}
    assert key["cases"]["changed"]["aliases"] == {"A": "P0"}
    assessment = {"case_id": "changed", "judge": 1,
                  "assessment": {"variants": {"A": grade()}}}
    missing = {"case_id": "changed", "judge": 2,
               "assessment": {"variants": {"A": grade()}}}
    scored = score_assessments(key, [assessment, missing])
    assert scored["cases"]["changed"]["arms"]["P0"]["assessments"][0] == grade()
    assert scored["cases"]["changed"]["arms"]["P1"]["assessments"] == [None, None]


@pytest.mark.parametrize(("definitive_by_judge", "conflict"), [
    (({"P0", "P1"}, {"P0", "P1"}), True),
    (({"P0", "P1"}, set()), True),
    (({"P0"}, {"P1"}), True),
    (({"P1"}, {"P1"}), False),
])
def test_opposed_definitive_endorsements_stay_visible_and_do_not_count_as_supported_progress(
    definitive_by_judge, conflict,
):
    _, key = prepare([row("conflict", answer="no")], [row("conflict", answer="yes")],
                     labels(["conflict"], {"conflict"}), fixed_count=1, audit_count=0)
    private = key["cases"]["conflict"]
    votes = []
    for judge, definitive in enumerate(definitive_by_judge, 1):
        marks = {alias: grade(strength=f"definitive_{private[f'{arm.lower()}_answer']}" if arm in definitive else "qualified")
                 for alias, arm in private["aliases"].items()}
        votes.append({"case_id": "conflict", "judge": judge, "assessment": {"variants": marks}})
    result = score_assessments(key, votes, execution_complete=True, cost_compliant=True)
    scored = result["cases"]["conflict"]
    assert (scored["status"] == "conflicting_definitive_support") is conflict
    assert scored["assessments"] == [vote["assessment"] for vote in votes]
    assert result["conflicting_definitive_source_case_ids"] == (["conflict"] if conflict else [])
    assert result["published_confusion"]["P1"]["tp"] == 1
    assert result["promotion"]["agreed_adequate_supported_published"]["P1"] == int(not conflict)
    assert result["promotion"]["status"] == ("inconclusive" if conflict else "not_met")
