import pytest

from bench import answer_specific_reading_comparison_v342 as C


def test_score_tracks_recovered_lost_and_new_wrong_separately():
    rows = [
        dict(
            case_id="recover",
            reference="yes",
            baseline_answer="abstain",
            treatment_answer="yes",
            validated_binary_reading_count=1,
        ),
        dict(
            case_id="keep",
            reference="no",
            baseline_answer="no",
            treatment_answer="no",
            validated_binary_reading_count=1,
        ),
        dict(
            case_id="lose",
            reference="yes",
            baseline_answer="yes",
            treatment_answer="abstain",
            validated_binary_reading_count=0,
        ),
        dict(
            case_id="fp",
            reference="no",
            baseline_answer="abstain",
            treatment_answer="yes",
            validated_binary_reading_count=1,
        ),
        dict(
            case_id="fn",
            reference="yes",
            baseline_answer="abstain",
            treatment_answer="no",
            validated_binary_reading_count=1,
        ),
        dict(
            case_id="scoped",
            reference="yes",
            baseline_answer="abstain",
            treatment_answer="abstain",
            validated_binary_reading_count=2,
        ),
    ]
    score = C.score_rows(rows)
    assert score["recovered_abstentions"] == 1
    assert score["lost_correct_commitments"] == 1
    assert score["new_fp"] == 1 and score["new_fn"] == 1
    assert score["new_wrong_binary"] == 2
    assert score["useful_scoped_answer_cases_from_baseline_abstentions"] == 4
    assert score["validated_binary_readings"] == 6


def test_primary_failure_stays_separate_from_abstention_and_alternative_failures():
    rows = [
        dict(
            case_id="failure",
            reference="no",
            baseline_answer="abstain",
            treatment_answer=None,
            treatment_status="operational_failure",
            validated_binary_reading_count=0,
            operational_failure=True,
        ),
        dict(
            case_id="partial",
            reference="no",
            baseline_answer="no",
            treatment_answer="no",
            validated_binary_reading_count=1,
            operational_failure=True,
        ),
    ]
    result = C.score_rows(rows)
    assert result["treatment"]["operational_failure"] == 1
    assert result["treatment"]["abstain"] == 0
    assert result["treatment"]["tn"] == 1
    assert result["operational_failure_cases"] == 2


def test_boolean_is_not_a_valid_reading_count():
    with pytest.raises(ValueError, match="nonnegative integer"):
        C.score_rows(
            [
                dict(
                    case_id="bad-count",
                    reference="yes",
                    baseline_answer="yes",
                    treatment_answer="yes",
                    validated_binary_reading_count=True,
                )
            ]
        )
