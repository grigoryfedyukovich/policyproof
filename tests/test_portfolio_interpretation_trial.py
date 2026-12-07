from bench.portfolio_interpretation_trial import _fixture, _harms, authored, collect, freeze
from bench.roadmap_full_inputs import read


def test_all_authored_cases_pass_real_input_to_scored_terminal_path(tmp_path):
    result = authored(tmp_path)
    assert result == {"terminal": 52, "authored": {"controlled": 28, "scope": 24}, "decision": "offline_only"}
    requests = list((tmp_path / "wires").glob("interpretation-*.txt"))
    assert requests
    for path in requests:
        text = path.read_text()
        assert '"target_vocabulary"' not in text
        assert '"fact_vocabulary"' not in text
        assert '"expected_answer"' not in text
    assert read(tmp_path / "closeout.json")["native_generation_jobs"] == 0


def test_malformed_case_does_not_discard_its_sibling(tmp_path):
    def row(question):
        return {"inputs": {"question": question, "scenario": "", "policy": "A policy sentence.",
                           "supplemental_evidence": []},
                "baseline": {"aggregate_decision": {"answer": "abstain"}, "selected_response": None,
                             "qualified_or_criteria": []}}

    cases = {"a": row("Question A?"), "b": row("Question B?")}
    freeze(tmp_path, cases, {"a": {}, "b": {}}, "authored", histories=())
    _fixture(tmp_path, "interpretation", {"a": {"hello": 1}, "b": {"hello": 2}}, malformed="a")
    assert collect(tmp_path, "interpretation") == {"a": ("invalid", None), "b": ("present", {"hello": 2})}


def test_confirmed_possible_and_missing_harms_remain_distinguishable():
    assert _harms([{"introduced_unsupported": "yes", "lost_supported": "no"},
                   {"introduced_unsupported": "yes", "lost_supported": "unresolved"}], changed=True) == {
        "confirmed": ["introduced_unsupported"], "possible": ["introduced_unsupported", "lost_supported"],
    }
    assert _harms([], changed=True) == {"confirmed": [], "possible": []}
