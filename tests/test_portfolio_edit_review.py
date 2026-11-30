import pytest

from bench import portfolio_edit_review as review
from bench.portfolio_compact import CandidateReply
from bench.portfolio_edits import AnswerEdit
from bench.portfolio_runtime import Packet
from bench.portfolio_selection import select_guarded
from bench.roadmap_full_inputs import canonical

Q = "Do I qualify?"
P = "The standard allowance is £12,570 for 2021–22.\nThe standard allowance is £12,570 for 2023–24 through 2026–27."
PACKET = Packet(question=Q, scenario="I earn £10,000 in this job.", policy=P)


def selected(packet=PACKET, rationale="The applicable year and total income are unknown."):
    return select_guarded(packet, {"initial": CandidateReply(answer="abstain", rationale=rationale)})


def proposal(packet=PACKET, **changes):
    return AnswerEdit.model_validate({
        "target": packet.question, "field": "conditions", "original": None,
        "proposed": "The standard allowance was £12,570 for 2021–22 and 2023–24 through 2026–27.",
        "reason": "Provide the dated allowances.",
        "evidence": [{"reference": f"P{i}", "quote": line} for i, line in enumerate(packet.policy.splitlines(), 1)],
    } | changes)


@pytest.mark.parametrize(("new_text", "missing"), [
    ("The standard allowance was £12,570 for 2021–22 through 2026–27.", [2022]),
    ("The standard allowance was £12,560 in 2021/2022.", [2021]),
    ("The allowance was £12,500 in 2020–21 and £12,570 in 2021–22.", [2020]),
])
def test_blocks_unsupported_dates_and_amounts(new_text, missing):
    original = selected()
    result = review.run(PACKET, original, proposal(proposed=new_text), lambda _: pytest.fail("transport called"))
    assert result["selected"] == original
    assert result["binding"]["status"] == "uncovered_tax_year"
    assert result["binding"]["uncovered"][0]["tax_year_starts"] == missing


def test_cannot_use_uncited_scope_or_scenario_as_rule():
    original = selected()
    edit = proposal(evidence=[{"reference": "P2", "quote": P.splitlines()[1]}])
    result = review.preflight(PACKET, original, edit)
    assert result["uncovered"][0]["tax_year_starts"] == [2021]


def test_withholds_a_replacement_that_removes_explicit_uncertainty():
    original = selected(rationale="The rule does not indicate whether you must tell your employer.")
    edit = proposal(field="rationale", original=original["rationale"], proposed="Check the rules for leaving your job.")
    assert review.preflight(PACKET, original, edit)["status"] == "removed_explicit_uncertainty"
    append = edit.model_copy(update={"proposed": original["rationale"] + " Check the rules for leaving your job."})
    assert review.preflight(PACKET, original, append)["status"] == "bound"


def reply(edit, **changes):
    return canonical({
        "target": Q, "verdict": "approve", "reason": "Each listed year is covered.",
        "claims": [{"claim": edit.proposed, "evidence": [entry.model_dump() for entry in edit.evidence]}],
    } | changes)


def test_approved_edit_applies_via_transport_and_preserves_original():
    original, edit = selected(), proposal()
    wire = review.request(PACKET, original, edit)
    result = review.run(PACKET, original, edit,
                        lambda sent: reply(edit) if sent == wire else pytest.fail("wrong request"))
    assert result["receipt"]["status"] == "approved"
    assert result["original"] == original
    assert result["selected"]["answer"] == "abstain"
    assert result["selected"]["conditions"] == [edit.proposed]


@pytest.mark.parametrize(("change", "status"), [
    ({"target": "qualify?"}, "unbound_review"),
    ({"verdict": "reject", "claims": []}, "rejected"),
    ({"claims": []}, "unbound_claim"),
    ({"verdict": "reject"}, "invalid_rejection"),
    ({"claims": [{"claim": "£12,570", "evidence": [{"reference": "P1", "quote": "£12,570"}]}]}, "unbound_claim"),
    ({"claims": [{"claim": proposal().proposed, "evidence": [{"reference": "P99", "quote": "£12,570"}]}]}, "unbound_claim"),
])
def test_invalid_or_adverse_review_preserves_the_answer(change, status):
    original, edit = selected(), proposal()
    wire = review.request(PACKET, original, edit)
    result = review.collect(PACKET, original, edit, wire, reply(edit, **change))
    assert result["receipt"]["status"] == status
    assert result["selected"] == original


