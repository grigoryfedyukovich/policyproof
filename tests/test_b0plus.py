"""B0+ structural protections: composer unit tests and Z3 fixtures.

No LLM. Composer tests feed recorded atoms into compose_envelope_from_atoms.
Fixtures run the compiler and verify_claim end-to-end.
"""
from __future__ import annotations

from _arc_source import arc_bench_source, arc_bench_tree
from app.dsl.ast import Claim, Expr, PolicyModule
from app.llm.schemas import AtomAction, AtomCondition, AtomEnvelope, AtomListEnvelope
from app.llm.services import atom_to_answer_dict
from research.b0plus.historical_composer import compose_b0_collapse
from app.policy_builder.b0plus import (
    ACTOR_MISMATCH,
    UNATTACHED_EXCEPTION_REASON,
    actor_mismatch_reason,
    apply_exception_default_to_claim,
    assumption_tag,
    label_has_swallowed_scope,
    question_actor,
    unattached_exception_reason,
    with_actor_in_action_id,
)

from app.policy_builder.relation_rules import compose_envelope_from_atoms, default_condition_id
from app.verifier.models import Finding
from app.verifier.verification import verify_claim


def cid(label: str) -> str:
    return default_condition_id(label)


def _env(atoms, source_text: str | None = None):
    return compose_envelope_from_atoms(
        atoms, proposal_id="p", document_id="d", span_id="s", source_text=source_text,
    )


def _module(env) -> PolicyModule:
    return PolicyModule(module_id="b0plus", declarations=env["declarations"], rules=env["rules"])


def _claim(premise: Expr, conclusion: Expr) -> Claim:
    return Claim(claim_id="c", premise=premise, conclusion=conclusion, source_text="fixture")


def _verify(module: PolicyModule, premise: Expr, conclusion: Expr, mode: str = "classical"):
    claim = _claim(premise, conclusion)
    claim, assumed = apply_exception_default_to_claim(claim, module, mode)
    return verify_claim(claim=claim, module=module), assumed


def test_applicant_action_id_stays_byte_identical() -> None:
    assert with_actor_in_action_id("may_claim", "applicant") == "may_claim"


def test_non_applicant_action_id_inserts_actor_token() -> None:
    assert with_actor_in_action_id("may_hand_over_management", "court") == (
        "may_court_hand_over_management"
    )


def test_p2_conjunction_emits_one_and_rule() -> None:
    env = _env([{
        "conditions": [
            {"label": "over 18", "polarity": "positive"},
            {"label": "UK resident", "polarity": "positive"},
        ],
        "condition_logic": "all",
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
    }])
    assert len(env["rules"]) == 1
    ant = env["rules"][0]["source_condition"]
    assert ant["op"] == "and"
    assert {a["symbol_id"] for a in ant["args"]} == {cid("over 18"), cid("UK resident")}
    assert env["rules"][0]["guard"] == {"op": "bool", "bool_value": True}


def test_p2_any_emits_one_or_rule() -> None:
    env = _env([{
        "conditions": [
            {"label": "over 18", "polarity": "positive"},
            {"label": "UK resident", "polarity": "positive"},
        ],
        "condition_logic": "any",
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
    }])
    assert len(env["rules"]) == 1
    ant = env["rules"][0]["source_condition"]
    assert ant["op"] == "or"
    assert {a["symbol_id"] for a in ant["args"]} == {cid("over 18"), cid("UK resident")}


def test_question_actor_defaults_to_applicant() -> None:
    assert question_actor("can I hand over management?") == "applicant"
    assert question_actor("Am I entitled to claim?") == "applicant"


def test_question_actor_reads_subject_position_role() -> None:
    assert question_actor("can the Court hand over management?") == "court"
    assert question_actor("May my employer refuse the request?") == "employer"
    assert question_actor("Is the agency allowed to disclose the file?") == "agency"
    assert question_actor("Are employers required to keep records?") == "employer"
    assert question_actor("Can the local authority inspect the premises?") == "authority"
    assert question_actor("Do agencies have to register?") == "agency"


def test_question_actor_ignores_role_mentioned_in_a_condition() -> None:
    assert question_actor(
        "can I apply if the court has issued an order?"
    ) == "applicant"
    assert question_actor(
        "May I claim after my employer confirms employment?"
    ) == "applicant"


