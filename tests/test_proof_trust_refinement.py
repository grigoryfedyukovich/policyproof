from __future__ import annotations

import importlib.util
import json
import sys
import zipfile
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.dsl.ast import Expr  # noqa: E402


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location(
        "arc_bench_proof_trust", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


def _review_input():
    return {
        "question_text": "Can I opt out of VAT?",
        "scenario_text": "My turnover is below the threshold.",
        "policy_text": "You can ask HMRC to cancel your registration if turnover is below the threshold.",
        "question_kind": "YES_NO_PERMISSION",
        "target": {
            "proposition": "may ask HMRC to cancel your registration",
            "symbol_ids": ["may_cancel_registration"],
            "source_support": [],
            "lexical_relevance_ok": False,
            "lexically_irrelevant_symbol_ids": ["may_cancel_registration"],
        },
        "policy_rule_ids": ["r-001"],
        "background_axiom_ids": [],
        "core_rules": [{
            "rule_id": "r-001",
            "atom_index": 0,
            "atom": {"condition": {"label": "turnover below threshold"}, "action": {"label": "ask HMRC to cancel your registration", "modality": "may"}, "relation": "enables"},
            "compiled_rule": "RULE r-001\nASSERT turnover below threshold IMPLIES may cancel registration",
        }],
        "deterministic_diagnostics": {
            "core_risk_reasons": [],
            "lexical_relevance_ok": False,
            "lexically_irrelevant_symbol_ids": ["may_cancel_registration"],
        },
    }


def test_boolean_condition_rule_name_maps_to_compiler_convention(arc) -> None:
    atom = {
        "condition": {"expression": {"op": "fact", "label": "eligible"}},
        "action": {"label": "claim support", "modality": "may"},
        "relation": "enables",
    }
    assert arc._expected_rule_name(atom) == "Boolean condition / claim support"


def test_target_support_marks_modal_sibling_without_auto_rejecting(arc) -> None:
    support = arc._proof_trust_target_support(
        Expr(op="ref", symbol_id="may_refuse_payment"),
        source_candidates=["must_not_refuse_payment"],
        name_map={
            "may_refuse_payment": "may refuse payment",
            "must_not_refuse_payment": "must not refuse payment",
        },
    )
    assert support[0]["source_status"] == "modal_sibling"
    assert support[0]["source_family"][0]["symbol_id"] == "must_not_refuse_payment"


def test_review_requires_exact_core_rule_set(arc) -> None:
    with pytest.raises(arc.BenchConfigError, match="stale/unknown"):
        arc._validate_proof_trust_review(
            {
                "schema_version": "0.1",
                "target": {"verdict": "faithful", "evidence": "opt out of VAT", "reason": "paraphrase"},
                "core_reviews": [{"rule_id": "r-old", "verdict": "faithful", "evidence": "cancel your registration", "reason": "supported"}],
            },
            review_input=_review_input(),
        )


def test_non_exact_evidence_downgrades_both_target_and_core(arc) -> None:
    review = arc._validate_proof_trust_review(
        {
            "schema_version": "0.1",
            "target": {"verdict": "faithful", "evidence": "paraphrased question", "reason": "looks same"},
            "core_reviews": [{"rule_id": "r-001", "verdict": "faithful", "evidence": "paraphrased policy", "reason": "looks same"}],
        },
        review_input=_review_input(),
    )
    assert review["target"]["verdict"] == "uncertain"
    assert review["core_reviews"][0]["verdict"] == "uncertain"
    preview = arc.build_proof_trust_preview(review)
    assert preview["trusted"] is False
    assert preview["downgraded"] == 2


def test_trust_requires_faithful_target_and_every_core_rule(arc) -> None:
    trusted = arc._validate_proof_trust_review(
        {
            "schema_version": "0.1",
            "target": {"verdict": "faithful", "evidence": "opt out of VAT", "reason": "same cancellation action"},
            "core_reviews": [{"rule_id": "r-001", "verdict": "faithful", "evidence": "cancel your registration", "reason": "source-supported"}],
        },
        review_input=_review_input(),
    )
    assert arc.build_proof_trust_preview(trusted)["trusted"] is True

    untrusted = json.loads(json.dumps(trusted))
    untrusted["target"]["verdict"] = "mismatch"
    assert arc.build_proof_trust_preview(untrusted)["trusted"] is False

    untrusted = json.loads(json.dumps(trusted))
    untrusted["core_reviews"][0]["verdict"] = "unfaithful"
    assert arc.build_proof_trust_preview(untrusted)["trusted"] is False


def test_write_proof_trust_pack_is_isolated_and_gold_blind(arc, tmp_path) -> None:
    bd = tmp_path / "dev-x"
    bd.mkdir()
    (bd / "manifest.json").write_text('{"protocol":"test","phases":{}}', encoding="utf-8")
    pack = arc.write_refine_proof_trust_bundle(
        bd, review_input=_review_input(), proposal_id="proposal",
    )
    with zipfile.ZipFile(pack["zip"], "r") as zf:
        assert set(zf.namelist()) == {
            f"{arc.PROOF_TRUST_PHASE}.prompt.txt",
            f"{arc.PROOF_TRUST_PHASE}.json",
        }
        prompt = zf.read(f"{arc.PROOF_TRUST_PHASE}.prompt.txt").decode()
    assert "Can I opt out of VAT?" in prompt
    assert '"ground_truth"' not in prompt
    assert '"answer"' not in prompt
    assert "desired verdict" in prompt


def test_retire_unwritten_proof_trust_generation_archives_all_artifacts(arc, tmp_path) -> None:
    bd = tmp_path / "dev-x"
    bd.mkdir()
    for name in (
        f"{arc.PROOF_TRUST_PHASE}.json",
        f"{arc.PROOF_TRUST_PHASE}.prompt.txt",
        "proof_trust_preview.json",
    ):
        (bd / name).write_text("{}", encoding="utf-8")
    zp = arc._isolated_zip_path(bd, arc.PROOF_TRUST_PHASE)
    zp.write_text("zip", encoding="utf-8")

    arc._retire_unwritten_refine_fills(bd, set())

    assert not (bd / f"{arc.PROOF_TRUST_PHASE}.json").exists()
    assert not (bd / "proof_trust_preview.json").exists()
    assert not zp.exists()
    hist = bd / arc._REFINEMENT_HISTORY_DIR / "stale-proof-trust"
    generations = list(hist.glob("generation-*"))
    assert len(generations) == 1
    assert (generations[0] / f"{arc.PROOF_TRUST_PHASE}.json").exists()