def test_stale_and_missing_reviews_do_not_apply():
    original, edit = selected(), proposal()
    wire = review.request(PACKET, original, edit)
    assert review.collect(PACKET, original, edit, wire + b" ", reply(edit))["selected"] == original
    assert review.collect(PACKET, original, edit, wire, None)["selected"] == original
    assert review.preflight(PACKET, original, proposal(target="qualify?"))["status"] == "unbound_exact_target"


def test_scope_checks_inspect_full_revised_field():
    original = selected(rationale="The standard allowance was £12,570 for 2021–22.")
    edit = proposal(field="rationale", original="2021–22", proposed="2021–22 through 2026–27")
    result = review.preflight(PACKET, original, edit)
    assert result["uncovered"][0]["tax_year_starts"] == [2022]

    original = selected(rationale="The rule does not indicate whether you must tell your employer.")
    edit = proposal(field="rationale", original="tell your employer", proposed="give notice before leaving")
    assert review.preflight(PACKET, original, edit)["status"] == "removed_explicit_uncertainty"


def test_conditional_total_cap_reaches_review_without_payment_start():
    packet = Packet(question=Q, policy="Eligible payments can be paid for up to 39 weeks.",
                    scenario="I requested payments 26 weeks ago.")
    original = selected(packet, rationale="The eligible period applies.")
    edit = proposal(packet, proposed="Continue for the remaining eligible period, up to a total of 39 weeks.")
    binding = review.preflight(packet, original, edit)
    assert binding["duration_scope"] == [{
        "kind": "total_cap", "phrase": "up to a total of 39 weeks", "references": ["P1"],
    }]
    request = review.request(packet, original, edit)
    assert b"missing start dates" in request
    output = review.collect(packet, original, edit, request, reply(edit))
    assert output["selected"]["conditions"] == [edit.proposed]


@pytest.mark.parametrize(("text", "status"), [
    ("Continue for the remaining 13 weeks.", "uncovered_remaining_duration"),
    ("You have 13 weeks left.", "uncovered_remaining_duration"),
    ("Continue for another 13 weeks.", "uncovered_remaining_duration"),
    ("Continue for 13 more weeks.", "uncovered_remaining_duration"),
    ("Continue for 13 more weeks remaining.", "uncovered_remaining_duration"),
    ("Continue for the remaining eligible period, up to a total of 40 weeks.", "uncovered_duration_cap"),
    ("Continue for the remaining eligible period, up to a total of 39 days.", "uncovered_duration_cap"),
])
def test_duration_scope_cannot_be_inferred_from_request_date(text, status):
    packet = Packet(question=Q, policy="Eligible payments can be paid for up to 39 weeks.",
                    scenario="I requested payments 26 weeks ago.")
    original = selected(packet, rationale="The eligible period applies.")
    edit = proposal(packet, proposed=text, evidence=[
        {"reference": "P1", "quote": packet.policy}, {"reference": "S1", "quote": packet.scenario}])
    result = review.run(packet, original, edit, lambda _: pytest.fail("unexpected dispatch"))
    assert result["binding"]["status"] == status
    assert result["selected"] == original


def test_cited_case_fact_can_support_remaining_duration():
    packet = Packet(question=Q, policy="Eligible payments can be paid for up to 39 weeks.",
                    scenario="The statement shows 13 weeks remaining.")
    original = selected(packet, rationale="The eligible period applies.")
    edit = proposal(packet, proposed="Continue for the remaining 13 weeks.", evidence=[
        {"reference": "P1", "quote": packet.policy}, {"reference": "S1", "quote": packet.scenario}])
    binding = review.preflight(packet, original, edit)
    assert binding["status"] == "bound"
    assert binding["duration_scope"][0]["references"] == ["S1"]