def test_other_actor_label_must_be_question_subject() -> None:
    env = _env([{
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {
            "label": "collect gambling duty",
            "modality": "must",
            "actor": "other",
            "actor_label": "gambling operator",
        },
        "relation": "enables",
    }])
    module = _module(env)
    conclusion = Expr.ref("must_gambling_operator_collect_gambling_duty")
    assert actor_mismatch_reason(
        question_text="Does the gambling operator collect gambling duty?",
        conclusion_expr=conclusion, module=module,
    ) is None
    mismatch = actor_mismatch_reason(
        question_text="Do I collect gambling duty?",
        conclusion_expr=conclusion, module=module,
    )
    assert mismatch and ACTOR_MISMATCH in mismatch


def test_semantic_hash_normalizes_redundant_actor_metadata() -> None:
    from app.dsl.ast import PolicyModule
    from app.dsl.hashes import module_semantic_hash

    env = _env([{
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {
            "label": "hand over management",
            "modality": "may",
            "actor": "court",
            "exclusive": True,
        },
        "relation": "enables",
    }])
    module = PolicyModule(module_id="h", declarations=env["declarations"], rules=env["rules"])
    stripped = []
    for decl in env["declarations"]:
        item = dict(decl)
        item.pop("actor", None)
        item.pop("actor_label", None)
        item.pop("exclusive", None)
        stripped.append(item)
    other = PolicyModule(module_id="h", declarations=stripped, rules=env["rules"])
    # may_court_* already carries the same effective actor, so redundant actor
    # metadata and diagnostic-only exclusive do not perturb the hash.
    assert module_semantic_hash(module) == module_semantic_hash(other)


def test_semantic_hash_changes_when_actor_matching_semantics_change() -> None:
    from app.dsl.ast import PolicyModule
    from app.dsl.hashes import module_semantic_hash

    env = _env([{
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
    }])
    module = PolicyModule(module_id="h", declarations=env["declarations"], rules=env["rules"])
    changed = []
    for decl in module.declarations:
        if getattr(decl, "symbol_id", "") == "may_claim":
            changed.append(decl.model_copy(update={"actor": "court"}))
        else:
            changed.append(decl)
    other = module.model_copy(update={"declarations": tuple(changed)})
    assert module_semantic_hash(module) != module_semantic_hash(other)


def test_coerce_preserves_b0plus_fields() -> None:
    from app.llm.schemas import AtomEnvelope
    from app.llm.services import _coerce_single_atom_dict

    raw = {
        "condition": {"label": "over 18", "polarity": "positive", "actor": "applicant"},
        "conditions": [{"label": "UK resident", "polarity": "positive"}],
        "condition_logic": "all",
        "action": {
            "label": "claim", "modality": "may",
            "actor": "court", "exclusive": True,
        },
        "relation": "enables",
        "exceptions": [{"label": "C", "polarity": "positive"}],
        "source_quote": "Only the Court can claim unless C.",
    }
    fixed = _coerce_single_atom_dict(raw)
    assert fixed["action"]["actor"] == "court"
    assert fixed["action"]["exclusive"] is True
    assert fixed["condition_logic"] == "all"
    assert fixed["source_quote"].startswith("Only the Court")
    AtomEnvelope.model_validate(fixed)


def test_coerce_preserves_unknown_actor_as_other_label() -> None:
    from app.llm.services import _coerce_single_atom_dict

    fixed = _coerce_single_atom_dict({
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {"label": "pay duty", "modality": "must", "actor": "customer"},
        "relation": "enables",
    })
    assert fixed["action"]["actor"] == "other"
    assert fixed["action"]["actor_label"] == "customer"


def test_coerce_rejects_ambiguous_top_level_actor() -> None:
    from app.llm.services import _coerce_single_atom_dict

    fixed = _coerce_single_atom_dict({
        "condition": {"label": "approval received", "polarity": "positive"},
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
        "actor": "employer",
    })
    assert fixed["unsupported"] is not None
    assert "ambiguous between condition and action" in fixed["unsupported"]["reason"]


def test_coerce_normalizes_actors_inside_conditions_and_exceptions() -> None:
    from app.llm.services import _coerce_single_atom_dict

    fixed = _coerce_single_atom_dict({
        "conditions": [{"label": "operator licensed", "actor": "operator"}],
        "action": {"label": "enter", "modality": "may"},
        "relation": "enables",
        "exceptions": [{"label": "HMRC objects", "actor": "HMRC"}],
    })
    assert fixed["conditions"][0]["actor"] == "other"
    assert fixed["conditions"][0]["actor_label"] == "operator"
    assert fixed["exceptions"][0]["actor"] == "other"
    assert fixed["exceptions"][0]["actor_label"] == "HMRC"


