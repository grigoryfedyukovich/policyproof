import pytest

from bench.portfolio_scoring import CANDIDATE_LANES, POLICIES, evaluate


def terminal(value=None, *, status="completed", field="answer", **cost):
    return {
        "status": status,
        "result": {field: value} if status == "completed" else None,
        "cost": cost,
    }


@pytest.fixture
def ledgers():
    labels = {
        "old": {"published": "yes", "split": "dev"},
        "recovered": {"published": "yes", "split": "dev"},
        "timeout": {"published": "yes", "split": "dev"},
        "compact": {"published": "no", "split": "dev"},
        "hold": {"published": "hold", "split": "dev"},
        "test": {"published": "unadjudicated", "split": "test_no_answer"},
    }
    cases = dict.fromkeys(labels, {})
    candidates = {
        lane: {case: terminal("abstain", model_calls=1) for case in labels}
        for lane in CANDIDATE_LANES
    }
    candidates["N"]["old"] = terminal("yes", model_calls=1, input_tokens=10)
    candidates["N"]["timeout"] = terminal(status="timeout", model_calls=1)
    candidates["R"]["timeout"] = terminal("yes", model_calls=1)
    candidates["R2"]["compact"] = terminal("no", model_calls=0.5, input_tokens=3)
    candidates["R2"]["test"] = terminal(status="not_applicable", model_calls=0)
    candidates["B"]["old"] = terminal("no", model_calls=1)
    candidates["B"]["recovered"] = terminal("no", model_calls=1)
    candidates["B"]["test"] = terminal("yes", model_calls=1)
    candidates["B"]["hold"] = terminal("yes", model_calls=1)
    candidates["C"]["recovered"] = terminal("yes", model_calls=1, input_tokens=12)
    candidates["C"]["timeout"] = terminal(status="acquisition_failed", model_calls=0)
    references = {
        "N": {
            "old": {"answer": "yes"},
            "recovered": {"answer": "hold"},
            "compact": {"answer": "no"},
            "hold": {"answer": "hold"},
        },
        "B": {
            "old": {"answer": "no"},
            "recovered": {"answer": "hold"},
            "hold": {"answer": "hold"},
            "test": {"answer": "yes"},
        },
        "C": {"recovered": {"answer": "yes"}},
    }
    admissions = {
        "N": {"old": terminal("reject", field="decision", model_calls=0.5)},
        "R": {"timeout": terminal(status="invalid", model_calls=0.5)},
        "R2": {"compact": terminal("admit", field="decision", model_calls=0.5)},
        "B": {
            "old": terminal("admit", field="decision", model_calls=0.5),
            "recovered": terminal("hold", field="decision", model_calls=0.5),
        },
        "C": {"recovered": terminal("admit", field="decision", model_calls=0.5)},
    }
    historical = {"old": "yes", "timeout": "yes", "recovered": "abstain", "compact": "split"}
    return cases, labels, candidates, references, admissions, historical


def test_policy_admission_and_origination_are_independent_of_evaluator_reference(ledgers):
    score = evaluate(*ledgers)
    results = score["policies"]
    raw = results["N>B>C"]
    additions = results["N>B>C_admit_additions"]
    verify_all = results["N>B>C_verify_all"]

    assert raw["by_case"]["recovered"]["selected_lane"] == "B"
    assert raw["by_case"]["recovered"]["source_matched_result"] == "commitment_on_hold"
    assert additions["by_case"]["recovered"]["selected_lane"] == "C"
    assert additions["by_case"]["recovered"]["conflict"]
    assert additions["by_case"]["recovered"]["blocked_lanes"] == ("B",)
    assert additions["by_case"]["recovered"]["source_matched_result"] == "TP"
    assert additions["source_matched_vs_N"]["reference_changed_case_ids"] == ["recovered"]

    assert additions["by_case"]["old"]["selected_lane"] == "N"
    assert verify_all["by_case"]["old"]["selected_lane"] == "B"
    assert verify_all["by_case"]["old"]["source_matched_result"] == "TN"
    assert verify_all["by_case"]["old"]["published_result"] == "FN"
    assert verify_all["by_case"]["old"]["original_preservation_result"] == "FN"
    assert verify_all["published_binary_vs_N"]["case_ids"]["correct_to_wrong"] == ["old"]

    assert raw["published_hold"]["commitment_on_hold"] == 1
    assert additions["published_hold"]["appropriate_hold"] == 1
    assert raw["source_matched_by_split"]["test_no_answer"]["binary"]["TP"] == 1
    assert raw["published_binary"]["case_count"] == 4
    assert raw["original_preservation"]["case_count"] == 2


