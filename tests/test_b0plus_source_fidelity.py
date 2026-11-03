"""Independent synthetic soundness checks; no corpus IDs or answer labels."""
from __future__ import annotations

import pytest
from app.dsl.ast import Expr, PolicyModule
from app.dsl.hashes import module_semantic_hash
from app.llm.schemas import AtomEnvelope
from app.llm.services import _coerce_single_atom_dict, atom_to_answer_dict
from app.policy_builder.b0plus import actor_mismatch_reason, question_actor
from app.policy_builder.relation_rules import compose_envelope_from_atoms


def compose(atoms, source=None):
    return compose_envelope_from_atoms(
        atoms, proposal_id="p", document_id="doc", span_id="source", source_text=source,
    )


def norm(label="file a return", modality="must", **extra):
    return {"condition": {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": label, "modality": modality, **extra},
            "relation": "enables"}


def test_heading_is_a_guard_and_source_provenance_is_exact():
    source = "Registered after the reference date\nYou must file two returns."
    atom = norm("file two returns")
    atom.update(source_quote="You must file two returns.",
                scope_quote="Registered after the reference date",
                scope_id="tax-late-registration",
                scope_conditions=[{"label": "registered after reference date"}])
    env = compose([atom], source)
    assert not env["unsupported_fragments"]
    rule = env["rules"][0]
    assert rule["guard"]["op"] == "and"
    assert "has_registered_after_reference_date" in str(rule["guard"])
    assert rule["provenance"][0]["start"] == 0
    assert rule["provenance"][0]["end"] == len("Registered after the reference date")
    assert source[rule["provenance"][1]["start"]:rule["provenance"][1]["end"]] == atom["source_quote"]


def test_heading_cannot_be_borrowed_from_later_unrelated_section():
    source = "You must file two returns.\nRegistered after the reference date"
    atom = norm("file two returns")
    atom.update(source_quote="You must file two returns.",
                scope_quote="Registered after the reference date",
                scope_conditions=[{"label": "registered after reference date"}])
    env = compose([atom], source)
    assert env["rules"] == []
    assert any("inherited scope" in f["reason"] for f in env["unsupported_fragments"])


def test_missing_heading_evidence_fails_closed():
    atom = norm()
    atom["scope_conditions"] = [{"label": "registered after reference date"}]
    env = compose([atom], "A governing condition is somewhere else.")
    assert env["rules"] == []
    assert env["unsupported_fragments"]


def test_tentative_grant_does_not_prove_unconditional_permission():
    atom = norm("claim leave", "may")
    atom["source_quote"] = "You may be able to claim leave."
    env = compose([atom], atom["source_quote"])
    assert not env["rules"]
    assert any("tentative" in f["reason"] for f in env["unsupported_fragments"])
    definite = norm("claim leave", "may")
    definite["source_quote"] = "You may claim leave."
    assert len(compose([definite], definite["source_quote"])["rules"]) == 1


def test_subordinate_conditional_inability_cannot_create_ban():
    atom = norm("apply online", "must_not")
    atom["source_quote"] = "If you cannot apply online, contact the provider."
    env = compose([atom], atom["source_quote"])
    assert env["rules"] == []
    assert any("conditional inability" in f["reason"] for f in env["unsupported_fragments"])
    explicit = norm("apply online", "must_not")
    explicit["source_quote"] = "You must not apply online."
    assert len(compose([explicit], explicit["source_quote"])["rules"]) == 1


def test_role_binding_changes_action_identity_and_semantic_hash():
    a = norm("nominate", "may", actor="other", actor_label="friend",
             patient_label="applicant")
    b = norm("nominate", "may", actor="other", actor_label="friend",
             patient_label="friend")
    ea, eb = compose([a]), compose([b])
    ma = PolicyModule(module_id="a", declarations=ea["declarations"], rules=ea["rules"])
    mb = PolicyModule(module_id="b", declarations=eb["declarations"], rules=eb["rules"])
    assert ma.rules[0].source_outcome.symbol_id != mb.rules[0].source_outcome.symbol_id
    assert module_semantic_hash(ma) != module_semantic_hash(mb)
    assert {d.patient_label for d in ma.declarations if getattr(d, "modality", None)} == {"applicant"}


def test_causative_question_checks_friend_as_agent_and_applicant_as_patient():
    question = "Can I get my friend to nominate me?"
    assert question_actor(question) == "other"
    good = compose([norm("nominate", "may", actor="other", actor_label="friend",
                         patient_label="applicant")])
    bad = compose([norm("nominate", "may", actor="other", actor_label="friend",
                        patient_label="someone")])
    for env, expect_mismatch in ((good, False), (bad, True)):
        module = PolicyModule(module_id="p", declarations=env["declarations"], rules=env["rules"])
        reason = actor_mismatch_reason(
            question_text=question,
            conclusion_expr=module.rules[0].source_outcome,
            module=module,
        )
        assert bool(reason) == expect_mismatch, reason


def test_new_fields_survive_schema_coercion():
    raw = norm("nominate", "may", actor="other", actor_label="friend",
               patient_label="applicant", beneficiary_label="applicant")
    raw.update(source_quote="A friend can nominate the applicant.",
               scope_quote="Eligible nominees",
               scope_conditions=[{"label": "nominee meets criteria"}])
    typed = AtomEnvelope.model_validate(_coerce_single_atom_dict(raw))
    converted = atom_to_answer_dict(typed)
    assert converted["action"]["patient_label"] == "applicant"
    assert converted["scope_conditions"][0]["label"] == "nominee meets criteria"


def test_temporal_event_identity_does_not_merge_unrelated_facts():
    # Facts are propositionally distinct; there is no inferred temporal bridge.
    from app.policy_builder.relation_rules import default_condition_id
    d = default_condition_id("decision made eighteen months ago")
    m = default_condition_id("misconduct occurred eighteen months ago")
    assert d != m
    env = compose([{
        "condition": {"label": "misconduct occurred eighteen months ago"},
        "action": {"label": "complain about misconduct", "modality": "must_not"},
        "relation": "enables",
    }])
    ant = env["rules"][0]["source_condition"]
    assert ant["symbol_id"] == m
    assert d not in str(ant)


def test_scoped_obligation_solver_fixture():
    pytest.importorskip("z3")
    from app.dsl.ast import Claim
    from app.verifier.models import Finding
    from app.verifier.verification import verify_claim

    source = "Registered after reference date.\nYou must file two returns."
    atom = norm("file two returns")
    atom.update(scope_conditions=[{"label": "registered after reference date"}],
                scope_quote="Registered after reference date.",
                source_quote="You must file two returns.")
    env = compose([atom], source)
    module = PolicyModule(module_id="m", declarations=env["declarations"], rules=env["rules"])
    target = module.rules[0].source_outcome
    other_fact = Expr.ref("has_trading_after_reference_date")
    # Need a declared but unrelated scenario fact; make it a vocabulary-only atom.
    env2 = compose([atom, {"condition": {"label": "trading after reference date"}}], source)
    module = PolicyModule(module_id="m", declarations=env2["declarations"], rules=env2["rules"])
    result = verify_claim(claim=Claim(claim_id="c", premise=other_fact, conclusion=target,
                                      source_text="Trading after the reference date."), module=module)
    assert result.finding != Finding.VALID
    result2 = verify_claim(claim=Claim(claim_id="d", premise=Expr.ref("has_registered_after_reference_date"),
                                       conclusion=target,
                                       source_text="Registered after the reference date."), module=module)
    assert result2.finding == Finding.VALID


def test_exception_inherited_scope_is_part_of_exception_trigger():
    source = "In the research department:\nYou may request access.\nUnless a fire alarm is active."
    grant = norm("request access", "may")
    grant["source_quote"] = "You may request access."
    ex = {
        "condition": {"label": "fire alarm active"},
        "action": {"label": "request access", "modality": "may"},
        "relation": "exception",
        "scope_conditions": [{"label": "in research department"}],
        "scope_quote": "In the research department:",
        "source_quote": "Unless a fire alarm is active.",
    }
    env = compose([grant, ex], source)
    assert not env["unsupported_fragments"]
    expr = env["rules"][0]["exceptions"][0]
    assert expr["op"] == "and"
    assert "has_fire_alarm_active" in str(expr)
    assert "has_in_research_department" in str(expr)


def test_exception_scope_missing_verbatim_evidence_fails_closed():
    grant = norm("request access", "may")
    ex = {
        "condition": {"label": "fire alarm active"},
        "action": {"label": "request access", "modality": "may"},
        "relation": "exception",
        "scope_conditions": [{"label": "some unmentioned condition"}],
        "source_quote": "Unless fire alarm",
    }
    env = compose([grant, ex])
    assert env["rules"][0]["exceptions"] == []
    assert any("inherited scope" in f["reason"] for f in env["unsupported_fragments"])


def test_small_cohort_copies_documents_and_keeps_requested_order(tmp_path):
    import json

    from bench.b0plus_make_cohort import make_cohort
    base = tmp_path / "source"
    base.mkdir()
    (base / "dev.json").write_text(json.dumps([
        {"id": "dev-10", "question": "A?"},
        {"id": "dev-11", "question": "B?"},
    ]))
    (base / "documents.json").write_text("{}")
    out = tmp_path / "cohort"
    make_cohort(base=base, output=out, split="dev", items=["dev-11"])
    assert json.loads((out / "dev.json").read_text())[0]["id"] == "dev-11"
    assert (out / "documents.json").read_text() == "{}"
    with pytest.raises(FileExistsError):
        make_cohort(base=base, output=out, split="dev", items=["dev-10"])


def test_usually_cannot_is_not_an_absolute_prohibition():
    atom = norm("make a complaint", "must_not")
    atom["source_quote"] = "You usually cannot make a complaint after twelve months."
    env = compose([atom], atom["source_quote"])
    assert env["rules"] == []
    assert any("qualified" in f["reason"] for f in env["unsupported_fragments"])
