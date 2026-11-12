from bench import answer_specific_reading_comparison_v342 as C


def test_score_tracks_recovered_lost_and_new_wrong_separately():
    rows = [
        dict(case_id="recover", reference="yes", baseline_answer="abstain", treatment_answer="yes", validated_binary_reading_count=1),
        dict(case_id="keep", reference="no", baseline_answer="no", treatment_answer="no", validated_binary_reading_count=1),
        dict(case_id="lose", reference="yes", baseline_answer="yes", treatment_answer="abstain", validated_binary_reading_count=0),
        dict(case_id="fp", reference="no", baseline_answer="abstain", treatment_answer="yes", validated_binary_reading_count=1),
        dict(case_id="fn", reference="yes", baseline_answer="abstain", treatment_answer="no", validated_binary_reading_count=1),
        dict(case_id="scoped", reference="yes", baseline_answer="abstain", treatment_answer="abstain", validated_binary_reading_count=2),
    ]
    score = C.score_rows(rows)
    assert score["recovered_abstentions"] == 1
    assert score["lost_correct_commitments"] == 1
    assert score["new_fp"] == 1 and score["new_fn"] == 1
    assert score["new_wrong_binary"] == 2
    assert score["useful_scoped_answer_cases_from_baseline_abstentions"] == 4
    assert score["validated_binary_readings"] == 6