def test_exception_default_cli_flag_defaults_classical() -> None:
    from pathlib import Path

    src = arc_bench_source(Path(__file__).resolve().parents[1] / "bench" / "arc_bench.py")
    assert "--exception-default" in src
    assert 'choices=("classical", "normal-case")' in src
    assert 'default="classical"' in src


def test_car_prompt_teaches_b0plus_fields() -> None:
    from app.llm.services import CAR_LIST_PROMPT, CAR_LIST_REPAIR_PROMPT

    for text in (CAR_LIST_PROMPT, CAR_LIST_REPAIR_PROMPT):
        assert "condition_logic" in text
        assert "Never split a conjunction across atoms" in text or "conditions list" in text
        assert "overrides" in text
        assert "source_quote" in text
        assert "actor" in text


def test_p2_legacy_single_condition_still_composes() -> None:
    env = _env([{
        "condition": {"label": "over 18", "polarity": "positive"},
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
    }])
    assert len(env["rules"]) == 1
    ant = env["rules"][0]["source_condition"]
    assert ant == {"op": "ref", "symbol_id": cid("over 18")}


def test_p3_overrides_attaches_exception_instead_of_alternative_rule() -> None:
    env = _env([
        {
            "condition": {"label": "B", "polarity": "positive"},
            "action": {"label": "claim", "modality": "may"},
            "relation": "enables",
        },
        {
            "condition": {"label": "C", "polarity": "positive"},
            "relation": "exception",
            "overrides": 0,
        },
    ])
    assert len(env["rules"]) == 1
    exceptions = env["rules"][0]["exceptions"]
    assert exceptions == [{"op": "ref", "symbol_id": cid("C")}]
    assert all(UNATTACHED_EXCEPTION_REASON not in f.get("reason", "") for f in env["unsupported_fragments"])


def test_p3_inline_exceptions_field() -> None:
    env = _env([{
        "condition": {"label": "B", "polarity": "positive"},
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
        "exceptions": [{"label": "C", "polarity": "positive"}],
    }])
    assert env["rules"][0]["exceptions"] == [{"op": "ref", "symbol_id": cid("C")}]


def test_p3_unattached_exception_taints_and_does_not_emit_rule() -> None:
    env = _env([{
        "condition": {"label": "C", "polarity": "positive"},
        "action": {"label": "claim", "modality": "may"},
        "relation": "exception",
        "source_quote": "You cannot claim if C.",
    }])
    assert env["rules"] == []
    reasons = [f["reason"] for f in env["unsupported_fragments"]]
    assert any(UNATTACHED_EXCEPTION_REASON in r and "taints" in r for r in reasons)
    reason = unattached_exception_reason(
        conclusion_expr=Expr.ref("may_claim"),
        unsupported=env["unsupported_fragments"],
    )
    assert reason and reason.startswith("unattached_exception")


def test_p4_source_quote_resolves_offsets() -> None:
    source = "You can claim if you are over 18."
    env = _env([{
        "condition": {"label": "over 18", "polarity": "positive"},
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
        "source_quote": "You can claim if you are over 18.",
    }], source_text=source)
    prov = env["rules"][0]["provenance"][0]
    assert prov["start"] == 0
    assert source[prov["start"]:prov["end"]] == source
    assert env["rules"][0]["source_quote"] == source


def test_p4_unresolved_quote_is_diagnostic_not_a_gate() -> None:
    env = _env([{
        "condition": {"label": "over 18", "polarity": "positive"},
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
        "source_quote": "this quote is not in the source",
    }], source_text="You can claim if you are over 18.")
    assert len(env["rules"]) == 1
    assert env["ambiguities"]
    assert env["ambiguities"][0]["blocking"] is False
    assert "provenance_unresolved" in env["ambiguities"][0]["message"]


def test_p4_whitespace_normalized_quote_does_not_fabricate_source_offsets() -> None:
    env = _env([{
        "condition": {"label": "over 18", "polarity": "positive"},
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
        "source_quote": "You can claim if you are over 18.",
    }], source_text="You  can claim if you are over 18.")
    assert len(env["rules"]) == 1
    assert env["ambiguities"]
    assert "provenance_unresolved" in env["ambiguities"][0]["message"]


