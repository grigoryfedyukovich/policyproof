"""Tests for the --refine-bundle feature in bench/arc_bench.py.

--refine-bundle DIR does everything --consume-bundle DIR does, then checks
two independent "this rule is possibly wrong" signals and, if either
fires, writes refine_car.prompt.txt + a placeholder refine_car.json + an
isolated dev-*_refine_car.zip carrying the EXISTING formalize_car.json
atoms plus the flagged rule_id(s)/reason(s) -- asking a model to revise
just those rules while leaving everything else unchanged. A no-op when
neither signal fires.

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
from app.dsl.ast import BOOL, Expr, ExprOp, PolicyModule, Rule, SymbolDecl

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


def _direct_implies(antecedent_id: str, consequent_id: str) -> Expr:
    return Expr(op=ExprOp.IMPLIES, antecedent=Expr.ref(antecedent_id), consequent=Expr.ref(consequent_id))


def _necessity(guard_id: str, outcome_id: str) -> Expr:
    return Expr(
        op=ExprOp.IMPLIES,
        antecedent=Expr(op=ExprOp.NOT, arg=Expr.ref(guard_id)),
        consequent=Expr(op=ExprOp.NOT, arg=Expr.ref(outcome_id)),
    )


# ---------------------------------------------------------------------------
# identify_refine_targets
# ---------------------------------------------------------------------------


def test_identify_refine_targets_empty_when_nothing_flagged(arc) -> None:
    module = PolicyModule(
        module_id="m",
        declarations=(SymbolDecl(symbol_id="b", name="B", sort=BOOL, description=""),),
        rules=(),
    )
    targets = arc.identify_refine_targets(module=module, conclusion_expr=Expr.ref("b"))
    assert targets == []


def test_identify_refine_targets_from_suspect_rule_ids(arc) -> None:
    module = PolicyModule(
        module_id="m",
        declarations=(SymbolDecl(symbol_id="b", name="B", sort=BOOL, description=""),),
        rules=(),
    )
    targets = arc.identify_refine_targets(
        module=module,
        conclusion_expr=Expr.ref("b"),
        suspect_rule_ids=("r1",),
        suspect_rule_reasons={"r1": "guard evaluated FALSE in the SAT model"},
    )
    assert len(targets) == 1
    assert targets[0]["rule_id"] == "r1"
    assert "SAT counterexample" in targets[0]["reason"]
    assert "guard evaluated FALSE" in targets[0]["reason"]


def test_identify_refine_targets_from_necessary_guard_abstain_beer_example(arc) -> None:
    """The over-broad "$3 alone suffices" rule must be named as a target
    when the necessity rule "buying requires 21+" is the one that caught
    the problem -- the necessity rule itself must NOT be listed.
    """
    module = PolicyModule(
        module_id="beer-broken",
        declarations=(
            SymbolDecl(symbol_id="a", name="A", sort=BOOL, description=""),
            SymbolDecl(symbol_id="m", name="M", sort=BOOL, description=""),
            SymbolDecl(symbol_id="b", name="B", sort=BOOL, description=""),
        ),
        rules=(
            Rule(rule_id="r-necessity-a", name="requires 21+", assertion=_necessity("a", "b")),
            Rule(rule_id="r-broken-sufficiency", name="[BROKEN] $3 alone suffices", assertion=_direct_implies("m", "b")),
        ),
    )
    targets = arc.identify_refine_targets(
        module=module,
        conclusion_expr=Expr.ref("b"),
        necessary_guard_abstain=True,
        guard_failures=["a (rule r-necessity-a → SATISFIABLE_BUT_NOT_ENTAILED; ...)"],
        necessary_guard_rule_ids=("r-necessity-a",),
    )
    rule_ids = {t["rule_id"] for t in targets}
    assert rule_ids == {"r-broken-sufficiency"}
    assert "over-broad" in targets[0]["reason"].lower()


def test_identify_refine_targets_combines_both_signals_without_duplicates(arc) -> None:
    module = PolicyModule(
        module_id="m",
        declarations=(
            SymbolDecl(symbol_id="a", name="A", sort=BOOL, description=""),
            SymbolDecl(symbol_id="b", name="B", sort=BOOL, description=""),
        ),
        rules=(
            Rule(rule_id="r-necessity-a", name="necessity", assertion=_necessity("a", "b")),
            Rule(rule_id="r-broken", name="broken", assertion=_direct_implies("a", "b")),
        ),
    )
    targets = arc.identify_refine_targets(
        module=module,
        conclusion_expr=Expr.ref("b"),
        suspect_rule_ids=("r-broken",),  # already flagged by the SAT-witness path
        suspect_rule_reasons={"r-broken": "premise/antecedent evaluated FALSE in the SAT model"},
        necessary_guard_abstain=True,
        guard_failures=["a (rule r-necessity-a → ...)"],
        necessary_guard_rule_ids=("r-necessity-a",),
    )
    # r-broken must appear exactly once even though both signals could name it.
    rule_ids = [t["rule_id"] for t in targets]
    assert rule_ids.count("r-broken") == 1
    assert "SAT counterexample" in dict((t["rule_id"], t["reason"]) for t in targets)["r-broken"]


# ---------------------------------------------------------------------------
# build_refine_car_prompt
# ---------------------------------------------------------------------------


def test_refine_car_prompt_names_the_contract(arc) -> None:
    prompt = arc.build_refine_car_prompt()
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
    )
    assert (bundle_dir / "refine_car.prompt.txt").exists()
    assert (bundle_dir / "refine_car.json").exists()
    zip_path = Path(pack["zip"])
    assert zip_path.exists()

    prompt_text = (bundle_dir / "refine_car.prompt.txt").read_text(encoding="utf-8")
    assert "is a UK resident" in prompt_text  # existing atoms are carried through
    assert "r1" in prompt_text
    assert "test reason" in prompt_text

    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "refine_car" in manifest["phases"]


def test_maybe_write_refine_bundle_is_a_no_op_when_nothing_flagged(arc, tmp_path, capsys) -> None:
    bundle_dir = _seed_bundle_dir(tmp_path)
    module = PolicyModule(
        module_id="m",
        declarations=(SymbolDecl(symbol_id="b", name="B", sort=BOOL, description=""),),
        rules=(),
    )
    result = arc.maybe_write_refine_bundle(
        bundle_dir,
        module=module,
        conclusion_expr=Expr.ref("b"),
        proposal_id="prop-1",
    )
    assert result is None
    assert not (bundle_dir / "refine_car.prompt.txt").exists()
    captured = capsys.readouterr()
    assert "nothing to refine" in captured.out.lower()


def test_maybe_write_refine_bundle_writes_pack_when_suspect_rule_flagged(arc, tmp_path) -> None:
    bundle_dir = _seed_bundle_dir(tmp_path)
    module = PolicyModule(
        module_id="m",
        declarations=(SymbolDecl(symbol_id="b", name="B", sort=BOOL, description=""),),
        rules=(),
    )
    result = arc.maybe_write_refine_bundle(
        bundle_dir,
        module=module,
        conclusion_expr=Expr.ref("b"),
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
