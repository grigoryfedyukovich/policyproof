"""Source-independent repair, ambiguity, and first-response preservation controls."""

import copy
import json
import stat

import pytest

from bench import commitment_repair as repair

PUBLIC = {
    "id": "synthetic-member",
    "policy_text": "Members with a current card may book a room. Suspended members may not book.",
    "scenario": "I am a member. The sky is clear.",
    "question": "Can I book a room with my current card?",
}


def ref(name):
    return {"op": "ref", "symbol_id": name}


def neg(node):
    return {"op": "not", "arg": node}


def both(*args):
    return {"op": "and", "args": list(args)}


def cite(source, quote=None, public=PUBLIC, *, typed=True):
    text = public[source]
    quote = quote or text
    start = text.index(quote)
    result = {"start": start, "end": start + len(quote), "quote": quote}
    if typed:
        result["source"] = source
    return result


def parent():
    return {
        "declarations": [
            {"symbol_id": sid, "sort": "Bool", "role": role, "description": desc}
            for sid, role, desc in (
                ("member", "fact", "The applicant is a member."),
                ("current", "fact", "The card is current."),
                ("can_book", "decision", "The applicant may book a room."),
            )
        ],
        "rules": [
            {
                "rule_id": "booking",
                "assertion": {
                    "op": "implies",
                    "antecedent": both(ref("member"), ref("current")),
                    "consequent": ref("can_book"),
                },
                "evidence": [
                    cite("policy_text", "Members with a current card may book a room.", typed=False)
                ],
            }
        ],
        "premise": both(ref("member"), ref("current")),
        "query": ref("can_book"),
        "outputs": ["can_book"],
        "interpretation": "Booking permission for this member and card.",
    }


def fact(assertion, source, quote):
    return {"assertion": assertion, "evidence": [cite(source, quote)], "interpretation": quote}


def proposal(old=None):
    old = parent() if old is None else old
    return {
        "parent_sha256": repair.digest(repair._formula(old)),
        "action": "retain",
        "prior_disposition": "retained",
        "defect_kind": "none",
        "reason": "Keep the supported interpretation.",
        "evidence": [],
        "formula": copy.deepcopy(old),
        "observations": [
            fact(ref("member"), "scenario", "I am a member."),
            fact(ref("current"), "question", "my current card"),
        ],
        "target": {
            "meaning": "May this member book a room?",
            "mode": "permission",
            "actor": "applicant",
            "scope": "Booking a room with the described card.",
            "alignment": "exact",
            "question_evidence": [cite("question")],
            "alternatives": [],
        },
        "changes": [],
    }


def change(component, component_id, source="question"):
    return {
        "component": component,
        "component_id": component_id,
        "reason": "Correct the identified source/meaning defect.",
        "evidence": [cite(source)],
    }


def correct(raw, disposition="corrected", kind="query_meaning"):
    raw.update(
        action="correct",
        prior_disposition=disposition,
        defect_kind=kind,
        evidence=[cite("question"), cite("policy_text"), cite("scenario")],
    )


def test_question_fact_is_preserved_and_inputs_are_not_mutated():
    old, raw = parent(), proposal()
    before = copy.deepcopy((PUBLIC, old, raw))
    result = repair.assess(PUBLIC, old, raw)
    assert result["applied"] and result["answer"] == "yes"
    assert result["errors"] == []
    assert all(v == "unsat" for v in result["fact_retention_checks"].values())
    assert (PUBLIC, old, raw) == before


def test_retain_cannot_erase_question_fact_or_decisive_parent():
    old, raw = parent(), proposal()
    raw["formula"]["premise"] = ref("member")
    raw["observations"] = raw["observations"][:1]
    result = repair.assess(PUBLIC, old, raw)
    assert not result["applied"] and result["answer"] == "yes"
    assert result["after"]["finding"] == "OPEN"  # Executed before the delta veto.
    assert ["fact", repair.fact_id(ref("current"))] in [list(v) for v in result["required_changes"]]


def test_explicit_correction_can_withdraw_a_mistaken_fact_without_unioning_it_back():
    old, raw = parent(), proposal()
    raw["formula"]["premise"] = ref("member")
    raw["observations"] = raw["observations"][:1]
    raw["changes"] = [change("fact", repair.fact_id(ref("current")))]
    correct(raw, "unresolved", "observation_support")
    result = repair.assess(PUBLIC, old, raw)
    assert result["applied"] and result["answer"] == "abstain"
    assert result["candidate"]["premise"]["op"] == "ref"
    assert result["parent"]["premise"]["op"] == "and"