def test_repeat_reuses_original_reference_and_failure_statuses_stay_visible(ledgers):
    score = evaluate(*ledgers)
    policies = score["policies"]
    repeated = policies["N>R>R2"]
    compact = repeated["by_case"]["compact"]
    assert compact["selected_lane"] == "R2"
    assert compact["source_reference_lane"] == "N"
    assert compact["source_matched_result"] == "TN"
    assert repeated["published_binary_vs_N"]["case_ids"]["failure_to_correct"] == ["timeout"]
    assert repeated["published_binary_vs_N"]["case_ids"]["abstain_to_correct"] == ["compact"]
    assert repeated["first_failure_buckets"] == {"N:timeout": ["timeout"]}
    assert score["failure_buckets_by_lane"]["R2"] == {}
    assert score["candidate_skip_counts"]["R2"] == 1
    assert score["failure_buckets_by_lane"]["C"] == {"acquisition_failed": 1}
    assert policies["C>B>N_keep_failure"]["by_case"]["timeout"]["answer"] == "failure"
    assert policies["N"]["by_case"]["timeout"]["answer"] == "failure"
    assert policies["N>R>R2_admit_additions"]["by_case"]["compact"]["selected_lane"] == "R2"
    assert policies["N>R_admit_additions"]["by_case"]["timeout"]["answer"] == "abstain"
    assert score["admission_dispositions_by_lane"]["R"] == {"invalid": 1}


def test_candidate_union_counts_cases_once_and_cost_observations_stay_partial(ledgers):
    score = evaluate(*ledgers)
    union = score["candidate_union_published_binary"]
    assert union["TP"] == 3
    assert union["TN"] == 1
    assert union["correct"] == 4
    assert union["case_ids_by_polarity"]["TP"]["recovered"] == ["C"]
    slate = score["policies"]["N>B>C"]
    assert slate["logical_candidate_cost"]["input_tokens"] == {
        "observed_total": 22,
        "observed_rows": 2,
        "registered_rows": 18,
    }
    guarded = score["policies"]["N>B>C_admit_additions"]
    assert guarded["logical_admission_cost"]["model_calls"]["observed_total"] == 1.5
    assert slate["logical_admission_cost"] == {}
    assert set(score["policies"]) == set(POLICIES)


def test_selection_is_unchanged_when_scoring_labels_and_references_are_rotated(ledgers):
    original = evaluate(*ledgers)
    _, labels, _, references, _, historical = ledgers
    labels["old"]["published"] = "no"
    labels["recovered"]["published"] = "hold"
    references["N"]["old"]["answer"] = "no"
    references["C"]["recovered"]["answer"] = "hold"
    historical["old"] = "no"
    changed = evaluate(*ledgers)
    for name in POLICIES:
        for case_id, before in original["policies"][name]["by_case"].items():
            after = changed["policies"][name]["by_case"][case_id]
            for key in ("answer", "selected_lane", "blocked_lanes", "reason", "conflict"):
                assert before[key] == after[key]


def test_nonterminal_or_unregistered_candidate_receipts_are_invalid(ledgers):
    _, _, candidates, _, _, _ = ledgers
    candidates["C"]["timeout"] = terminal(status="untouched")
    with pytest.raises(ValueError, match="terminal status"):
        evaluate(*ledgers)
    del candidates["C"]["timeout"]
    with pytest.raises(ValueError, match="cover every registered case"):
        evaluate(*ledgers)
