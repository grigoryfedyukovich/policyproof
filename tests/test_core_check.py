"""Tests for the core-check extension of refine mode (bench/arc_bench.py).

When the solver reaches a definite yes/no (an UNSAT query), --refine-bundle
maps the rules in the unsat core back to their CAR atoms and writes a
core_check pack asking a model to audit exactly those atoms against the
policy text. --apply-refine consumes the filled pack.
"""

from __future__ import annotations

from _arc_source import arc_bench_source, arc_bench_tree
import importlib.util
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


@pytest.fixture(scope="module")
def arc():
    spec = importlib.util.spec_from_file_location(
        "arc_bench_core_check", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _atom(cond, act, relation, *, polarity="positive", modality="may"):
    return {
        "kind": "mixed",
        "condition": {"label": cond, "polarity": polarity},
        "action": {"label": act, "modality": modality},
        "relation": relation,
        "unsupported": None,
    }


def _fact(label):
    return {
        "kind": "condition",
        "condition": {"label": label, "polarity": "positive"},
        "action": None, "relation": None, "unsupported": None,
    }


def _action_only(label):
    return {
        "kind": "action",
        "condition": None,
        "action": {"label": label, "modality": "may"},
        "relation": None, "unsupported": None,
    }


# Two condition-only / action-only atoms sit BETWEEN the rule-bearing ones, so
# atom positions and rule numbers diverge: r-001 -> 1, r-002 -> 3, r-003 -> 4.
PARK_TEXT = (
    "You may enter the park if you have a ticket. "
    "Children may also enter. You must be over 18 to buy beer."
)
PARK_ATOMS = [
    _fact("is over 18"),                                   # 0: no rule
    _atom("has a ticket", "enter park", "enables"),        # 1: r-001
    _action_only("enter park"),                            # 2: no rule
    _atom("is a child", "enter park", "enables"),          # 3: r-002
    _atom("is over 18", "buy beer", "necessary"),          # 4: r-003
]


def _compose(arc, atoms, text=PARK_TEXT):
    from app.documents.normalization import normalize_document

    norm_doc = normalize_document(text, source_name="https://example.org/park")
    span_id = norm_doc.spans[0].span_id
    from app.llm.schemas import AtomListEnvelope

    atom_list = AtomListEnvelope.model_validate({"atoms": atoms})
    _envelope, module = arc._compose_module_from_atoms(
        atom_list, proposal_id="p-1", document_id=norm_doc.document_id,
        span_id=span_id, norm_doc=norm_doc,
    )
    return module


# ---------------------------------------------------------------------------
# identify_core_rules
# ---------------------------------------------------------------------------


def test_valid_is_yes_with_its_core(arc) -> None:
    found = arc.identify_core_rules(finding_value="VALID", core_rule_ids=("r-002", "r-001"))
    assert found == {"decision": "yes", "rule_ids": ["r-002", "r-001"], "axiom_ids": []}


def test_invalid_is_no_with_its_core(arc) -> None:
    found = arc.identify_core_rules(finding_value="INVALID", core_rule_ids=["r-003"])
    assert found["decision"] == "no"
    assert found["rule_ids"] == ["r-003"]


@pytest.mark.parametrize(
    "finding",
    ["SATISFIABLE_BUT_NOT_ENTAILED", "IMPOSSIBLE_PREMISES", "SOLVER_UNKNOWN", "TOO_COMPLEX"],
)
def test_no_definite_answer_means_no_core_check(arc, finding) -> None:
    assert arc.identify_core_rules(finding_value=finding, core_rule_ids=("r-001",)) is None


def test_deontic_axioms_are_separated_from_policy_rules(arc) -> None:
    found = arc.identify_core_rules(
        finding_value="VALID",
        core_rule_ids=("r-001", "deontic_axiom_x_excl", "r-001"),
    )
    assert found["rule_ids"] == ["r-001"]
    assert found["axiom_ids"] == ["deontic_axiom_x_excl"]


# ---------------------------------------------------------------------------
# rule id -> atom position
# ---------------------------------------------------------------------------


def test_rule_numbers_skip_atoms_that_produce_no_rule(arc) -> None:
    assert arc.map_rule_ids_to_atom_indices(PARK_ATOMS) == {
        "r-001": 1, "r-002": 3, "r-003": 4,
    }


def test_mapping_handles_atoms_that_only_validate_after_coercion(arc) -> None:
    """Frontier fills often carry stray null symbol_id keys: strict validation
    rejects them, the consume path coerces them, and so must the mapping."""
    atom = _atom("has a ticket", "enter park", "enables")
    atom["condition"]["symbol_id"] = None
    atom["action"]["symbol_id"] = None
    assert arc.map_rule_ids_to_atom_indices([_fact("x"), atom]) == {"r-001": 1}


def test_mapping_survives_an_unsalvageable_atom_like_consume_does(arc) -> None:
    atoms = [_atom("has a ticket", "enter park", "enables"), "garbage", _atom("is a child", "enter park", "enables")]
    # "garbage" is dropped by the consume path, so it never takes a rule number.
    assert arc.map_rule_ids_to_atom_indices(atoms) == {"r-001": 0, "r-002": 2}


def test_mapping_matches_the_module_that_is_actually_composed(arc) -> None:
    module = _compose(arc, PARK_ATOMS)
    mapping = arc.map_rule_ids_to_atom_indices(PARK_ATOMS)
    assert {r.rule_id for r in module.rules} == set(mapping)
    for rule in module.rules:
        assert arc._expected_rule_name(PARK_ATOMS[mapping[rule.rule_id]]) == rule.name


def test_entry_position_is_dropped_when_the_name_does_not_match(arc) -> None:
    module = _compose(arc, PARK_ATOMS)
    rules_by_id = {r.rule_id: r for r in module.rules}
    # Same length, but the atoms were reordered after the module was composed.
    shuffled = [PARK_ATOMS[0], PARK_ATOMS[3], PARK_ATOMS[2], PARK_ATOMS[1], PARK_ATOMS[4]]
    entries = arc.build_core_rule_entries(
        core_rule_ids=["r-001", "r-003"], rules_by_id=rules_by_id,
        raw_atoms=shuffled, name_map=None,
    )
    by_id = {e["rule_id"]: e for e in entries}
    assert by_id["r-001"]["atom_index"] is None and by_id["r-001"]["atom"] is None
    assert by_id["r-003"]["atom_index"] == 4


# ---------------------------------------------------------------------------
# prompt + pack
# ---------------------------------------------------------------------------


def test_prompt_states_the_contract(arc) -> None:
    prompt = arc.build_core_check_prompt()
    for needle in ("policy_text", "core_rules", "existing_atoms", "atom_index",
                   "compiled_rule", "core_check.json", "\"reviews\"", "\"atoms\"",
                   "NOT C IMPLIES NOT A", "byte-for-byte"):
        assert needle in prompt
    # The audit must not be told about, or asked to reconstruct, the answer.
    assert "not told the scenario" in prompt.lower() or "NOT told the scenario" in prompt


def _seed_bundle(tmp_path: Path, atoms) -> Path:
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    (bundle_dir / "manifest.json").write_text(
        json.dumps({"protocol": "p", "proposal_id": "prop-1", "phases": {}}), encoding="utf-8",
    )
    (bundle_dir / "formalize_car.json").write_text(json.dumps({"atoms": atoms}), encoding="utf-8")
    return bundle_dir


def test_solver_core_yields_a_pack_for_exactly_those_rules(arc, tmp_path) -> None:
    """End to end with the REAL verifier: the unsat core it returns is what
    gets audited, mapped to the right atoms, with policy text but no
    scenario/question."""
    from app.dsl.ast import Claim, Expr
    from app.verifier.verification import verify_claim

    module = _compose(arc, PARK_ATOMS)
    claim = Claim(
        claim_id="c-1",
        premise=Expr.ref("has_a_ticket"),
        conclusion=Expr.ref("may_enter_park"),
        source_text="",
    )
    result = verify_claim(module, claim)
    assert result.finding.value == "VALID"
    core = list(result.evidence.sufficient_rule_ids)
    assert core == ["r-001"]  # the ticket rule only; child / beer rules are not load-bearing

    bundle_dir = _seed_bundle(tmp_path, PARK_ATOMS)
    pack = arc.maybe_write_core_check_bundle(
        bundle_dir,
        module=module, verify_module=module,
        conclusion_expr=claim.conclusion, name_map=None,
        evidence_text=PARK_TEXT, proposal_id="prop-1",
        finding_value=result.finding.value, core_rule_ids=result.evidence.sufficient_rule_ids,
        audit_all=True,
    )
    assert pack is not None
    _, payload = arc._split_phase_prompt_file(bundle_dir, "core_check")
    assert [e["rule_id"] for e in payload["core_rules"]] == ["r-001"]
    entry = payload["core_rules"][0]
    assert entry["atom_index"] == 1
    assert entry["atom"]["condition"]["label"] == "has a ticket"
    assert "IMPLIES" in entry["compiled_rule"] and "SOURCE" not in entry["compiled_rule"]
    assert payload["policy_text"] == PARK_TEXT
    assert payload["existing_atoms"] == {"atoms": PARK_ATOMS}
    assert payload["outcome"] == "may_enter_park"
    assert "scenario" not in payload and "question" not in payload
    assert (bundle_dir / "core_check.json").exists()
    assert Path(pack["zip"]).exists()
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["phases"]["core_check"]["decision"] == "yes"
    assert manifest["phases"]["core_check"]["core_rule_ids"] == ["r-001"]


def test_low_risk_definite_core_is_skipped_by_default(arc, tmp_path) -> None:
    from app.dsl.ast import Expr

    module = _compose(arc, PARK_ATOMS)
    bundle_dir = _seed_bundle(tmp_path, PARK_ATOMS)
    pack = arc.maybe_write_core_check_bundle(
        bundle_dir, module=module, verify_module=module,
        conclusion_expr=Expr.ref("may_enter_park"), name_map=None,
        evidence_text=PARK_TEXT, proposal_id="prop-1",
        finding_value="VALID", core_rule_ids=("r-001",),
        source_candidates=["may_enter_park"],
    )
    assert pack is None
    assert not (bundle_dir / "core_check.prompt.txt").exists()


def test_necessary_core_rule_is_risky_and_still_audited(arc, tmp_path) -> None:
    from app.dsl.ast import Expr

    module = _compose(arc, PARK_ATOMS)
    bundle_dir = _seed_bundle(tmp_path, PARK_ATOMS)
    pack = arc.maybe_write_core_check_bundle(
        bundle_dir, module=module, verify_module=module,
        conclusion_expr=Expr.ref("may_buy_beer"), name_map=None,
        evidence_text=PARK_TEXT, proposal_id="prop-1",
        finding_value="INVALID", core_rule_ids=("r-003",),
        source_candidates=["may_buy_beer"],
    )
    assert pack is not None
    _, payload = arc._split_phase_prompt_file(bundle_dir, "core_check")
    assert [e["rule_id"] for e in payload["core_rules"]] == ["r-003"]


def test_modal_sibling_query_marks_simple_core_risky(arc) -> None:
    from app.dsl.ast import Expr

    module = _compose(arc, PARK_ATOMS)
    rules_by_id = {r.rule_id: r for r in module.rules}
    entries = arc.build_core_rule_entries(
        core_rule_ids=["r-001"], rules_by_id=rules_by_id,
        raw_atoms=PARK_ATOMS, name_map=None,
    )
    reasons = arc.core_check_risk_reasons(
        core_rules=entries,
        conclusion_expr=Expr.ref("must_enter_park"),
        source_candidates=["may_enter_park"],
    )
    assert any("modal sibling" in reason for reason in reasons)


def test_no_pack_without_a_definite_answer(arc, tmp_path) -> None:
    from app.dsl.ast import Expr

    module = _compose(arc, PARK_ATOMS)
    bundle_dir = _seed_bundle(tmp_path, PARK_ATOMS)
    pack = arc.maybe_write_core_check_bundle(
        bundle_dir, module=module, verify_module=module,
        conclusion_expr=Expr.ref("may_enter_park"), name_map=None,
        evidence_text=PARK_TEXT, proposal_id="prop-1",
        finding_value="SATISFIABLE_BUT_NOT_ENTAILED", core_rule_ids=(),
    )
    assert pack is None
    assert not (bundle_dir / "core_check.prompt.txt").exists()


def test_refine_car_goes_first(arc, tmp_path) -> None:
    from app.dsl.ast import Expr

    module = _compose(arc, PARK_ATOMS)
    bundle_dir = _seed_bundle(tmp_path, PARK_ATOMS)
    pack = arc.maybe_write_core_check_bundle(
        bundle_dir, module=module, verify_module=module,
        conclusion_expr=Expr.ref("may_enter_park"), name_map=None,
        evidence_text=PARK_TEXT, proposal_id="prop-1",
        finding_value="VALID", core_rule_ids=("r-001",), refine_car_written=True,
    )
    assert pack is None
    assert not (bundle_dir / "core_check.prompt.txt").exists()


def test_empty_core_writes_nothing(arc, tmp_path) -> None:
    from app.dsl.ast import Expr

    module = _compose(arc, PARK_ATOMS)
    bundle_dir = _seed_bundle(tmp_path, PARK_ATOMS)
    pack = arc.maybe_write_core_check_bundle(
        bundle_dir, module=module, verify_module=module,
        conclusion_expr=Expr.ref("may_enter_park"), name_map=None,
        evidence_text=PARK_TEXT, proposal_id="prop-1",
        finding_value="VALID", core_rule_ids=(),
    )
    assert pack is None


# ---------------------------------------------------------------------------
# --apply-refine
# ---------------------------------------------------------------------------

VOTE_TEXT = "A UK resident may vote in local elections."
VOTE_ATOMS = {"atoms": [_atom("is a UK resident", "vote in local elections", "enables")]}


def _advanced_bundle(arc, tmp_path: Path) -> dict:
    from app.documents.normalization import normalize_document

    bundle_dir = tmp_path / "bundle"
    url = "https://example.org/voting"
    arc.emit_formalize_bundle(
        bundle_dir, item_id="test-item-1", document_title="Voting", document_url=url,
        evidence_text=VOTE_TEXT, formalize_mode="car_monolithic", proposal_id="prop-1",
    )
    (bundle_dir / "formalize_car.json").write_text(json.dumps(VOTE_ATOMS), encoding="utf-8")
    norm_doc = normalize_document(VOTE_TEXT, source_name=url)
    ctx = {
        "bundle_dir": bundle_dir, "norm_doc": norm_doc,
        "span_id": norm_doc.spans[0].span_id,
        "item_id": "test-item-1", "proposal_id": "prop-1",
        "scenario_text": "Alice is a UK resident.",
        "question_text": "May Alice vote in local elections?",
    }
    arc.advance_frontier_bundle(
        bundle_dir, item_id=ctx["item_id"], formalize_mode="car_monolithic",
        scenario_text=ctx["scenario_text"], question_text=ctx["question_text"],
        proposal_id="prop-1", document_id=norm_doc.document_id,
        span_id=ctx["span_id"], norm_doc=norm_doc,
    )
    return ctx


def _seed_core_pack(arc, ctx) -> None:
    arc.write_core_check_bundle(
        ctx["bundle_dir"],
        existing_atoms_payload=VOTE_ATOMS, policy_text=VOTE_TEXT,
        outcome="may_vote_in_local_elections",
        core_rules=[{"rule_id": "r-001", "atom_index": 0, "atom": VOTE_ATOMS["atoms"][0],
                     "compiled_rule": "ASSERT is_a_uk_resident IMPLIES may_vote_in_local_elections"}],
        background_axioms=[], proposal_id="prop-1", decision="yes",
    )


def _apply(arc, ctx) -> dict:
    return arc.apply_refine_bundle(
        ctx["bundle_dir"], item_id=ctx["item_id"], formalize_mode="car_monolithic",
        scenario_text=ctx["scenario_text"], question_text=ctx["question_text"],
        proposal_id=ctx["proposal_id"], document_id=ctx["norm_doc"].document_id,
        span_id=ctx["span_id"], norm_doc=ctx["norm_doc"],
    )


def _fill_core(ctx, atoms, verdict, issue="") -> None:
    (ctx["bundle_dir"] / "core_check.json").write_text(json.dumps({
        "reviews": [{"rule_id": "r-001", "atom_index": 0, "verdict": verdict,
                     "evidence": "may vote", "issue": issue}],
        "atoms": atoms,
    }), encoding="utf-8")


def test_confirmed_core_touches_nothing(arc, tmp_path) -> None:
    ctx = _advanced_bundle(arc, tmp_path)
    _seed_core_pack(arc, ctx)
    _fill_core(ctx, VOTE_ATOMS["atoms"], "faithful")
    bd = ctx["bundle_dir"]
    before = {n: (bd / n).read_text(encoding="utf-8")
              for n in ("formalize_car.json", "scenario.json", "question.json")}

    result = _apply(arc, ctx)

    assert result["stage"] == "core_confirmed"
    for name, text in before.items():
        assert (bd / name).read_text(encoding="utf-8") == text
    assert not (bd / "formalize_car.prev.json").exists()
    assert not (bd / "refine_scenario.prompt.txt").exists()
    reviews = json.loads((bd / "core_check.reviews.json").read_text(encoding="utf-8"))
    assert reviews["reviews"][0]["verdict"] == "faithful"


def test_revised_core_applies_resets_and_is_consumed(arc, tmp_path) -> None:
    ctx = _advanced_bundle(arc, tmp_path)
    _seed_core_pack(arc, ctx)
    revised = [_atom("is a UK resident aged 18 or over", "vote in local elections", "enables")]
    _fill_core(ctx, revised, "revise", "policy text requires age 18+")
    bd = ctx["bundle_dir"]

    result = _apply(arc, ctx)

    assert result["stage"] == "rules_changed" and result["source"] == "core_check"
    assert json.loads((bd / "formalize_car.json").read_text(encoding="utf-8"))["atoms"] == revised
    assert json.loads((bd / "formalize_car.prev.json").read_text(encoding="utf-8")) == VOTE_ATOMS
    assert arc._read_json_maybe_fenced(bd / "scenario.json").get("_fill_me") is True
    assert arc._read_json_maybe_fenced(bd / "question.json").get("_fill_me") is True
    assert (bd / "scenario.prompt.txt").exists()
    # The applied fill is consumed, so a second run cannot re-apply it or
    # misread "identical to the updated atoms" as "rules unchanged".
    assert arc._read_json_maybe_fenced(bd / "core_check.json").get("_fill_me") is True
    with pytest.raises(arc.BenchConfigError):
        _apply(arc, ctx)


def test_core_check_requires_atoms_list(arc, tmp_path) -> None:
    ctx = _advanced_bundle(arc, tmp_path)
    _seed_core_pack(arc, ctx)
    (ctx["bundle_dir"] / "core_check.json").write_text(json.dumps({"reviews": []}), encoding="utf-8")
    with pytest.raises(arc.BenchConfigError):
        _apply(arc, ctx)


def test_both_stage1_fills_present_is_refused(arc, tmp_path) -> None:
    ctx = _advanced_bundle(arc, tmp_path)
    _seed_core_pack(arc, ctx)
    _fill_core(ctx, VOTE_ATOMS["atoms"], "faithful")
    arc.write_refine_bundle(
        ctx["bundle_dir"], existing_atoms_payload=VOTE_ATOMS,
        targets=[{"rule_id": "r-001", "reason": "x"}], proposal_id="prop-1",
    )
    (ctx["bundle_dir"] / "refine_car.json").write_text(json.dumps(VOTE_ATOMS), encoding="utf-8")
    with pytest.raises(arc.BenchConfigError, match="both"):
        _apply(arc, ctx)


def test_refine_car_path_still_works_and_is_consumed_when_changed(arc, tmp_path) -> None:
    ctx = _advanced_bundle(arc, tmp_path)
    arc.write_refine_bundle(
        ctx["bundle_dir"], existing_atoms_payload=VOTE_ATOMS,
        targets=[{"rule_id": "r-001", "reason": "x"}], proposal_id="prop-1",
    )
    revised = {"atoms": [_atom("is a UK resident aged 18 or over", "vote in local elections", "enables")]}
    (ctx["bundle_dir"] / "refine_car.json").write_text(json.dumps(revised), encoding="utf-8")
    assert _apply(arc, ctx)["stage"] == "rules_changed"
    assert arc._read_json_maybe_fenced(ctx["bundle_dir"] / "refine_car.json").get("_fill_me") is True


def test_stale_fills_from_an_earlier_round_are_retired(arc, tmp_path) -> None:
    ctx = _advanced_bundle(arc, tmp_path)
    bd = ctx["bundle_dir"]
    arc.write_refine_bundle(
        bd, existing_atoms_payload=VOTE_ATOMS,
        targets=[{"rule_id": "r-001", "reason": "x"}], proposal_id="prop-1",
    )
    (bd / "refine_car.json").write_text(json.dumps(VOTE_ATOMS), encoding="utf-8")  # unchanged fill
    _seed_core_pack(arc, ctx)                                                       # this round: core_check

    arc._retire_unwritten_refine_fills(bd, {"core_check"})

    assert arc._read_json_maybe_fenced(bd / "refine_car.json").get("_fill_me") is True
    _fill_core(ctx, VOTE_ATOMS["atoms"], "faithful")
    assert _apply(arc, ctx)["stage"] == "core_confirmed"


def test_retire_keeps_fills_of_packs_written_this_round(arc, tmp_path) -> None:
    ctx = _advanced_bundle(arc, tmp_path)
    bd = ctx["bundle_dir"]
    _seed_core_pack(arc, ctx)
    _fill_core(ctx, VOTE_ATOMS["atoms"], "faithful")
    arc._retire_unwritten_refine_fills(bd, {"core_check"})
    assert arc._phase_filled(bd / "core_check.json")


def test_no_core_check_flag_is_declared(arc) -> None:
    src = arc_bench_source(_REPO_ROOT / "bench" / "arc_bench.py")
    assert '"--no-core-check"' in src


def test_emit_formalize_bundle_records_external_model_separately(arc, tmp_path: Path) -> None:
    bundle_dir = tmp_path / "bundle-model-meta"
    arc.emit_formalize_bundle(
        bundle_dir,
        item_id="dev-x",
        document_title="Synthetic",
        document_url="https://example.org/policy",
        evidence_text="A resident may enter.",
        formalize_mode="car_monolithic",
        proposal_id="p-model",
        external_model="gpt-test-1",
    )
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["external_model"] == "gpt-test-1"
    assert manifest["external_model_recorded"] is True
    assert "car_prompt_sha256" in manifest["car_contract"]
    assert "car_schema_sha256" in manifest["car_contract"]


def test_advance_bundle_persists_car_extraction_stats(arc, tmp_path: Path) -> None:
    ctx = _advanced_bundle(arc, tmp_path)
    manifest = json.loads((ctx["bundle_dir"] / "manifest.json").read_text(encoding="utf-8"))
    stats = manifest["car_extraction"]
    assert stats["car_atom_count"] == 1
    assert stats["car_unsupported_atom_count"] == 0
    assert stats["car_quantitative_gap_count"] == 0
    assert stats["policy_unsupported_fragment_count"] == 0


def test_confirmed_core_moves_only_to_pending_question_refinement(arc, tmp_path) -> None:
    """Verifier-first flow: a faithful UNSAT core does not end the loop when
    the same run already recorded a question-translation defect."""
    ctx = _advanced_bundle(arc, tmp_path)
    _seed_core_pack(arc, ctx)
    _fill_core(ctx, VOTE_ATOMS["atoms"], "faithful")
    manifest = json.loads((ctx["bundle_dir"] / "manifest.json").read_text(encoding="utf-8"))
    policy_hash = manifest["policy_semantic_hash"]
    (ctx["bundle_dir"] / "question.json").write_text(json.dumps({
        "schema_version": "0.1", "translator_id": "arc_bench_t0",
        "policy_model_id": "monolithic", "policy_semantic_hash": policy_hash,
        "question_kind": "YES_NO_PERMISSION", "matched": False,
        "conclusion": {"op": "bool", "bool_value": False},
        "ambiguities": [], "unsupported_fragments": [],
    }), encoding="utf-8")
    arc._store_pending_phase2_refinement(
        ctx["bundle_dir"],
        {"question": [{"source": "translation", "reason": "matched=false"}]},
    )

    result = _apply(arc, ctx)

    assert result["stage"] == "scenario_question"
    assert result["source"] == "core_check"
    assert (ctx["bundle_dir"] / "refine_question.prompt.txt").exists()
    assert not (ctx["bundle_dir"] / "refine_scenario.prompt.txt").exists()
    _, payload = arc._split_phase_prompt_file(ctx["bundle_dir"], "refine_question")
    assert payload["refine_targets"] == [
        {"source": "translation", "reason": "matched=false"}
    ]
    assert payload["question"] == "May Alice vote in local elections?"
    assert "scenario" not in payload