def test_cited_source_correction_can_reverse_wrong_commitment():
    old = parent()
    old["rules"][0]["assertion"]["consequent"] = neg(ref("can_book"))
    raw = proposal(old)
    raw["formula"]["rules"] = parent()["rules"]
    raw["changes"] = [change("rule", "booking", "policy_text")]
    correct(raw, kind="source_semantics")
    result = repair.assess(PUBLIC, old, raw)
    assert result["before"]["answer"] == "no"
    assert result["applied"] and result["answer"] == "yes"


def test_target_can_be_corrected_instead_of_freezing_wrong_literal_query():
    old = parent()
    old["query"] = neg(ref("can_book"))
    raw = proposal(old)
    raw["formula"]["query"] = ref("can_book")
    raw["changes"] = [change("query", "query")]
    correct(raw)
    result = repair.assess(PUBLIC, old, raw)
    assert result["before"]["answer"] == "no"
    assert result["applied"] and result["prior_disposition"] == "corrected"


def test_mode_change_requires_explicit_target_delta_even_with_same_query():
    raw = proposal()
    old_target = copy.deepcopy(raw["target"])
    raw["target"]["mode"] = "guidance"
    result = repair.assess(PUBLIC, parent(), raw, parent_target=old_target)
    assert not result["applied"]
    assert ("query", "query") in result["required_changes"]
    raw["changes"] = [change("query", "query")]
    correct(raw)
    assert repair.assess(PUBLIC, parent(), raw, parent_target=old_target)["applied"]


@pytest.mark.parametrize("alignment", ["narrower", "broader", "ambiguous"])
def test_misaligned_target_withholds_decision_but_keeps_executable_diagnostic(alignment):
    raw = proposal()
    raw["target"]["alignment"] = alignment
    raw["prior_disposition"] = "unresolved"
    result = repair.assess(PUBLIC, parent(), raw)
    assert result["disposition"] == "NEEDS_TARGET_REVIEW"
    assert result["answer"] == "abstain" and result["after"]["answer"] == "yes"
    assert result["parent_preserved"]


def alternative(query):
    return {
        "meaning": "An alternative reading of the same question.",
        "mode": "eligibility",
        "query": query,
        "unresolved": True,
        "evidence": [cite("question")],
    }


def test_unresolved_competing_reading_does_not_pass_as_a_prose_warning():
    raw = proposal()
    raw["target"]["alternatives"] = [alternative(neg(ref("can_book")))]
    raw["prior_disposition"] = "unresolved"
    result = repair.assess(PUBLIC, parent(), raw)
    assert result["disposition"] == "NEEDS_TARGET_REVIEW" and result["answer"] == "abstain"
    assert result["target_alternatives"][0]["diagnostic"]["answer"] == "no"


def test_alternative_targets_are_not_assumed_mutually_exclusive():
    raw = proposal()
    raw["target"]["alternatives"] = [alternative(both(ref("can_book"), ref("member")))]
    result = repair.assess(PUBLIC, parent(), raw)
    assert result["applied"] and result["answer"] == "yes"
    assert result["target_alternatives"][0]["diagnostic"]["answer"] == "yes"


@pytest.mark.parametrize("role", ["derived", "decision"])
def test_output_cannot_be_smuggled_in_as_a_fact(role):
    raw = proposal()
    raw["formula"]["declarations"][0]["role"] = role
    result = repair.assess(PUBLIC, parent(), raw)
    assert not result["applied"]
    assert "primitive facts" in result["errors"][0]


def test_new_disconnected_observation_is_rejected():
    raw = proposal()
    raw["formula"]["declarations"].append(
        {
            "symbol_id": "clear_sky",
            "sort": "Bool",
            "role": "fact",
            "description": "The sky is clear.",
        }
    )
    raw["formula"]["premise"]["args"].append(ref("clear_sky"))
    raw["observations"].append(fact(ref("clear_sky"), "scenario", "The sky is clear."))
    result = repair.assess(PUBLIC, parent(), raw)
    assert not result["applied"] and "live query" in result["errors"][0]