def test_p5_scope_in_label_is_unsupported() -> None:
    assert label_has_swallowed_scope("claim AIA on any equipment apart from cars")
    env = _env([{
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {"label": "claim AIA on any equipment apart from cars", "modality": "may"},
        "relation": "enables",
        "source_quote": "Claim AIA on any equipment apart from cars.",
    }])
    assert env["rules"] == []
    assert env["unsupported_fragments"]
    assert "swallowed scope" in env["unsupported_fragments"][0]["reason"]


def test_p5_does_not_reject_bare_before_in_an_action_label() -> None:
    assert not label_has_swallowed_scope(
        "You normally have been vaccinated before your 18th birthday"
    )
    env = _env([{
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {
            "label": "You normally have been vaccinated before your 18th birthday",
            "modality": "must",
        },
        "relation": "enables",
        "exceptions": [{
            "expression": {"op": "fact", "label": "the vaccination was against coronavirus (COVID-19)"},
        }],
    }])
    assert env["rules"]
    ids = {d.get("symbol_id") for d in env["declarations"]}
    assert cid("the vaccination was against coronavirus (COVID-19)") in ids


def test_atom_schema_accepts_b0plus_fields() -> None:
    atom = AtomEnvelope.model_validate({
        "kind": "mixed",
        "conditions": [
            {"label": "over 18", "polarity": "positive", "actor": "applicant"},
            {"label": "UK resident", "polarity": "positive"},
        ],
        "condition_logic": "all",
        "action": {
            "label": "hand over management",
            "modality": "may",
            "actor": "court",
            "exclusive": True,
        },
        "relation": "enables",
        "exceptions": [{"label": "conflict of interest", "polarity": "positive"}],
        "source_quote": "Only the Court can hand over management.",
        "overrides": None,
    })
    dumped = atom_to_answer_dict(atom)
    assert dumped["action"]["actor"] == "court"
    assert dumped["action"]["exclusive"] is True
    assert len(dumped["conditions"]) == 2
    AtomListEnvelope.model_validate({"atoms": [atom]})


def test_atom_to_answer_dict_keeps_legacy_condition() -> None:
    atom = AtomEnvelope.model_validate({
        "condition": {"label": "over 18", "polarity": "positive"},
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
    })
    dumped = atom_to_answer_dict(atom)
    env = _env([dumped])
    assert len(env["rules"]) == 1


def test_b0_collapse_turns_conjunction_into_or_of_grants() -> None:
    atoms = [{
        "conditions": [
            {"label": "over 18", "polarity": "positive"},
            {"label": "UK resident", "polarity": "positive"},
        ],
        "condition_logic": "all",
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
    }]
    b0 = compose_b0_collapse(atoms, proposal_id="p", document_id="d", span_id="s")
    assert len(b0["rules"]) == 2
    module = _module(b0)
    one, _ = _verify(module, Expr.ref(cid("over 18")), Expr.ref("may_claim"))
    assert one.finding == Finding.VALID


# ── End-to-end Z3 fixtures (design §5 Step 3) ──────────────────────────────


def test_m1_actor_mismatch_is_not_a_committed_yes() -> None:
    env = _env([{
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {
            "label": "hand over management",
            "modality": "may",
            "actor": "court",
            "exclusive": True,
        },
        "relation": "enables",
    }])
    module = _module(env)
    conclusion = Expr.ref("may_court_hand_over_management")
    reason = actor_mismatch_reason(
        question_text="can I hand over management?",
        conclusion_expr=conclusion,
        module=module,
    )
    assert reason and ACTOR_MISMATCH in reason
    result, _ = _verify(module, Expr.boolean(True), conclusion)
    # Solver may still find VALID on the court symbol; the answer layer abstains.
    assert ACTOR_MISMATCH in reason
    _ = result


def test_m2_conjunction_one_condition_is_not_valid() -> None:
    env = _env([{
        "conditions": [
            {"label": "over 18", "polarity": "positive"},
            {"label": "UK resident", "polarity": "positive"},
        ],
        "condition_logic": "all",
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
    }])
    module = _module(env)
    over = cid("over 18")
    uk = cid("UK resident")
    result, _ = _verify(module, Expr.ref(over), Expr.ref("may_claim"))
    assert result.finding != Finding.VALID
    both, _ = _verify(
        module,
        Expr(op="and", args=(Expr.ref(over), Expr.ref(uk))),
        Expr.ref("may_claim"),
    )
    assert both.finding == Finding.VALID


