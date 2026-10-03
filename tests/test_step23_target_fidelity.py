from __future__ import annotations

import importlib.util
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.dsl.ast import Expr, Rule, SourceRef  # noqa: E402


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location(
        "arc_bench_step23", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


def _rule(action_label: str = "claim support") -> Rule:
    ant = Expr.ref("has_eligible")
    out = Expr.ref("may_claim_support")
    quote = "Eligible people may claim support."
    return Rule(
        rule_id="r-001",
        name=f"eligible / {action_label}",
        source_relation="enables",
        source_condition=ant,
        source_outcome=out,
        source_atom_index=0,
        source_quote=quote,
        source_transform="car:enables",
        assertion=Expr(op="implies", antecedent=ant, consequent=out),
        provenance=(SourceRef(span_id="span-source", start=0, end=len(quote) - 1),),
    )


def test_expected_rule_name_does_not_truncate_long_compiler_name(arc) -> None:
    action = "hand over management of the account " + ("with exact scope " * 8)
    atom = {
        "condition": {"label": "eligible"},
        "action": {"label": action, "modality": "may"},
        "relation": "enables",
    }
    expected = f"eligible / {action}"
    assert len(expected) > 80
    assert arc._expected_rule_name(atom) == expected


def test_core_provenance_is_deterministic_and_trusted_when_atom_matches(arc) -> None:
    rule = _rule()
    atom = {
        "condition": {"label": "eligible"},
        "action": {"label": "claim support", "modality": "may"},
        "relation": "enables",
    }
    provenance = arc.build_core_provenance_lineage(
        core_rules=[{
            "rule_id": "r-001",
            "atom_index": 0,
            "atom": atom,
            "compiled_rule": "RULE r-001",
        }],
        rules_by_id={"r-001": rule},
        name_map={"has_eligible": "eligible", "may_claim_support": "may claim support"},
        policy_text="Eligible people may claim support.",
    )
    assert provenance["trusted"] is True
    assert provenance["mapped"] == 1
    assert provenance["trusted_rules"] == 1
    assert provenance["failures"] == 0
    assert provenance["core_rules"][0]["source_provenance"][0]["span_id"] == "span-source"


def test_core_provenance_fails_closed_on_mapping_mismatch(arc) -> None:
    rule = _rule()
    atom = {
        "condition": {"label": "different condition"},
        "action": {"label": "claim support", "modality": "may"},
        "relation": "enables",
    }
    provenance = arc.build_core_provenance_lineage(
        core_rules=[{"rule_id": "r-001", "atom_index": 0, "atom": atom, "compiled_rule": "x"}],
        rules_by_id={"r-001": rule},
        name_map=None,
        policy_text="Eligible people may claim support.",
    )
    assert provenance["trusted"] is False
    assert "CAR atom name does not match compiled rule name" in provenance["core_rules"][0]["failures"]


def test_scope_cues_expose_embedded_normative_scope_without_auto_deciding(arc) -> None:
    cues = arc._target_scope_cues(
        "hand over management of the account - only the regulator can appoint a successor"
    )
    assert any("-" in cue or "only" in cue.lower() for cue in cues)


def _target_input(arc):
    return arc.build_target_fidelity_input(
        module=SimpleNamespace(rules=(), declarations=()),
        conclusion_expr=Expr.ref("may_transfer_account"),
        question_text="Can I transfer the account to my brother?",
        scenario_text="My brother has agreed to take responsibility.",
        policy_text="You must not transfer the account - only the regulator can appoint a successor.",
        question_kind="YES_NO_PERMISSION",
        name_map={
            "may_transfer_account": "may transfer the account - only the regulator can appoint a successor",
            "must_not_transfer_account": "must not transfer the account - only the regulator can appoint a successor",
        },
        source_candidates=["must_not_transfer_account"],
        lexical_relevance_ok=True,
        lexical_irrelevant_sids=[],
    )


def test_target_input_separates_modal_family_and_scope_features(arc) -> None:
    review_input = _target_input(arc)
    symbol = review_input["target"]["symbols"][0]
    assert symbol["source_status"] == "modal_sibling"
    assert symbol["base_action"].startswith("transfer the account")
    assert symbol["scope_cues"]
    assert symbol["source_family_details"][0]["symbol_id"] == "must_not_transfer_account"


def test_target_review_requires_exact_question_and_policy_evidence(arc) -> None:
    review_input = _target_input(arc)
    reviewed = arc._validate_target_fidelity_review(
        {
            "schema_version": "0.1",
            "verdict": "faithful",
            "question_evidence": "paraphrased question",
            "policy_evidence": "paraphrased policy",
            "reason": "looks close",
            "dimensions": {},
        },
        review_input=review_input,
    )
    assert reviewed["verdict"] == "uncertain"
    assert len(reviewed["validation_warnings"]) == 2


def test_step23_release_requires_materiality_provenance_and_faithful_target(arc) -> None:
    provenance = {"trusted": True}
    review = {"verdict": "faithful"}
    assert arc.build_step23_release_preview(
        materiality_gate_released=True,
        provenance=provenance,
        target_review=review,
    )["release_allowed"] is True
    assert arc.build_step23_release_preview(
        materiality_gate_released=True,
        provenance={"trusted": False},
        target_review=review,
    )["release_allowed"] is False
    assert arc.build_step23_release_preview(
        materiality_gate_released=True,
        provenance=provenance,
        target_review={"verdict": "mismatch"},
    )["release_allowed"] is False


def test_step24_release_requires_core_semantic_and_structural_target(arc) -> None:
    base = dict(materiality_gate_released=True, provenance={"trusted": True})
    assert arc.build_step23_release_preview(
        **base, target_structural_trusted=True, core_semantic_trusted=True,
    )["release_allowed"] is True
    assert arc.build_step23_release_preview(
        **base, target_structural_trusted=False, core_semantic_trusted=True,
    )["release_allowed"] is False
    assert arc.build_step23_release_preview(
        **base, target_structural_trusted=True, core_semantic_trusted=False,
    )["release_allowed"] is False


def test_deterministic_target_structure_blocks_scope_contaminated_action(arc) -> None:
    module = SimpleNamespace(rules=(), declarations=())
    result = arc.deterministic_target_structure_audit(
        module=module,
        conclusion_expr=Expr.ref("may_transfer"),
        source_candidates=["must_not_transfer"],
        name_map={
            "may_transfer": "may hand over management - only the court can appoint a deputy",
            "must_not_transfer": "must not hand over management - only the court can appoint a deputy",
        },
    )
    assert result["trusted"] is False
    assert any("embedded scope" in reason for reason in result["reasons"])


def test_target_fidelity_pack_is_isolated_and_gold_blind(arc, tmp_path) -> None:
    bd = tmp_path / "dev-x"
    bd.mkdir()
    (bd / "manifest.json").write_text('{"protocol":"test","phases":{}}', encoding="utf-8")
    pack = arc.write_refine_target_fidelity_bundle(
        bd,
        review_input=_target_input(arc),
        proposal_id="proposal",
    )
    with zipfile.ZipFile(pack["zip"], "r") as zf:
        assert set(zf.namelist()) == {
            f"{arc.TARGET_FIDELITY_PHASE}.prompt.txt",
            f"{arc.TARGET_FIDELITY_PHASE}.json",
        }
        prompt = zf.read(f"{arc.TARGET_FIDELITY_PHASE}.prompt.txt").decode()
    assert "Can I transfer the account to my brother?" in prompt
    assert '"ground_truth"' not in prompt
    assert '"answer"' not in prompt
    assert "desired verdict" in prompt


def test_retire_unwritten_target_fidelity_archives_generation(arc, tmp_path) -> None:
    bd = tmp_path / "dev-x"
    bd.mkdir()
    for name in (
        f"{arc.TARGET_FIDELITY_PHASE}.json",
        f"{arc.TARGET_FIDELITY_PHASE}.prompt.txt",
        "target_fidelity_preview.json",
    ):
        (bd / name).write_text("{}", encoding="utf-8")
    zp = arc._isolated_zip_path(bd, arc.TARGET_FIDELITY_PHASE)
    zp.write_text("zip", encoding="utf-8")

    arc._retire_unwritten_refine_fills(bd, set())

    assert not (bd / f"{arc.TARGET_FIDELITY_PHASE}.json").exists()
    assert not (bd / "target_fidelity_preview.json").exists()
    assert not zp.exists()
    hist = bd / arc._REFINEMENT_HISTORY_DIR / "stale-target-fidelity"
    generations = list(hist.glob("generation-*"))
    assert len(generations) == 1


def test_core_semantic_bundle_requires_all_faithful_exact_evidence(arc, tmp_path) -> None:
    bd = tmp_path / "dev-core"
    bd.mkdir()
    current = {"atoms": [{"condition": {"label": "eligible"}, "action": {"label": "claim", "modality": "may"}, "relation": "enables"}]}
    (bd / "formalize_car.json").write_text(__import__("json").dumps(current), encoding="utf-8")
    faithful = {
        "reviews": [{"rule_id": "r-001", "verdict": "faithful", "evidence": "may claim", "issue": ""}],
        "atoms": current["atoms"],
    }
    (bd / "core_check.json").write_text(__import__("json").dumps(faithful), encoding="utf-8")
    got = arc.core_semantic_faithfulness_from_bundle(
        bd, required_rule_ids=["r-001"], policy_text="Eligible people may claim support.",
    )
    assert got["trusted"] is True

    faithful["reviews"][0]["verdict"] = "uncertain"
    (bd / "core_check.json").write_text(__import__("json").dumps(faithful), encoding="utf-8")
    got = arc.core_semantic_faithfulness_from_bundle(
        bd, required_rule_ids=["r-001"], policy_text="Eligible people may claim support.",
    )
    assert got["trusted"] is False
