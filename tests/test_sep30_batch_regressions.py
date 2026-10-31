"""Regression fixtures extracted from Sep-30 staged traces.

Real corpus snippets live only in tests. Production prompts/scripts must stay
benchmark-agnostic; these fixtures exercise generic matching/control-flow code.
"""
from __future__ import annotations

from _arc_source import arc_bench_source, arc_bench_tree
import importlib.util
import re
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


@pytest.fixture(scope="module")
def arc():
    spec = importlib.util.spec_from_file_location("arc_sep30", _ROOT / "bench" / "arc_bench.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


DEV0_QUESTION = "How long will it be before I hear back from the court?"
DEV0_DURATION = (
    "Within 10 days of receiving your application the court will send you a "
    "case number and a date for a meeting."
)
DEV0_OTHER = "You might be able to get a special guardian allowance from the local council."

DEV5_QUESTION = (
    "Can my partner take leave from work due to my stillbirth even though he is "
    "not the biological parent of the child?"
)
DEV5_POLICY = (
    "You and your partner may be able to take time off work if your child dies "
    "before they turn 18, or if you have a stillbirth after 24 weeks of pregnancy."
)
DEV5_OTHER = "You might be able to get Statutory Parental Bereavement Pay."

DEV8_QUESTION = (
    "Is there a way he can be compensated for the damages after this unfortunate episode?"
)
DEV8_POLICY = (
    "If you’re severely disabled as a result of a vaccination against certain "
    "diseases, you could get a one-off tax-free payment."
)
DEV8_OTHER = "You can also appeal to the Social Security and Child Support Tribunal."


def test_unmatched_ranker_does_not_hardcode_temporal_semantics(arc) -> None:
    # Temporal interpretation belongs to a later semantic refinement step; the
    # production ranker is intentionally only a generic lexical prefilter.
    got = arc.unsupported_fragments_relevant_to_unmatched_question(
        [{"text": DEV0_DURATION}, {"text": DEV0_OTHER}], DEV0_QUESTION
    )
    assert got == []


def test_unmatched_partner_leave_question_targets_policy_eligibility_fragment(arc) -> None:
    got = arc.unsupported_fragments_relevant_to_unmatched_question(
        [{"text": DEV5_POLICY}, {"text": DEV5_OTHER}], DEV5_QUESTION
    )
    assert got == [DEV5_POLICY]


def test_unmatched_ranker_does_not_hardcode_compensation_synonyms(arc) -> None:
    # No benchmark-shaped compensation/payment synonym table in runtime code.
    got = arc.unsupported_fragments_relevant_to_unmatched_question(
        [{"text": DEV8_POLICY}, {"text": DEV8_OTHER}], DEV8_QUESTION
    )
    assert got == []


def test_unmatched_ranker_can_use_generic_lexical_overlap(arc) -> None:
    question = "Can the tenant renew the permit online?"
    relevant = "A tenant may renew the permit online after registration."
    other = "The office publishes annual statistics."
    got = arc.unsupported_fragments_relevant_to_unmatched_question(
        [{"text": relevant}, {"text": other}], question
    )
    assert got == [relevant]


def test_irrelevant_scenario_leftover_does_not_veto_conclusive_solver_finding(arc) -> None:
    force, reasons = arc._compute_force_abstain(
        finding_already_conclusive=True,
        formalization_uncertain=False,
        scenario_unsupported=True,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    assert force is False
    assert reasons == []


def test_scenario_refinement_requires_verifier_relevance(arc) -> None:
    assert arc.collect_phase2_refinement_diagnostics(
        scenario_unsupported=True,
        scenario_unsupported_relevant=False,
    ) == {}
    got = arc.collect_phase2_refinement_diagnostics(
        scenario_unsupported=True,
        scenario_unsupported_relevant=True,
    )
    assert set(got) == {"scenario"}
    assert "verifier-relevant" in got["scenario"][0]["reason"]


def test_question_prompt_delegates_applicability_to_solver(arc) -> None:
    prompt = arc.build_question_prompt()
    assert "Match meaning, actor, governed action/status, and speech act" in prompt
    assert "outcome_modal_families" in prompt
    assert "solver" in prompt.lower()
    assert "matched=false" in prompt


def test_solver_status_is_reported_separately_from_verifier_finding() -> None:
    source = arc_bench_source(_ROOT / "bench" / "arc_bench.py")
    assert "Solver checks" in source
    assert "Proof query" in source
    assert "Rules ∧ Scenario ∧ ¬Conclusion = UNSAT" in source
    assert "Rules ∧ Scenario ∧ Conclusion = UNSAT" in source


def test_real_trace_snippets_do_not_leak_into_runtime_python() -> None:
    """Corpus fixtures may live in tests, never in production Python source."""
    runtime_roots = [_ROOT / "bench", _ROOT / "backend"]
    runtime_files = [
        p for root in runtime_roots for p in root.rglob("*.py")
        if "tests" not in p.parts and "__pycache__" not in p.parts
    ]
    runtime = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in runtime_files)
    lowered = runtime.lower()
    forbidden = [DEV0_QUESTION, DEV0_DURATION, DEV5_QUESTION, DEV5_POLICY, DEV8_QUESTION, DEV8_POLICY]
    for phrase in forbidden:
        assert phrase.lower() not in lowered, phrase
    assert re.search(r"\bdev-\d+\b", runtime, re.I) is None


def test_question_refinement_requires_query_relevant_unsupported_text(arc) -> None:
    got = arc.collect_phase2_refinement_diagnostics(
        question_unsupported=True,
        question_unsupported_relevant=False,
    )
    assert got == {}

    got = arc.collect_phase2_refinement_diagnostics(
        question_unsupported=True,
        question_unsupported_relevant=True,
    )
    assert set(got) == {"question"}
    assert "query-relevant" in got["question"][0]["reason"]


def test_question_unsupported_overlap_is_anchored_to_selected_sink(arc) -> None:
    fragments = [
        {"text": "You can request a review of the decision.", "reason": "partial translation"},
        {"text": "A copy of the annual report is available online.", "reason": "irrelevant remainder"},
    ]
    sid = "may_request_a_review"
    matches = arc._unsupported_fragments_overlapping_symbol_ids(
        fragments,
        {sid},
        name_map={sid: "may request a review"},
    )
    assert matches == ["You can request a review of the decision."]

# ── Progressive refinement selectivity: unmatched question routing ────────────

def test_unmatched_question_refines_when_related_source_candidate_exists(arc) -> None:
    got = arc.plausible_outcome_candidates_for_unmatched_question(
        "Can I request a review of the decision?",
        ["may_request_a_review", "must_submit_annual_report"],
        name_map={
            "may_request_a_review": "may request a review",
            "must_submit_annual_report": "must submit annual report",
        },
    )
    assert got == ["may_request_a_review"]


def test_unmatched_question_does_not_refine_without_candidate_evidence(arc) -> None:
    assert arc.plausible_outcome_candidates_for_unmatched_question(
        "Can I challenge the decision?",
        ["must_submit_annual_report", "may_claim_expenses"],
        name_map={
            "must_submit_annual_report": "must submit annual report",
            "may_claim_expenses": "may claim expenses",
        },
    ) == []

    got = arc.collect_phase2_refinement_diagnostics(
        question_matched=False,
        unmatched_question_actionable=False,
        conclusion_is_false_placeholder=True,
    )
    assert got == {}


def test_unmatched_question_other_positive_fault_signal_still_refines(arc) -> None:
    got = arc.collect_phase2_refinement_diagnostics(
        question_matched=False,
        unmatched_question_actionable=False,
        conclusion_is_false_placeholder=True,
        audit_ok=False,
        audit_reason="question conclusion failed deterministic semantic audit",
    )
    assert set(got) == {"question"}
    assert got["question"][0]["source"] == "deterministic_semantic_audit"


def test_unmatched_question_role_context_alone_is_not_candidate_evidence(arc) -> None:
    # Sharing the role/topic (special guardian) is not enough when the asked
    # predicate is living abroad and the candidate is about becoming a guardian.
    got = arc.plausible_outcome_candidates_for_unmatched_question(
        "As his special guardian, can I take my nephew to live abroad for a year?",
        ["may_you_apply_to_be_a_childs_special_guardian"],
    )
    assert got == []

# ── Progressive refinement selectivity: unmatched policy fallback ────────────

def test_unmatched_policy_fallback_rejects_role_topic_only_overlap(arc) -> None:
    question = (
        "Can my sister and I over-rule our other sister and fellow EPA attorney "
        "to do what we believe is in our brother's best interests?"
    )
    topical_only = "You should also tell any other attorneys appointed on the EPA"
    assert arc.unsupported_fragments_relevant_to_unmatched_question(
        [{"text": topical_only}], question
    ) == []


def test_unmatched_policy_fallback_keeps_policy_bearing_predicate_overlap(arc) -> None:
    question = "Will we be eligible for paid leave from work during foster care training?"
    relevant = "You do not have a statutory right to time off work to care for foster children."
    assert arc.unsupported_fragments_relevant_to_unmatched_question(
        [{"text": relevant}], question
    ) == [relevant]


def test_unmatched_policy_fallback_rejects_descriptive_topic_overlap_for_permission(arc) -> None:
    question = "Can we still claim gift aid on unpaid donations?"
    descriptive = "You'll get a Gift Aid payment by BACS within 4 weeks."
    assert arc.unsupported_fragments_relevant_to_unmatched_question(
        [{"text": descriptive}], question
    ) == []


def test_unmatched_question_candidate_evidence_rejects_topic_only_passport_citizenship(arc) -> None:
    assert arc.plausible_outcome_candidates_for_unmatched_question(
        "Can I have my British passport back? I know that Italy allows double citizenship.",
        [
            "may_you_renounce_your_british_citizenship",
            "may_you_give_up_your_british_citizenship_or_status",
        ],
    ) == []


def test_unmatched_question_candidate_evidence_rejects_context_object_without_predicate(arc) -> None:
    assert arc.plausible_outcome_candidates_for_unmatched_question(
        "Is it true that a CBT is not needed with a driving licence?",
        ["may_the_training_school_ask_you_to_share_your_driving_licence_information_with_them_before_the_course"],
    ) == []
    assert arc.plausible_outcome_candidates_for_unmatched_question(
        "Will our account be closed?",
        ["may_you_view_the_report_in_your_hmrc_online_account_from_the_12th_of_the_next_tax_month"],
    ) == []


def test_unmatched_question_candidate_evidence_keeps_action_plus_distinctive_object(arc) -> None:
    assert arc.plausible_outcome_candidates_for_unmatched_question(
        "Can we still claim gift aid on unpaid donations?",
        ["may_you_claim_gift_aid_on_donations_from_individuals"],
    ) == ["may_you_claim_gift_aid_on_donations_from_individuals"]
    assert arc.plausible_outcome_candidates_for_unmatched_question(
        "Will I have to pay for a basic maths and english course?",
        ["must_in_most_cases_you_not_have_to_pay_for_level_1_and_2_english_and_maths_courses"],
    ) == ["must_in_most_cases_you_not_have_to_pay_for_level_1_and_2_english_and_maths_courses"]
    assert arc.plausible_outcome_candidates_for_unmatched_question(
        "Will i need to pay custom duty for the gift?",
        ["may_you_have_to_pay_vat_customs_duty_or_excise_duty"],
    ) == ["may_you_have_to_pay_vat_customs_duty_or_excise_duty"]


def test_unmatched_question_candidate_evidence_keeps_specific_predicate_or_phrase(arc) -> None:
    assert arc.plausible_outcome_candidates_for_unmatched_question(
        "Can I leave before the planned leaving date?",
        ["may_you_allow_staff_to_leave_earlier_than_the_planned_leaving_date"],
    ) == ["may_you_allow_staff_to_leave_earlier_than_the_planned_leaving_date"]
    assert arc.plausible_outcome_candidates_for_unmatched_question(
        "Can the employer choose not to negotiate?",
        ["must_you_negotiate_with_your_employer"],
    ) == ["must_you_negotiate_with_your_employer"]
    assert arc.plausible_outcome_candidates_for_unmatched_question(
        "Will the interest I will be payed count as personal income for me?",
        ["must_your_company_pay_you_the_interest_less_income_tax_at_the_basic_rate_of_20"],
    ) == ["must_your_company_pay_you_the_interest_less_income_tax_at_the_basic_rate_of_20"]
