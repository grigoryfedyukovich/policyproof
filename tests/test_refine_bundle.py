"""Tests for the --refine-bundle feature in bench/arc_bench.py.

--refine-bundle DIR does everything --consume-bundle DIR does, then uses
verifier evidence to localize refinement. SAT countermodels produce
refine_car targets; UNSAT cores produce core_check targets. If Phase 3 yields
no policy-rule target, only scenario/question phases that already carry
translation diagnostics receive direct refinement packs. Necessity/fragmentation
diagnostics remain advisory.

Covers the two pure functions (identify_refine_targets, build_refine_car_prompt)
and the file-writing function (write_refine_bundle) directly; the CLI
dispatch (--refine-bundle wired through _resolve_frontier_bundle_args and
main()) is exercised only by the argument-resolution test below, matching
how emit/advance/consume's own CLI dispatch is (not) end-to-end tested
elsewhere in this suite -- only their pure sub-functions are.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location(
        "arc_bench", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


# ---------------------------------------------------------------------------
# identify_refine_targets
# ---------------------------------------------------------------------------


def test_identify_refine_targets_empty_when_nothing_flagged(arc) -> None:
    assert arc.identify_refine_targets() == []


def test_identify_refine_targets_from_suspect_rule_ids(arc) -> None:
    targets = arc.identify_refine_targets(
        suspect_rule_ids=("r1",),
        suspect_rule_reasons={"r1": "guard evaluated FALSE in the SAT model"},
    )
    assert len(targets) == 1
    assert targets[0]["rule_id"] == "r1"
    assert "SAT counterexample" in targets[0]["reason"]
    assert "guard evaluated FALSE" in targets[0]["reason"]


def test_identify_refine_targets_deduplicates_suspect_rule_ids(arc) -> None:
    targets = arc.identify_refine_targets(
        suspect_rule_ids=("r-broken", "r-broken"),
        suspect_rule_reasons={
            "r-broken": "premise/antecedent evaluated FALSE in the SAT model"
        },
    )
    assert [t["rule_id"] for t in targets] == ["r-broken"]
    assert "SAT counterexample" in targets[0]["reason"]
    assert "premise/antecedent evaluated FALSE" in targets[0]["reason"]


# ---------------------------------------------------------------------------
# build_refine_car_prompt
# ---------------------------------------------------------------------------


def test_refine_car_prompt_names_the_contract(arc) -> None:
    prompt = arc.build_refine_car_prompt()
    assert "policy_text" in prompt
    assert "existing_atoms" in prompt
    assert "refine_targets" in prompt
    assert "rule_id" in prompt
    assert "leave every other atom" in prompt.lower() or "leave every  other atom" in prompt.lower() or "leave every" in prompt.lower()
    assert "atoms" in prompt


# ---------------------------------------------------------------------------
# write_refine_bundle / maybe_write_refine_bundle -- file writing
# ---------------------------------------------------------------------------


def _seed_bundle_dir(tmp_path: Path) -> Path:
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    manifest = {
        "protocol": "conditionalqa-frontier-phased-v1",
        "proposal_id": "prop-1",
        "phases": {},
    }
    (bundle_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    atoms_payload = {
        "atoms": [
            {
                "condition": {"label": "is a UK resident", "polarity": "positive", "symbol_id": None, "group": None},
                "action": {"label": "vote", "modality": "may", "symbol_id": None, "group": None},
                "relation": "enables",
                "unsupported": None,
            }
        ]
    }
    (bundle_dir / "formalize_car.json").write_text(json.dumps(atoms_payload), encoding="utf-8")
    return bundle_dir


def test_write_refine_bundle_writes_prompt_json_and_zip(arc, tmp_path) -> None:
    bundle_dir = _seed_bundle_dir(tmp_path)
    existing = json.loads((bundle_dir / "formalize_car.json").read_text(encoding="utf-8"))
    pack = arc.write_refine_bundle(
        bundle_dir,
        existing_atoms_payload=existing,
        targets=[{"rule_id": "r1", "reason": "test reason"}],
        proposal_id="prop-1",
        policy_text="A UK resident may vote in local elections.",
    )
    assert (bundle_dir / "refine_car.prompt.txt").exists()
    assert (bundle_dir / "refine_car.json").exists()
    zip_path = Path(pack["zip"])
    assert zip_path.exists()

    prompt_text = (bundle_dir / "refine_car.prompt.txt").read_text(encoding="utf-8")
    assert "is a UK resident" in prompt_text  # existing atoms are carried through
    assert "A UK resident may vote in local elections." in prompt_text
    assert "r1" in prompt_text
    assert "test reason" in prompt_text

    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "refine_car" in manifest["phases"]


def test_maybe_write_refine_bundle_is_a_no_op_when_nothing_flagged(arc, tmp_path, capsys) -> None:
    bundle_dir = _seed_bundle_dir(tmp_path)
    result = arc.maybe_write_refine_bundle(
        bundle_dir,
        proposal_id="prop-1",
    )
    assert result is None
    assert not (bundle_dir / "refine_car.prompt.txt").exists()
    captured = capsys.readouterr()
    assert "nothing to refine" in captured.out.lower()


def test_maybe_write_refine_bundle_writes_pack_when_suspect_rule_flagged(arc, tmp_path) -> None:
    bundle_dir = _seed_bundle_dir(tmp_path)
    result = arc.maybe_write_refine_bundle(
        bundle_dir,
        proposal_id="prop-1",
        suspect_rule_ids=("r1",),
        suspect_rule_reasons={"r1": "guard evaluated FALSE in the SAT model"},
    )
    assert result is not None
    assert (bundle_dir / "refine_car.prompt.txt").exists()


# ---------------------------------------------------------------------------
# CLI dispatch: --refine-bundle resolves like --consume-bundle
# ---------------------------------------------------------------------------


def test_refine_bundle_flag_resolves_to_consume_action(arc, tmp_path) -> None:
    import argparse

    args = argparse.Namespace(
        emit_bundle=None, emit_phase=None, bundle_dir=None,
        advance_bundle=None, consume_bundle=None,
        refine_bundle=str(tmp_path),
    )
    action, resolved_dir = arc._resolve_frontier_bundle_args(args)
    assert action == "consume"
    assert resolved_dir == Path(tmp_path)


def test_refine_bundle_and_consume_bundle_same_dir_is_one_action(arc, tmp_path) -> None:
    import argparse

    args = argparse.Namespace(
        emit_bundle=None, emit_phase=None, bundle_dir=None,
        advance_bundle=None, consume_bundle=str(tmp_path),
        refine_bundle=str(tmp_path),
    )
    action, resolved_dir = arc._resolve_frontier_bundle_args(args)
    assert action == "consume"
    assert resolved_dir == Path(tmp_path)


# ---------------------------------------------------------------------------
# Stage 2 (--apply-refine): sequential rules-first, then scenario/question
# ---------------------------------------------------------------------------


def _seed_advanced_bundle_dir(arc, tmp_path: Path) -> dict:
    """Build a REAL bundle directory via emit_formalize_bundle +
    advance_frontier_bundle (both deterministic, no LLM calls), then
    manually fill formalize_car.json/scenario.json/question.json so it's
    consume-ready. Returns everything a test might need to drive it further.
    """
    from app.documents.normalization import normalize_document

    bundle_dir = tmp_path / "bundle"
    evidence_text = "A UK resident may vote in local elections."
    item_id = "test-item-1"
    proposal_id = "prop-1"
    document_url = "https://example.org/voting"

    arc.emit_formalize_bundle(
        bundle_dir, item_id=item_id, document_title="Voting Rules",
        document_url=document_url, evidence_text=evidence_text,
        formalize_mode="car_monolithic", proposal_id=proposal_id,
    )
    atoms_payload = {"atoms": [{
        "condition": {"label": "is a UK resident", "polarity": "positive", "symbol_id": None, "group": None},
        "action": {"label": "vote in local elections", "modality": "may", "symbol_id": None, "group": None},
        "relation": "enables", "unsupported": None,
    }]}
    (bundle_dir / "formalize_car.json").write_text(json.dumps(atoms_payload), encoding="utf-8")

    norm_doc = normalize_document(evidence_text, source_name=document_url)
    span_id = norm_doc.spans[0].span_id
    scenario_text = "Alice is a UK resident."
    question_text = "May Alice vote in local elections?"
    arc.advance_frontier_bundle(
        bundle_dir, item_id=item_id, formalize_mode="car_monolithic",
        scenario_text=scenario_text, question_text=question_text,
        proposal_id=proposal_id, document_id=norm_doc.document_id,
        span_id=span_id, norm_doc=norm_doc,
    )
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    policy_hash = manifest["policy_semantic_hash"]

    scenario_json = {
        "schema_version": "0.1", "translator_id": "arc_bench_t0",
        "policy_model_id": "monolithic", "policy_semantic_hash": policy_hash,
        "premise": {"op": "ref", "symbol_id": "is_a_uk_resident"},
        "group_instantiations": [], "ambiguities": [], "unsupported_fragments": [],
    }
    question_json = {
        "schema_version": "0.1", "translator_id": "arc_bench_t0",
        "policy_model_id": "monolithic", "policy_semantic_hash": policy_hash,
        "question_kind": "YES_NO_PERMISSION", "matched": True,
        "conclusion": {"op": "ref", "symbol_id": "may_vote_in_local_elections"},
        "ambiguities": [], "unsupported_fragments": [],
    }
    (bundle_dir / "scenario.json").write_text(json.dumps(scenario_json), encoding="utf-8")
    (bundle_dir / "question.json").write_text(json.dumps(question_json), encoding="utf-8")

    return {
        "bundle_dir": bundle_dir,
        "atoms_payload": atoms_payload,
        "item_id": item_id,
        "proposal_id": proposal_id,
        "norm_doc": norm_doc,
        "span_id": span_id,
        "scenario_text": scenario_text,
        "question_text": question_text,
    }


def _seed_refine_car_pack(arc, ctx: dict, *, targets: list[dict]) -> None:
    arc.write_refine_bundle(
        ctx["bundle_dir"],
        existing_atoms_payload=ctx["atoms_payload"],
        targets=targets,
        proposal_id=ctx["proposal_id"],
    )


def _run_apply_refine(arc, ctx: dict) -> dict:
    return arc.apply_refine_bundle(
        ctx["bundle_dir"],
        item_id=ctx["item_id"],
        formalize_mode="car_monolithic",
        scenario_text=ctx["scenario_text"],
        question_text=ctx["question_text"],
        proposal_id=ctx["proposal_id"],
        document_id=ctx["norm_doc"].document_id,
        span_id=ctx["span_id"],
        norm_doc=ctx["norm_doc"],
    )


@pytest.mark.parametrize(
    ("flag", "expected"),
    [
        ("apply_refine_car", "apply_refine_car"),
        ("apply_refine_all", "apply_refine_all"),
        ("apply_scenario_grounding", "apply_scenario_grounding"),
    ],
)
def test_split_apply_refine_flags_resolve_to_distinct_actions(arc, tmp_path, flag, expected) -> None:
    import argparse

    kwargs = dict(
        emit_bundle=None, emit_phase=None, bundle_dir=None,
        advance_bundle=None, consume_bundle=None, refine_bundle=None,
        apply_refine_car=None, apply_refine_all=None, apply_scenario_grounding=None,
    )
    kwargs[flag] = str(tmp_path)
    action, resolved_dir = arc._resolve_frontier_bundle_args(argparse.Namespace(**kwargs))
    assert action == expected
    assert resolved_dir == Path(tmp_path)


def test_split_phase_prompt_file_roundtrips_system_prompt_and_payload(arc, tmp_path) -> None:
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    arc._write_isolated_phase_pack(
        bundle_dir,
        phase="scenario",
        system_prompt="SYSTEM PROMPT TEXT HERE",
        user_payload={"scenario": "Alice is a UK resident.", "translator_id": "arc_bench_t0"},
    )
    system_prompt, payload = arc._split_phase_prompt_file(bundle_dir, "scenario")
    assert system_prompt == "SYSTEM PROMPT TEXT HERE"
    assert payload["scenario"] == "Alice is a UK resident."


def test_refine_addendum_names_the_stage_and_phase(arc) -> None:
    scenario_addendum = arc.build_refine_addendum("scenario")
    assert "Stage 2 of refine mode" in scenario_addendum
    assert "existing_scenario" in scenario_addendum
    assert "refine_scenario.json" in scenario_addendum
    question_addendum = arc.build_refine_addendum("question")
    assert "existing_question" in question_addendum
    assert "refine_question.json" in question_addendum
    assert "wrong outcome symbol" in question_addendum


def test_apply_refine_bundle_rules_unchanged_writes_stage_2(arc, tmp_path) -> None:
    """Part 2 of the workflow: if refine_car.json is identical to
    formalize_car.json, the rules were not the fix -- Stage 2 (symmetric
    refine_scenario / refine_question prompts) is written instead, and
    formalize_car.json / scenario.json / question.json are left untouched.
    """
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    _seed_refine_car_pack(arc, ctx, targets=[{"rule_id": "r-001", "reason": "test reason"}])
    (ctx["bundle_dir"] / "refine_car.json").write_text(
        json.dumps(ctx["atoms_payload"]), encoding="utf-8"
    )
    fc_before = (ctx["bundle_dir"] / "formalize_car.json").read_text(encoding="utf-8")
    scenario_before = (ctx["bundle_dir"] / "scenario.json").read_text(encoding="utf-8")

    result = _run_apply_refine(arc, ctx)

    assert result["stage"] == "scenario_question"
    assert (ctx["bundle_dir"] / "refine_scenario.prompt.txt").exists()
    assert (ctx["bundle_dir"] / "refine_question.prompt.txt").exists()
    # formalize_car.json / scenario.json must be untouched.
    assert (ctx["bundle_dir"] / "formalize_car.json").read_text(encoding="utf-8") == fc_before
    assert (ctx["bundle_dir"] / "scenario.json").read_text(encoding="utf-8") == scenario_before
    assert not (ctx["bundle_dir"] / "formalize_car.prev.json").exists()

    # The diagnostic must have propagated through to the Stage 2 prompt.
    _, scenario_refine_payload = arc._split_phase_prompt_file(ctx["bundle_dir"], "refine_scenario")
    assert scenario_refine_payload["refine_targets"] == [{"rule_id": "r-001", "reason": "test reason"}]
    assert "existing_scenario" in scenario_refine_payload
    assert scenario_refine_payload["scenario"] == "Alice is a UK resident."
    assert "question" not in scenario_refine_payload


def test_apply_refine_bundle_rules_changed_resets_scenario_question(arc, tmp_path) -> None:
    """Part 1+3 of the workflow: if refine_car.json differs from
    formalize_car.json, the rules WERE the fix -- apply them (with a
    backup), and unconditionally reset + regenerate scenario/question so
    they must be refilled against the (possibly new) vocabulary.
    """
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    _seed_refine_car_pack(arc, ctx, targets=[{"rule_id": "r-001", "reason": "test reason"}])
    new_atoms_payload = {"atoms": [{
        "condition": {"label": "is a UK resident aged 18 or over", "polarity": "positive", "symbol_id": None, "group": None},
        "action": {"label": "vote in local elections", "modality": "may", "symbol_id": None, "group": None},
        "relation": "enables", "unsupported": None,
    }]}
    (ctx["bundle_dir"] / "refine_car.json").write_text(json.dumps(new_atoms_payload), encoding="utf-8")

    result = _run_apply_refine(arc, ctx)

    assert result["stage"] == "rules_changed"
    fc_after = json.loads((ctx["bundle_dir"] / "formalize_car.json").read_text(encoding="utf-8"))
    assert fc_after["atoms"][0]["condition"]["label"] == "is a UK resident aged 18 or over"
    backup = json.loads((ctx["bundle_dir"] / "formalize_car.prev.json").read_text(encoding="utf-8"))
    assert backup["atoms"][0]["condition"]["label"] == "is a UK resident"
    # scenario/question must be reset to placeholders, unconditionally.
    scenario_after = arc._read_json_maybe_fenced(ctx["bundle_dir"] / "scenario.json")
    question_after = arc._read_json_maybe_fenced(ctx["bundle_dir"] / "question.json")
    assert scenario_after.get("_fill_me") is True
    assert question_after.get("_fill_me") is True
    # Fresh prompts must exist (re-advanced against the new module).
    assert (ctx["bundle_dir"] / "scenario.prompt.txt").exists()
    assert (ctx["bundle_dir"] / "question.prompt.txt").exists()


def test_apply_refine_bundle_requires_refine_car_filled(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    with pytest.raises(arc.BenchConfigError):
        _run_apply_refine(arc, ctx)


@pytest.mark.parametrize("phase", ["scenario", "question"])
def test_refine_addendum_is_fully_formatted_and_schema_safe(arc, phase) -> None:
    """The scenario/question envelopes are extra="forbid": the addendum must
    not instruct the model to add fields (e.g. a note), and every {phase}
    placeholder must be formatted, so refine_<phase>.json stays a drop-in
    replacement for <phase>.json.
    """
    text = arc.build_refine_addendum(phase)
    assert "{phase}" not in text
    assert "refine_note" not in text
    assert f"refine_{phase}.json" in text
    assert "UNCHANGED, byte-for-byte" in text

# ---------------------------------------------------------------------------
# Verifier-first refinement regressions from the staged dev-0 trace
# ---------------------------------------------------------------------------

DEV0_UNMATCHED_QUESTION_SNIPPET = """
Question kind   : OTHER
Matched         : False
Conclusion      : FALSE
""".strip()

DEV0_UNSUPPORTED_DURATION_SNIPPET = (
    "Within 10 days of receiving your application the court will send you "
    "a case number and a date for a meeting"
)


def test_dev0_unmatched_false_placeholder_is_diagnostic_not_pre_verifier_stop(arc) -> None:
    """Regression for the staged trace above.

    `matched=False` + literal FALSE is still a typed candidate. The answer
    layer must abstain, but refinement diagnostics are collected for the
    question instead of treating this shape as a reason to exit before Phase 3.
    """
    assert "Matched         : False" in DEV0_UNMATCHED_QUESTION_SNIPPET
    conclusion = {"op": "bool", "bool_value": False}
    assert arc._is_literal_bool(conclusion, False) is True

    diagnostics = arc.collect_phase2_refinement_diagnostics(
        question_matched=False,
        conclusion_is_false_placeholder=True,
    )
    assert set(diagnostics) == {"question"}
    reasons = " ".join(d["reason"] for d in diagnostics["question"])
    assert "matched=false" in reasons
    assert "bool-false placeholder" in reasons

    force_abstain, abstain_reasons = arc._compute_force_abstain(
        finding_already_conclusive=True,
        formalization_uncertain=False,
        scenario_unsupported=False,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=False,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    assert force_abstain is True
    # matched=false is intentionally represented by the boolean return even
    # when there is no extra human-readable reason entry.
    assert abstain_reasons == []


def test_dev0_semantic_audit_failure_targets_question_only(arc) -> None:
    diagnostics = arc.collect_phase2_refinement_diagnostics(
        audit_ok=False,
        audit_reason="deterministic_semantic_audit:no_declared_sink_for_question",
        question_matched=False,
        conclusion_is_false_placeholder=True,
    )
    assert set(diagnostics) == {"question"}
    assert any(
        "no_declared_sink_for_question" in d["reason"]
        for d in diagnostics["question"]
    )


def test_dev0_unsupported_policy_duration_does_not_imply_refine_every_phase(arc) -> None:
    """Unsupported policy prose is not itself a phase-2 translation defect.

    The real trace retained the 10-day statement as unsupported policy text.
    That alone must not cause both scenario and question to be rewritten.
    """
    assert "Within 10 days" in DEV0_UNSUPPORTED_DURATION_SNIPPET
    diagnostics = arc.collect_phase2_refinement_diagnostics()
    assert diagnostics == {}


def test_direct_question_refine_pack_is_phase_local(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    diagnostics = [{
        "source": "translation",
        "reason": "question translator returned matched=false with the protocol bool-false placeholder",
    }]
    pack = arc.write_direct_phase2_refine_bundle(
        ctx["bundle_dir"], phase="question", diagnostics=diagnostics, proposal_id="prop-1",
    )
    assert Path(pack["zip"]).exists()
    assert (ctx["bundle_dir"] / "refine_question.prompt.txt").exists()
    assert not (ctx["bundle_dir"] / "refine_scenario.prompt.txt").exists()

    _, payload = arc._split_phase_prompt_file(ctx["bundle_dir"], "refine_question")
    assert payload["refine_diagnostics"] == diagnostics
    assert "existing_question" in payload
    assert payload["question"] == "May Alice vote in local elections?"
    assert "scenario" not in payload
    assert "existing_scenario" not in payload


def test_apply_direct_question_refinement_replaces_only_question(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    diagnostics = [{"source": "translation", "reason": "matched=false"}]
    arc.write_direct_phase2_refine_bundle(
        ctx["bundle_dir"], phase="question", diagnostics=diagnostics, proposal_id="prop-1",
    )
    refined_question = json.loads(
        (ctx["bundle_dir"] / "question.json").read_text(encoding="utf-8")
    )
    refined_question["matched"] = False
    refined_question["conclusion"] = {"op": "bool", "bool_value": False}
    (ctx["bundle_dir"] / "refine_question.json").write_text(
        json.dumps(refined_question), encoding="utf-8"
    )
    scenario_before = (ctx["bundle_dir"] / "scenario.json").read_text(encoding="utf-8")

    result = _run_apply_refine(arc, ctx)

    assert result["stage"] == "phase2_changed"
    assert result["phases"] == ["question"]
    applied = json.loads((ctx["bundle_dir"] / "question.json").read_text(encoding="utf-8"))
    assert applied["matched"] is False
    assert applied["conclusion"] == {"op": "bool", "bool_value": False}
    assert (ctx["bundle_dir"] / "scenario.json").read_text(encoding="utf-8") == scenario_before
    assert (ctx["bundle_dir"] / "question.prev.json").exists()


def test_rules_unchanged_uses_stored_phase_local_diagnostics(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    _seed_refine_car_pack(arc, ctx, targets=[{"rule_id": "r-001", "reason": "SAT suspect"}])
    (ctx["bundle_dir"] / "refine_car.json").write_text(
        json.dumps(ctx["atoms_payload"]), encoding="utf-8"
    )
    arc._store_pending_phase2_refinement(
        ctx["bundle_dir"],
        {"question": [{"source": "translation", "reason": "matched=false"}]},
    )

    result = _run_apply_refine(arc, ctx)

    assert result["stage"] == "scenario_question"
    assert "question_pack" in result
    assert "scenario_pack" not in result
    assert (ctx["bundle_dir"] / "refine_question.prompt.txt").exists()
    assert not (ctx["bundle_dir"] / "refine_scenario.prompt.txt").exists()


def test_main_no_longer_exits_on_dev0_matched_false_before_phase3(arc) -> None:
    """Static regression for the exact old dev-0 early-exit message."""
    import inspect

    source = inspect.getsource(arc.main)
    assert "Question encoding produced no usable conclusion" not in source
    assert "resolve_target(" in source
    assert "if not target_resolution.verifier_eligible:" in source
    assert "PHASE 3 — Verify" in source


def test_unchanged_solver_target_advances_to_pending_unsupported_policy_before_phase2(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    _seed_refine_car_pack(
        arc,
        ctx,
        targets=[{"target_type": "rule", "rule_id": "r-001", "reason": "solver suspect"}],
    )
    # Simulate a completed review that leaves the solver-targeted atom unchanged.
    (ctx["bundle_dir"] / "refine_car.json").write_text(
        json.dumps(ctx["atoms_payload"]), encoding="utf-8"
    )
    pending_text = "A resident may receive a synthetic rebate if an eligibility condition holds."
    arc._store_pending_policy_refinement(ctx["bundle_dir"], [pending_text])
    arc._store_pending_phase2_refinement(
        ctx["bundle_dir"],
        {"question": [{"source": "translation", "reason": "matched=false"}]},
    )

    result = _run_apply_refine(arc, ctx)
    assert result["stage"] == "policy_unsupported"
    assert (ctx["bundle_dir"] / "refine_car.prompt.txt").exists()
    assert not (ctx["bundle_dir"] / "refine_question.prompt.txt").exists()
    _system, payload = arc._split_phase_prompt_file(ctx["bundle_dir"], "refine_car")
    assert payload["policy_text"] == "A UK resident may vote in local elections."
    assert payload["refine_targets"][0]["target_type"] == "unsupported_fragment"
    assert payload["refine_targets"][0]["text"] == pending_text
    # Phase-2 diagnostics remain pending for the next step if the policy fallback
    # is also kept unchanged.
    assert "question" in arc._load_pending_phase2_refinement(ctx["bundle_dir"])

# ---------------------------------------------------------------------------
# SAT suspect information-gap filtering (step 2 progressive selectivity)
# ---------------------------------------------------------------------------


def _expr_ref(symbol_id: str):
    from app.dsl.ast import Expr
    return Expr.ref(symbol_id)


def _implies_rule(
    rule_id: str, antecedent_sid: str, consequent_sid: str, *, source_relation: str = "enables"
):
    from types import SimpleNamespace
    from app.dsl.ast import Expr, ExprOp

    return SimpleNamespace(
        rule_id=rule_id,
        name=f"{antecedent_sid} / {consequent_sid}",
        source_relation=source_relation,
        guard=Expr.boolean(True),
        exceptions=(),
        assertion=Expr(
            op=ExprOp.IMPLIES,
            antecedent=Expr.ref(antecedent_sid),
            consequent=Expr.ref(consequent_sid),
        ),
    )


def test_sat_suspect_filter_suppresses_unmentioned_open_world_input(arc) -> None:
    from types import SimpleNamespace

    module = SimpleNamespace(rules=(
        _implies_rule("r-target", "has_required_certificate", "may_apply"),
    ))
    kept, suppressed = arc._sat_suspect_refinement_filter(
        module,
        _expr_ref("is_adult"),
        "I am an adult and would like to apply.",
        ("r-target",),
        name_map={
            "has_required_certificate": "has required certificate",
            "may_apply": "may apply",
        },
    )
    assert kept == ()
    assert "r-target" in suppressed
    assert "has_required_certificate" in suppressed["r-target"]


def test_sat_suspect_route_sends_scenario_text_near_miss_to_scenario(arc) -> None:
    from types import SimpleNamespace

    module = SimpleNamespace(rules=(
        _implies_rule("r-target", "has_paid_fee", "may_apply"),
    ))
    car_ids, car_reasons, scenario_diags, suppressed = arc._sat_suspect_refinement_route(
        module,
        _expr_ref("is_adult"),
        "I am an adult and I have paid the fee already.",
        ("r-target",),
        name_map={"has_paid_fee": "has paid fee", "may_apply": "may apply"},
    )
    assert car_ids == ()
    assert car_reasons == {}
    assert len(scenario_diags) == 1
    assert scenario_diags[0]["source"] == "sat_near_miss"
    assert "has_paid_fee" in scenario_diags[0]["reason"]
    assert "r-target" in suppressed
    assert "refine_scenario" in suppressed["r-target"]


def test_sat_suspect_filter_suppresses_low_risk_policy_derived_intermediate(arc) -> None:
    from types import SimpleNamespace

    module = SimpleNamespace(rules=(
        _implies_rule("r-upstream", "is_adult", "is_eligible"),
        _implies_rule("r-target", "is_eligible", "may_apply"),
    ))
    kept, suppressed = arc._sat_suspect_refinement_filter(
        module,
        _expr_ref("is_adult"),
        "I am an adult.",
        ("r-target",),
        name_map={"is_eligible": "is eligible", "may_apply": "may apply"},
    )
    assert kept == ()
    assert "r-target" in suppressed
    assert "no independent CAR-fault signal" in suppressed["r-target"]


def test_sat_suspect_filter_keeps_direct_structural_risk(arc) -> None:
    from types import SimpleNamespace

    module = SimpleNamespace(rules=(
        _implies_rule(
            "r-target", "is_adult", "may_apply", source_relation="necessary"
        ),
    ))
    kept, suppressed = arc._sat_suspect_refinement_filter(
        module,
        _expr_ref("is_adult"),
        "I am an adult.",
        ("r-target",),
        name_map={"is_adult": "is adult", "may_apply": "may apply"},
    )
    assert kept == ("r-target",)
    assert suppressed == {}


def test_sat_suspect_route_targets_structurally_risky_upstream_producer(arc) -> None:
    from types import SimpleNamespace

    module = SimpleNamespace(rules=(
        _implies_rule(
            "r-upstream", "is_adult", "is_eligible", source_relation="necessary"
        ),
        _implies_rule("r-target", "is_eligible", "may_apply"),
    ))
    car_ids, car_reasons, scenario_diags, suppressed = arc._sat_suspect_refinement_route(
        module,
        _expr_ref("is_adult"),
        "I am an adult.",
        ("r-target",),
        name_map={"is_eligible": "is eligible", "may_apply": "may apply"},
    )
    assert car_ids == ("r-upstream",)
    assert "upstream producer" in car_reasons["r-upstream"]
    assert scenario_diags == []
    assert "r-target" in suppressed
    assert "upstream producer" in suppressed["r-target"]



# ---------------------------------------------------------------------------
# Split apply workflow (--apply-refine-car / --apply-refine-all)
# ---------------------------------------------------------------------------


def _run_apply_refine_car_only(arc, ctx: dict) -> dict:
    return arc.apply_refine_car_only(
        ctx["bundle_dir"],
        item_id=ctx["item_id"],
        formalize_mode="car_monolithic",
        scenario_text=ctx["scenario_text"],
        question_text=ctx["question_text"],
        proposal_id=ctx["proposal_id"],
        document_id=ctx["norm_doc"].document_id,
        span_id=ctx["span_id"],
        norm_doc=ctx["norm_doc"],
    )


def _changed_vote_atoms() -> dict:
    return {"atoms": [{
        "condition": {"label": "is a UK resident aged 18 or over", "polarity": "positive", "symbol_id": None, "group": None},
        "action": {"label": "vote in local elections", "modality": "may", "symbol_id": None, "group": None},
        "relation": "enables", "unsupported": None,
    }]}


def _base_bundle_bytes(bundle_dir: Path) -> dict[str, bytes]:
    return {
        name: (bundle_dir / name).read_bytes()
        for name in ("formalize_car.json", "scenario.json", "question.json", "manifest.json")
        if (bundle_dir / name).exists()
    }


def test_apply_refine_car_missing_fill_is_batch_safe_noop(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    before = _base_bundle_bytes(bd)
    # No CAR pack/fill exists for this item. Bulk application must be harmless.
    result = _run_apply_refine_car_only(arc, ctx)
    assert result == {"stage": "no_refinement", "reason": "no_filled_refine_car"}
    assert _base_bundle_bytes(bd) == before
    assert not (bd / "refine_scenario.json").exists()
    assert not (bd / "refine_question.json").exists()
    assert not (bd / arc._REFINEMENT_PREVIEW_DIR).exists()


def test_apply_refine_car_semantic_noop_does_not_rebuild_phase2(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    original_car = arc._read_json_maybe_fenced(bd / "formalize_car.json")
    (bd / "refine_car.json").write_text(json.dumps(original_car), encoding="utf-8")
    before = _base_bundle_bytes(bd)
    refine_before = (bd / "refine_car.json").read_bytes()
    result = _run_apply_refine_car_only(arc, ctx)
    assert result == {"stage": "no_refinement", "reason": "semantic_car_noop"}
    assert _base_bundle_bytes(bd) == before
    assert (bd / "refine_car.json").read_bytes() == refine_before
    assert not (bd / "refine_scenario.json").exists()
    assert not (bd / "refine_question.json").exists()
    assert not (bd / arc._REFINEMENT_PREVIEW_DIR).exists()


def test_apply_refine_car_is_non_destructive_and_emits_phase2_rebuilds(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    _seed_refine_car_pack(arc, ctx, targets=[{"rule_id": "r-001", "reason": "test"}])
    bd = ctx["bundle_dir"]
    refined = _changed_vote_atoms()
    (bd / "refine_car.json").write_text(json.dumps(refined), encoding="utf-8")
    base_before = {
        n: (bd / n).read_text(encoding="utf-8")
        for n in ("formalize_car.json", "scenario.json", "question.json", "refine_car.json")
    }

    result = _run_apply_refine_car_only(arc, ctx)

    assert result["stage"] == "car_preview"
    for name, text in base_before.items():
        assert (bd / name).read_text(encoding="utf-8") == text
    assert (bd / "refine_scenario.prompt.txt").exists()
    assert (bd / "refine_question.prompt.txt").exists()
    assert arc._read_json_maybe_fenced(bd / "refine_scenario.json").get("_fill_me") is True
    assert arc._read_json_maybe_fenced(bd / "refine_question.json").get("_fill_me") is True
    # Persistent isolated packs are siblings of the bundle, not the temporary
    # bundle_scenario.zip / bundle_question.zip printed while composing preview.
    assert Path(result["packs"]["scenario"]["zip"]).exists()
    assert Path(result["packs"]["question"]["zip"]).exists()
    assert Path(result["packs"]["scenario"]["zip"]).name == f"{bd.name}_refine_scenario.zip"
    assert Path(result["packs"]["question"]["zip"]).name == f"{bd.name}_refine_question.zip"
    assert (bd / arc._REFINEMENT_PREVIEW_DIR / "manifest.json").exists()


def test_apply_refine_all_no_fills_is_batch_safe_noop(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    before = _base_bundle_bytes(bd)
    # A top-level placeholder may exist from a previously emitted but unfilled
    # pack; it is not a submitted refinement and must remain untouched.
    arc._write_phase_placeholder(bd / "refine_question.json", force=True)
    placeholder_before = (bd / "refine_question.json").read_bytes()
    result = arc.apply_refine_all_bundle(bd)
    assert result == {"stage": "no_refinement", "reason": "no_filled_refinement"}
    assert _base_bundle_bytes(bd) == before
    assert (bd / "refine_question.json").read_bytes() == placeholder_before
    assert not (bd / arc._REFINEMENT_HISTORY_DIR).exists()


def test_apply_refine_all_archives_all_semantic_noops_as_success(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    original_car = arc._read_json_maybe_fenced(bd / "formalize_car.json")
    original_scenario = arc._read_json_maybe_fenced(bd / "scenario.json")
    original_question = arc._read_json_maybe_fenced(bd / "question.json")
    (bd / "refine_car.json").write_text(json.dumps(original_car), encoding="utf-8")
    # Identity-only drift must still count as semantically identical.
    original_scenario["policy_semantic_hash"] = "different-metadata-only"
    original_question["policy_model_id"] = "different-metadata-only"
    (bd / "refine_scenario.json").write_text(json.dumps(original_scenario), encoding="utf-8")
    (bd / "refine_question.json").write_text(json.dumps(original_question), encoding="utf-8")

    base_before = _base_bundle_bytes(bd)
    result = arc.apply_refine_all_bundle(bd)
    assert result["stage"] == "refinement_noop"
    assert result["car_changed"] is False
    assert _base_bundle_bytes(bd) == base_before
    assert not list(bd.glob("refine_*"))
    history = Path(result["history_dir"])
    assert (history / "submitted_refinements" / "refine_car.json").exists()
    assert (history / "submitted_refinements" / "refine_scenario.json").exists()
    assert (history / "submitted_refinements" / "refine_question.json").exists()
    commit = arc._read_json_maybe_fenced(history / "commit.json")
    assert commit["noop"] is True
    assert commit["promoted_phases"] == []




def test_apply_refine_all_retires_action_identity_instead_of_rejecting_it(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    # A consumed action-identity review may still be filled at top level when
    # the CAR/scenario/question application stage starts. It is auxiliary state,
    # not a promotable base phase.
    (bd / f"{arc.ACTION_IDENTITY_PHASE}.json").write_text(
        json.dumps({"schema_version": "0.2", "decisions": []}), encoding="utf-8"
    )
    (bd / f"{arc.ACTION_IDENTITY_PHASE}.prompt.txt").write_text("review", encoding="utf-8")
    (bd / "action_identity_preview.json").write_text("{}", encoding="utf-8")
    arc._isolated_zip_path(bd, arc.ACTION_IDENTITY_PHASE).write_bytes(b"zip")

    result = arc.apply_refine_all_bundle(bd)
    assert result == {"stage": "no_refinement", "reason": "no_filled_refinement"}
    assert not (bd / f"{arc.ACTION_IDENTITY_PHASE}.json").exists()
    archived = list(
        (bd / arc._REFINEMENT_HISTORY_DIR / "consumed-before-apply-refine-all").glob("generation-*")
    )
    assert len(archived) == 1
    assert (archived[0] / f"{arc.ACTION_IDENTITY_PHASE}.json").exists()


def test_apply_refine_all_main_no_longer_exits_early_on_empty_or_noop_batch(arc) -> None:
    import inspect

    source = inspect.getsource(arc.main)
    marker = 'if apply_refine_all_arg is not None:'
    start = source.index(marker)
    tail = source[start:start + 1200]
    assert 'raise SystemExit(0)' not in tail
    assert '_REFINE_BUNDLE_MODE = True' in tail
    assert 'consume_bundle = Path(apply_refine_all_arg)' in tail


def test_apply_refine_all_refuses_commit_on_preexisting_incomplete_live_bundle(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    original_question = arc._read_json_maybe_fenced(bd / "question.json")
    refined_question = dict(original_question)
    refined_question["matched"] = not bool(original_question.get("matched"))
    (bd / "refine_question.json").write_text(json.dumps(refined_question), encoding="utf-8")
    # Simulate damage from the legacy workflow before this invocation starts.
    arc._write_phase_placeholder(bd / "scenario.json", force=True)
    before = {p.name: p.read_bytes() for p in bd.iterdir() if p.is_file()}
    with pytest.raises(arc.BenchConfigError, match="live bundle is incomplete"):
        arc.apply_refine_all_bundle(bd)
    after = {p.name: p.read_bytes() for p in bd.iterdir() if p.is_file()}
    assert after == before
    assert not (bd / arc._REFINEMENT_HISTORY_DIR).exists()


def test_apply_refine_all_commits_batch_archives_originals_and_cleans_namespace(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    _seed_refine_car_pack(arc, ctx, targets=[{"rule_id": "r-001", "reason": "test"}])
    bd = ctx["bundle_dir"]
    old_car = arc._read_json_maybe_fenced(bd / "formalize_car.json")
    refined = _changed_vote_atoms()
    (bd / "refine_car.json").write_text(json.dumps(refined), encoding="utf-8")
    _run_apply_refine_car_only(arc, ctx)

    _, sp = arc._split_phase_prompt_file(bd, "refine_scenario")
    _, qp = arc._split_phase_prompt_file(bd, "refine_question")
    scenario = arc._read_json_maybe_fenced(bd / "scenario.json")
    question = arc._read_json_maybe_fenced(bd / "question.json")
    for key in arc._REFINEMENT_IDENTITY_KEYS:
        if key in sp:
            scenario[key] = sp[key]
        if key in qp:
            question[key] = qp[key]
    (bd / "refine_scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
    (bd / "refine_question.json").write_text(json.dumps(question), encoding="utf-8")

    result = arc.apply_refine_all_bundle(bd)

    assert result["stage"] == "refinement_committed"
    assert result["car_changed"] is True
    assert arc._read_json_maybe_fenced(bd / "formalize_car.json") == refined
    assert not list(bd.glob("refine_*")), "consumed top-level refine_* artifacts must be gone"
    assert not (bd.parent / f"{bd.name}_refine_scenario.zip").exists()
    assert not (bd.parent / f"{bd.name}_refine_question.zip").exists()
    history = Path(result["history_dir"])
    assert history.parent.name == arc._REFINEMENT_HISTORY_DIR
    assert arc._read_json_maybe_fenced(history / "originals" / "formalize_car.json") == old_car
    assert (history / "submitted_refinements" / "refine_car.json").exists()
    assert (history / "submitted_refinements" / "refine_scenario.json").exists()
    assert (history / "submitted_refinements" / "refine_question.json").exists()


def test_apply_refine_all_requires_phase2_rebuilds_when_car_changed(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    (bd / "refine_car.json").write_text(json.dumps(_changed_vote_atoms()), encoding="utf-8")
    with pytest.raises(arc.BenchConfigError, match="requires both filled refine_scenario.json"):
        arc.apply_refine_all_bundle(bd)

def test_car_semantic_noop_ignores_atom_order(arc) -> None:
    a = {
        "condition": {"label": "A", "polarity": "positive", "symbol_id": None, "group": None},
        "action": {"label": "X", "modality": "may", "symbol_id": None, "group": None},
        "relation": "enables", "unsupported": None,
    }
    b = {
        "condition": {"label": "B", "polarity": "positive", "symbol_id": None, "group": None},
        "action": {"label": "Y", "modality": "must", "symbol_id": None, "group": None},
        "relation": "obligation", "unsupported": None,
    }
    assert arc._refinement_semantically_equal("car", {"atoms": [a, b]}, {"atoms": [b, a]})


def test_apply_refine_all_retires_scenario_grounding_instead_of_rejecting_it(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    (bd / f"{arc.SCENARIO_GROUNDING_PHASE}.json").write_text(
        json.dumps({"schema_version": "0.1", "decisions": []}), encoding="utf-8"
    )
    (bd / f"{arc.SCENARIO_GROUNDING_PHASE}.prompt.txt").write_text("review", encoding="utf-8")
    (bd / "scenario_grounding_preview.json").write_text("{}", encoding="utf-8")
    arc._isolated_zip_path(bd, arc.SCENARIO_GROUNDING_PHASE).write_bytes(b"zip")

    result = arc.apply_refine_all_bundle(bd)
    assert result == {"stage": "no_refinement", "reason": "no_filled_refinement"}
    assert not (bd / f"{arc.SCENARIO_GROUNDING_PHASE}.json").exists()
    archived = list(
        (bd / arc._REFINEMENT_HISTORY_DIR / "consumed-before-apply-refine-all").glob("generation-*")
    )
    assert len(archived) == 1
    assert (archived[0] / f"{arc.SCENARIO_GROUNDING_PHASE}.json").exists()


def test_apply_refine_all_retires_policy_materiality_instead_of_rejecting_it(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    (bd / f"{arc.POLICY_MATERIALITY_PHASE}.json").write_text(
        json.dumps({"schema_version": "0.1", "decisions": []}), encoding="utf-8"
    )
    (bd / f"{arc.POLICY_MATERIALITY_PHASE}.prompt.txt").write_text("review", encoding="utf-8")
    (bd / "policy_materiality_preview.json").write_text("{}", encoding="utf-8")
    arc._isolated_zip_path(bd, arc.POLICY_MATERIALITY_PHASE).write_bytes(b"zip")

    result = arc.apply_refine_all_bundle(bd)
    assert result == {"stage": "no_refinement", "reason": "no_filled_refinement"}
    assert not (bd / f"{arc.POLICY_MATERIALITY_PHASE}.json").exists()
    archived = list(
        (bd / arc._REFINEMENT_HISTORY_DIR / "consumed-before-apply-refine-all").glob("generation-*")
    )
    assert len(archived) == 1
    assert (archived[0] / f"{arc.POLICY_MATERIALITY_PHASE}.json").exists()


def test_apply_refine_all_retires_proof_trust_instead_of_rejecting_it(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    (bd / f"{arc.PROOF_TRUST_PHASE}.json").write_text(
        json.dumps({"schema_version": "0.1", "target": {}, "core_reviews": []}), encoding="utf-8"
    )
    (bd / f"{arc.PROOF_TRUST_PHASE}.prompt.txt").write_text("review", encoding="utf-8")
    (bd / "proof_trust_preview.json").write_text("{}", encoding="utf-8")
    arc._isolated_zip_path(bd, arc.PROOF_TRUST_PHASE).write_bytes(b"zip")

    result = arc.apply_refine_all_bundle(bd)
    assert result == {"stage": "no_refinement", "reason": "no_filled_refinement"}
    assert not (bd / f"{arc.PROOF_TRUST_PHASE}.json").exists()
    archived = list(
        (bd / arc._REFINEMENT_HISTORY_DIR / "consumed-before-apply-refine-all").glob("generation-*")
    )
    assert len(archived) == 1
    assert (archived[0] / f"{arc.PROOF_TRUST_PHASE}.json").exists()


def test_apply_refine_all_retires_target_fidelity_instead_of_rejecting_it(arc, tmp_path) -> None:
    ctx = _seed_advanced_bundle_dir(arc, tmp_path)
    bd = ctx["bundle_dir"]
    (bd / f"{arc.TARGET_FIDELITY_PHASE}.json").write_text(
        json.dumps({"schema_version": "0.1", "verdict": "uncertain"}), encoding="utf-8"
    )
    (bd / f"{arc.TARGET_FIDELITY_PHASE}.prompt.txt").write_text("review", encoding="utf-8")
    (bd / "target_fidelity_preview.json").write_text("{}", encoding="utf-8")
    arc._isolated_zip_path(bd, arc.TARGET_FIDELITY_PHASE).write_bytes(b"zip")

    result = arc.apply_refine_all_bundle(bd)
    assert result == {"stage": "no_refinement", "reason": "no_filled_refinement"}
    assert not (bd / f"{arc.TARGET_FIDELITY_PHASE}.json").exists()
    archived = list(
        (bd / arc._REFINEMENT_HISTORY_DIR / "consumed-before-apply-refine-all").glob("generation-*")
    )
    assert len(archived) == 1
    assert (archived[0] / f"{arc.TARGET_FIDELITY_PHASE}.json").exists()