@pytest.mark.parametrize(("claim", "evidence", "expected"), [
    ("Continue for the remaining 13 months.", "The award gives 13 months of eligible payments left.", "bound"),
    ("Continue for thirteen months of grant payments remaining.", "The award gives 13 months of grant payments left.", "bound"),
    ("Continue for the remaining 13 months.", "The award gives thirteen months of grant payments left.", "bound"),
    ("Continue for the remaining 13 months.", "The award gives 12–13 months of payments left.", "uncovered_remaining_duration"),
    ("Continue for the remaining 13 months.", "The award gives around 13 months of payments left.", "uncovered_remaining_duration"),
    ("Continue for the remaining 13 months.", "I applied 13 months ago and left the grant program.", "uncovered_remaining_duration"),
    ("Continue for the remaining 13 months.", "I had 13 months of payments that are not left.", "uncovered_remaining_duration"),
    ("While eligible, continue up to 18 months in total.", "I applied 5 months ago.", "bound"),
    ("While eligible, continue up to nineteen months altogether.", "I applied 5 months ago.", "uncovered_duration_cap"),
])
def test_duration_phrasing_keeps_amount_and_unit_bound(claim, evidence, expected):
    policy = "Eligible award holders can receive payments for up to eighteen months."
    packet = Packet(question=Q, policy=policy, scenario=evidence)
    original = selected(packet, rationale="The eligible period applies.")
    edit = proposal(packet, proposed=claim, evidence=[
        {"reference": "P1", "quote": policy}, {"reference": "S1", "quote": evidence}])
    binding = review.preflight(packet, original, edit)
    assert binding["status"] == expected
    assert len(binding["duration_scope"]) == 1


def test_append_reviews_new_claim_and_preserves_context():
    original = selected() | {"conditions": ["You must qualify for the general route."]}
    retained = original["conditions"][0]
    added = "The standard allowance was £12,570 in 2021–22."
    edit = proposal(original=retained, proposed=retained + " " + added)
    binding = review.preflight(PACKET, original, edit)
    assert binding["retained_prefix"] == retained
    wire = review.request(PACKET, original, edit)
    assert b"Retained claims do not need fresh" in wire
    raw = reply(edit, claims=[{"claim": added, "evidence": [edit.evidence[0].model_dump()]}])
    result = review.collect(PACKET, original, edit, wire, raw)
    assert result["receipt"]["status"] == "approved"
    assert result["selected"]["conditions"] == [edit.proposed]
    assert result["original"] == original

    for span in (retained, "£12,570"):
        raw = reply(edit, claims=[{"claim": span, "evidence": [edit.evidence[0].model_dump()]}])
        result = review.collect(PACKET, original, edit, wire, raw)
        assert result["receipt"]["status"] == "unbound_claim"
        assert result["selected"] == original


def test_prefix_exemption_does_not_cover_partial_or_rewritten_field():
    original = selected(rationale="Qualification is needed. The policy gives several routes.")
    added = "The standard allowance was £12,570 in 2021–22."
    partial = proposal(field="rationale", original="Qualification is needed.",
                       proposed="Qualification is needed. " + added)
    assert "retained_prefix" not in review.preflight(PACKET, original, partial)
    changed = proposal(field="rationale", original=original["rationale"],
                       proposed="Qualification is optional. " + added)
    assert "retained_prefix" not in review.preflight(PACKET, original, changed)


def test_append_still_requires_supported_dates_and_checks_uncertainty():
    original = selected() | {"conditions": ["The applicable year is unknown."]}
    retained = original["conditions"][0]
    edit = proposal(original=retained, proposed=retained + " The standard allowance was £12,570 in 2022–23.")
    assert review.preflight(PACKET, original, edit)["status"] == "uncovered_tax_year"
    edit = edit.model_copy(update={"proposed": "The applicable year is 2021–22."})
    assert review.preflight(PACKET, original, edit)["status"] == "removed_explicit_uncertainty"
