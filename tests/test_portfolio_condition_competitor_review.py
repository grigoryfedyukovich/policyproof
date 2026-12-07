from bench.portfolio_condition_competitor_review import READERS, _enroll, _packet, summarize
from bench.portfolio_condition_context import ARMS


def case(case_id):
    return {"id": case_id, "url": f"https://example.test/{case_id}", "document_sha256": case_id,
            "question": "May I qualify?", "scenario": "I rent.",
            "policy": {"u01": "Owners qualify.", "u02": "Payment is required.", "u03": "General remarks."},
            "fixed_answers": {"b": "yes"}, "conditions": {"b": ["Payment is required."]}}


def competitor():
    return {"branch": "b", "text": "General remarks.", "can_enter_gold_count_cutoff": True}


def test_enrollment_keeps_arm_and_published_membership_out_of_full_source_requests():
    cases = {cid: case(cid) for cid in ("x", "y", "z")}
    traces = {ARMS[0]: {"x": [competitor()], "y": [competitor()], "z": []},
              ARMS[1]: {"x": [competitor()], "y": [], "z": [competitor()]}}
    public, private, available = _enroll(cases, traces, quota=1)
    assert available == {"shared": 1, "unit_only": 1, "context_only": 1}
    assert {row["case_id"] for row in private.values()} == set(cases)
    for key, packet in public.items():
        assert packet["inputs"]["policy"] == cases[private[key]["case_id"]]["policy"]
        assert set(packet["inputs"]) == {"question", "scenario", "policy", "fixed_answer", "targets"}
        assert sorted(packet["inputs"]["targets"].values()) == [["u02"], ["u03"]]
        assert {item["kind"] for item in private[key]["targets"].values()} == {
            private[key]["competitor_stratum"], "published_control",
        }


def test_summarize_keeps_invalid_reader_evidence_and_disputed_roles_visible():
    packet, aliases = _packet(case("x"), "b", ("Payment is required.", "General remarks."))
    control = next(alias for alias, text in aliases.items() if text == "Payment is required.")
    extra = next(alias for alias in aliases if alias != control)
    private = {"p": {"targets": {control: {"kind": "published_control"}, extra: {"kind": "shared"}}}}
    condition = {"role": "unresolved_condition", "policy_ids": ["u02"], "scenario_quote": None,
                 "reason": "Payment is mandatory and the scenario is silent about it."}
    context = {"role": "rule_context", "policy_ids": ["u03"], "scenario_quote": None,
               "reason": "The passage adds no eligibility test."}
    captures = {
        READERS[0]: {"p": ("present", {control: condition, extra: context})},
        READERS[1]: {"p": ("present", {
            control: condition | {"role": "established_fact", "scenario_quote": "I paid."},
            extra: context | {"role": "uncertain"},
        })},
    }
    scored = summarize({"p": packet}, private, captures)
    assert scored["by_stratum"]["published_control"] == {
        "enrolled": 1, "reader/valid": 1, "reader/invalid": 1, "incomplete": 1,
    }
    assert scored["by_stratum"]["shared"] == {"enrolled": 1, "reader/valid": 2, "disputed": 1}