def test_existing_off_component_fact_is_not_automatically_dropped():
    old = parent()
    old["declarations"].append(
        {
            "symbol_id": "clear_sky",
            "sort": "Bool",
            "role": "fact",
            "description": "The sky is clear.",
        }
    )
    old["premise"]["args"].append(ref("clear_sky"))
    raw = proposal(old)
    raw["observations"].append(fact(ref("clear_sky"), "scenario", "The sky is clear."))
    assert repair.assess(PUBLIC, old, raw)["applied"]


def test_logically_equivalent_fact_encoding_does_not_trigger_false_loss():
    raw = proposal()
    equal = {"op": "eq", "left": ref("current"), "right": {"op": "bool", "bool_value": True}}
    raw["formula"]["premise"] = both(ref("member"), equal)
    raw["observations"][1]["assertion"] = equal
    assert repair.assess(PUBLIC, parent(), raw)["applied"]


def test_ledger_cannot_omit_a_hidden_premise():
    raw = proposal()
    raw["observations"] = raw["observations"][:1]
    result = repair.assess(PUBLIC, parent(), raw)
    assert not result["applied"] and "complete premise" in result["errors"][0]


def test_exact_question_citation_is_blocking_after_execution():
    raw = proposal()
    raw["observations"][1]["evidence"][0]["quote"] = "invented quotation"
    result = repair.assess(PUBLIC, parent(), raw)
    assert result["after"]["answer"] == "yes"
    assert not result["applied"] and "citation" in result["errors"][0]


def test_global_inconsistency_cannot_promote_a_local_component_answer():
    raw = proposal()
    raw["formula"]["declarations"].append(
        {"symbol_id": "x", "sort": "Bool", "role": "fact", "description": "An unrelated fact."}
    )
    for rid, assertion in [("x_true", ref("x")), ("x_false", neg(ref("x")))]:
        raw["formula"]["rules"].append(
            {"rule_id": rid, "assertion": assertion, "evidence": [cite("policy_text", typed=False)]}
        )
    result = repair.assess(PUBLIC, parent(), raw)
    assert result["after"]["finding"] == "INCONSISTENT" and not result["applied"]
    assert "global premises" in result["errors"][0]


def test_removing_rule_without_delta_cannot_replace_a_parent():
    raw = proposal()
    raw["formula"]["rules"] = []
    result = repair.assess(PUBLIC, parent(), raw)
    assert not result["applied"] and ("rule", "booking") in result["required_changes"]


def test_renaming_a_symbol_meaning_is_not_a_retain():
    raw = proposal()
    raw["formula"]["declarations"][2]["description"] = (
        "Booking is recommended, not legally permitted."
    )
    result = repair.assess(PUBLIC, parent(), raw)
    assert not result["applied"] and ("query", "query") in result["required_changes"]


def test_unknown_is_not_an_equivalence_proof(monkeypatch):
    monkeypatch.setattr(repair, "_logical_check", lambda *a, **k: "unknown")
    result = repair.assess(PUBLIC, parent(), proposal())
    assert not result["applied"] and "complete premise" in result["errors"][0]


