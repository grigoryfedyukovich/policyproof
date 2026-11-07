"""Accountability checks added by source-fidelity review V4."""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from bench import source_fidelity_review_v4 as review


def finding(**changes):
    data = dict(
        finding_id="f1",
        component_id="rules:eligibility",
        defect_kind="omitted_exception",
        encoded_claim="Eligibility always requires the threshold.",
        source_supported_relation="The threshold has a scoped exception.",
        mismatch="The included universal omits that exception.",
        evidence_ids=("c001",),
        answer_impact="committed_rule_overbreadth",
        scopes=("included_commitment_fidelity",),
        target_part_id="answer",
        target_mode="eligibility",
        affected_commitment_ids=("ordinary_hours_requirement",),
        source_condition_ids=("temporary_continuation_below_threshold",),
        unresolved_interpretation_ids=(),
    )
    data.update(changes)
    return review.Finding(**data)


def request_catalog():
    return dict(
        source_condition_catalog=dict(
            target_parts={"answer": "eligibility"},
            commitment_ids=["ordinary_hours_requirement"],
            source_condition_ids=["temporary_continuation_below_threshold"],
            unresolved_interpretation_ids=["scope_uncertain"],
        )
    )


def test_finding_must_name_an_executable_condition_or_explicit_unresolved_interpretation():
    with pytest.raises(ValidationError, match="executable source condition"):
        finding(source_condition_ids=(), unresolved_interpretation_ids=())


def test_finding_is_bound_to_frozen_target_mode_commitment_and_condition():
    reply = SimpleNamespace(source_translation_findings=(finding(),), interpretation_concerns=())
    review._accountability(request_catalog(), reply)
    with pytest.raises(ValueError, match="modality"):
        review._accountability(
            request_catalog(),
            SimpleNamespace(
                source_translation_findings=(finding(target_mode="available_route"),),
                interpretation_concerns=(),
            ),
        )
    with pytest.raises(ValueError, match="included commitment"):
        review._accountability(
            request_catalog(),
            SimpleNamespace(
                source_translation_findings=(
                    finding(affected_commitment_ids=("invented_commitment",)),
                ),
                interpretation_concerns=(),
            ),
        )
    with pytest.raises(ValueError, match="source-condition identity"):
        review._accountability(
            request_catalog(),
            SimpleNamespace(
                source_translation_findings=(finding(source_condition_ids=("invented_test",)),),
                interpretation_concerns=(),
            ),
        )


def test_current_scenario_scope_cannot_excuse_a_defective_included_commitment():
    with pytest.raises(ValueError, match="included_commitment_fidelity"):
        review._accountability(
            request_catalog(),
            SimpleNamespace(
                source_translation_findings=(finding(scopes=("scenario_derivation",)),),
                interpretation_concerns=(),
            ),
        )


def test_pure_target_interpretation_concern_may_leave_commitment_list_empty():
    concern = review.InterpretationConcern(
        concern_id="u1",
        component_id="query",
        kind="target_interpretation",
        interpretation="The fixed target wording has an unresolved reading.",
        evidence_ids=("c001",),
        scopes=("scenario_derivation",),
        target_part_id="answer",
        target_mode="eligibility",
        affected_commitment_ids=(),
        source_condition_ids=(),
        unresolved_interpretation_ids=("scope_uncertain",),
    )
    review._accountability(
        request_catalog(),
        SimpleNamespace(source_translation_findings=(), interpretation_concerns=(concern,)),
    )