def test_m3_exception_blocks_when_trigger_holds() -> None:
    env = _env([
        {
            "condition": {"label": "B", "polarity": "positive"},
            "action": {"label": "claim", "modality": "may"},
            "relation": "enables",
        },
        {
            "condition": {"label": "C", "polarity": "positive"},
            "relation": "exception",
            "overrides": 0,
        },
    ])
    module = _module(env)
    both, _ = _verify(
        module,
        Expr(op="and", args=(Expr.ref(cid("B")), Expr.ref(cid("C")))),
        Expr.ref("may_claim"),
    )
    assert both.finding != Finding.VALID


def test_m3_classical_vs_normal_case() -> None:
    env = _env([
        {
            "condition": {"label": "B", "polarity": "positive"},
            "action": {"label": "claim", "modality": "may"},
            "relation": "enables",
            "exceptions": [{"label": "C", "polarity": "positive"}],
        },
    ])
    module = _module(env)
    classical, assumed_c = _verify(module, Expr.ref(cid("B")), Expr.ref("may_claim"), "classical")
    assert assumed_c == set()
    assert classical.finding != Finding.VALID
    normal, assumed_n = _verify(module, Expr.ref(cid("B")), Expr.ref("may_claim"), "normal-case")
    assert assumed_n == {cid("C")}
    assert normal.finding == Finding.VALID
    assert "normal-case" in assumption_tag("normal-case", assumed_n)
    assert cid("C") in assumption_tag("normal-case", assumed_n)


def test_m4_scope_label_produces_no_unconditional_rule() -> None:
    env = _env([{
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {"label": "claim AIA on any equipment apart from cars", "modality": "may"},
        "relation": "enables",
    }])
    assert env["rules"] == []
    ids = {d.get("symbol_id") for d in env["declarations"]}
    assert "may_claim_aia_on_any_equipment_apart_from_cars" not in ids


def test_m3_unattached_abstains_on_queried_action() -> None:
    env = _env([{
        "condition": {"label": "late application", "polarity": "positive"},
        "action": {"label": "claim", "modality": "may"},
        "relation": "exception",
        "source_quote": "Late applications cannot claim.",
    }])
    reason = unattached_exception_reason(
        conclusion_expr=Expr.ref("may_claim"),
        unsupported=env["unsupported_fragments"],
    )
    assert reason and "unattached_exception" in reason


def test_separate_exception_conditions_preserve_all_vs_any() -> None:
    base = {
        "condition": {"label": "B", "polarity": "positive"},
        "action": {"label": "claim", "modality": "may"},
        "relation": "enables",
    }
    exception = {
        "conditions": [
            {"label": "C", "polarity": "positive"},
            {"label": "D", "polarity": "positive"},
        ],
        "relation": "exception",
        "overrides": 0,
    }
    both = _env([base, {**exception, "condition_logic": "all"}])
    either = _env([base, {**exception, "condition_logic": "any"}])
    both_trigger = both["rules"][0]["exceptions"][0]
    either_trigger = either["rules"][0]["exceptions"][0]
    assert both_trigger["op"] == "and"
    assert either_trigger["op"] == "or"
    assert {x["symbol_id"] for x in both_trigger["args"]} == {cid("C"), cid("D")}
    assert {x["symbol_id"] for x in either_trigger["args"]} == {cid("C"), cid("D")}


def test_different_named_exception_cannot_attach_to_sole_rule() -> None:
    env = _env([
        {"condition": {"label": "B"},
         "action": {"label": "claim", "modality": "may"},
         "relation": "enables"},
        {"condition": {"label": "Z"},
         "action": {"label": "appeal", "modality": "may"},
         "relation": "exception", "source_quote": "Cannot appeal when Z"},
    ])
    assert not env["rules"][0]["exceptions"]
    assert any("taints may_appeal" in x["reason"] for x in env["unsupported_fragments"])
    assert unattached_exception_reason(
        conclusion_expr=Expr.ref("may_appeal"), unsupported=env["unsupported_fragments"]
    )
    assert unattached_exception_reason(
        conclusion_expr=Expr.ref("may_claim"), unsupported=env["unsupported_fragments"]
    ) is None


def test_question_actor_interrogative_prefix_keeps_subject() -> None:
    assert question_actor("How can the court review the application?") == "court"
    assert question_actor("What can the employer refuse?") == "employer"
    assert question_actor("When can an employer issue a notice?") == "employer"
    assert question_actor("Where may local authorities inspect property?") == "authority"
    assert question_actor("Can I appeal?") == "applicant"