def test_unknown_query_does_not_activate_a_corrected_child(monkeypatch):
    original = repair.probe
    calls = 0

    def probe(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return original(*args, **kwargs)
        return {
            "status": "ABSTAIN",
            "answer": "abstain",
            "finding": "UNKNOWN",
            "joint": {"status": "sat"},
            "yes": {"status": "unknown"},
            "no": {"status": "unknown"},
        }

    raw = proposal()
    correct(raw, "unresolved")
    monkeypatch.setattr(repair, "probe", probe)
    result = repair.assess(PUBLIC, parent(), raw)
    assert result["disposition"] == "NEEDS_SOLVER_REVIEW"
    assert not result["applied"] and result["parent_preserved"]


def test_policy_instruction_cannot_be_used_as_a_scenario_fact():
    raw = proposal()
    raw["observations"][0]["evidence"] = [cite("policy_text")]
    result = repair.assess(PUBLIC, parent(), raw)
    assert not result["applied"] and "allowed inputs" in result["errors"][0]


def test_malformed_alternative_is_not_silently_ignored_as_resolved():
    raw = proposal()
    reading = alternative(ref("undeclared"))
    reading["unresolved"] = False
    raw["target"]["alternatives"] = [reading]
    result = repair.assess(PUBLIC, parent(), raw)
    assert not result["applied"] and "alternative reading is not executable" in result["errors"][0]


def test_explicit_withdrawal_keeps_parent_record():
    raw = proposal()
    correct(raw, "withdrawn")
    raw["action"] = "withdraw"
    result = repair.assess(PUBLIC, parent(), raw)
    assert result["disposition"] == "WITHDRAWN" and result["answer"] == "abstain"
    assert result["parent_preserved"] and result["parent"] == repair._formula(parent())


def job(tmp_path):
    public, old, out = tmp_path / "public.json", tmp_path / "parent.json", tmp_path / "job"
    public.write_text(json.dumps(PUBLIC))
    old.write_text(json.dumps(parent()))
    repair.prepare(public, old, out)
    request = json.loads((out / "request.json").read_bytes())
    response = {
        "request_sha256": request["request_sha256"],
        "provider": "synthetic",
        "model": "synthetic",
        "settings": "no model calls",
        "response": proposal(),
    }
    (out / "response.json").write_text(json.dumps(response))
    return out


def test_first_capture_and_idempotent_completion_do_not_rerun_solver(tmp_path, monkeypatch):
    out = job(tmp_path)
    original = (out / "response.json").read_bytes()
    result = repair.collect(out)
    assert result["applied"]
    assert (out / "captured-response.json").read_bytes() == original
    monkeypatch.setattr(repair, "assess", lambda *a, **k: pytest.fail("sealed collection reran"))
    assert repair.collect(out) == result
    (out / "response.json").write_bytes(original + b" ")
    with pytest.raises(ValueError, match="immutable file differs"):
        repair.collect(out)


def test_duplicate_json_and_later_transport_correction_are_not_retries(tmp_path):
    out = job(tmp_path)
    (out / "response.json").write_bytes(b'{"response":{},"response":{}}')
    result = repair.collect(out)
    assert result["disposition"] == "TRANSPORT_REJECTED"
    assert (out / "captured-response.json").read_bytes() == b'{"response":{},"response":{}}'
    (out / "response.json").write_bytes(b'{"response":{}}')
    with pytest.raises(ValueError):
        repair.collect(out)


def test_result_or_registration_tampering_is_detected(tmp_path):
    out = job(tmp_path)
    repair.collect(out)
    (out / "result.json").write_text("{}")
    with pytest.raises(ValueError, match="completed result"):
        repair.collect(out)


@pytest.mark.parametrize(
    "name",
    [
        "request.json",
        "response.json",
        "registration.json",
        "captured-response.json",
        "result.json",
        "done.json",
        "collection-start.json",
    ],
)
def test_artifact_symlinks_never_write_through_to_an_executable(tmp_path, name):
    out = job(tmp_path)
    sentinel = tmp_path / "interpreter-sentinel"
    sentinel.write_bytes(b"unchanged interpreter sentinel")
    before = sentinel.read_bytes(), stat.S_IMODE(sentinel.stat().st_mode)
    path = out / name
    if path.exists():
        path.unlink()
    path.symlink_to(sentinel)
    with pytest.raises(ValueError, match="symlink"):
        repair.collect(out)
    assert (sentinel.read_bytes(), stat.S_IMODE(sentinel.stat().st_mode)) == before


def test_interrupted_collection_is_not_silently_reexecuted(tmp_path, monkeypatch):
    out = job(tmp_path)

    def fail(*args, **kwargs):
        raise RuntimeError("simulated process failure after first capture")

    monkeypatch.setattr(repair, "assess", fail)
    with pytest.raises(RuntimeError):
        repair.collect(out)
    assert not (out / "collect.lock").exists()
    with pytest.raises(ValueError, match="incomplete collection"):
        repair.collect(out)


def test_source_drift_refuses_collection_before_capturing_reply(tmp_path, monkeypatch):
    out = job(tmp_path)
    monkeypatch.setattr(repair, "source_identity", lambda: {"changed": True})
    with pytest.raises(ValueError, match="source/environment changed"):
        repair.collect(out)
    assert not (out / "captured-response.json").exists()


def test_output_path_normalization_cannot_escape_into_source_tree():
    out = repair.ROOT / "evidence" / ".." / "bench" / "not-a-data-job"
    with pytest.raises(ValueError, match="source and environment"):
        repair._safe(out)
    assert not out.exists()


def test_data_job_is_refused_inside_a_python_environment(tmp_path):
    env = tmp_path / "fake-env"
    env.mkdir()
    (env / "pyvenv.cfg").write_text("synthetic environment boundary")
    with pytest.raises(ValueError, match="outside Python environments"):
        repair._safe(env / "job")
    assert not (env / "job").exists()
