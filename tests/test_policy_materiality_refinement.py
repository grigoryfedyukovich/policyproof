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
        "arc_bench_policy_materiality", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


def _fragments():
    return [
        {
            "text": "You should get a VAT registration certificate within 30 working days.",
            "reason": "advisory timing text retained unsupported",
        },
        {
            "text": "You may ask HMRC to cancel your registration if your taxable turnover falls below the threshold.",
            "reason": "condition could not be represented faithfully",
        },
        {
            "text": "Unrelated navigation text.",
            "reason": "navigation",
        },
    ]


def test_source_classified_message_does_not_enter_the_policy_repair_frontier(arc):
    from app.translation.policy_overlap import classify_policy_overlap

    message = "The department will send you information about how to renew your licence."
    restriction = "You cannot renew your licence without approval."
    source = message + "\nBackground\n" + restriction
    fragments = [{"text": t, "reason": "unparsed"} for t in [message, restriction]]
    conclusion = Expr.ref("may_renew_licence")
    lexical = arc.unsupported_fragments_overlapping_query(fragments, "May I renew?", conclusion)
    assert lexical == [message, restriction]
    audit = classify_policy_overlap(lexical, policy_text=source,
                                   target_actions={"may_renew_licence": {"renew"}})
    candidates = arc.policy_materiality_review_candidates(
        fragments, audit["blocking_fragments"], policy_text=source,
        query_proposition="may renew licence", conclusion_expr=conclusion,
    )
    assert [c["fragment_text"] for c in candidates] == [restriction]


def test_candidates_include_only_current_overlap_and_bound_source_context(arc) -> None:
    policy = (
        "VAT registration.\n"
        "You should get a VAT registration certificate within 30 working days.\n"
        "You may ask HMRC to cancel your registration if your taxable turnover falls below the threshold.\n"
        "Unrelated navigation text.\n"
    )
    matches = [
        "You should get a VAT registration certificate within 30 working days.",
        "You may ask HMRC to cancel your registration if your taxable turnover falls below the threshold.",
    ]
    candidates = arc.policy_materiality_review_candidates(
        _fragments(),
        matches,
        policy_text=policy,
        query_proposition="may You ask HMRC to cancel your registration",
        conclusion_expr=Expr(op="ref", symbol_id="may_cancel_registration"),
    )
    assert len(candidates) == 2
    assert {c["fragment_text"] for c in candidates} == set(matches)
    assert all(c["candidate_id"].startswith("pm-") for c in candidates)
    assert all(c["query_symbol_ids"] == ["may_cancel_registration"] for c in candidates)
    assert all(c["fragment_text"] in c["source_context"] for c in candidates)


def test_review_requires_exact_current_candidate_set(arc) -> None:
    candidates = [{
        "candidate_id": "pm-current",
        "fragment_text": "Certificate timing text.",
        "fragment_reason": "timing",
        "source_context": "Certificate timing text.",
        "query_proposition": "may cancel registration",
        "query_symbol_ids": ["may_cancel_registration"],
    }]
    with pytest.raises(arc.BenchConfigError, match="stale/unknown"):
        arc._validate_policy_materiality_review(
            {
                "schema_version": "0.1",
                "decisions": [{
                    "candidate_id": "pm-old",
                    "relation": "unrelated",
                    "evidence": "Certificate timing text.",
                    "reason": "different event",
                }],
            },
            candidates,
        )


def test_non_exact_materiality_evidence_is_downgraded(arc) -> None:
    candidates = [{
        "candidate_id": "pm-current",
        "fragment_text": "Certificate timing text.",
        "fragment_reason": "timing",
        "source_context": "Certificate timing text.",
        "query_proposition": "may cancel registration",
        "query_symbol_ids": ["may_cancel_registration"],
    }]
    decisions = arc._validate_policy_materiality_review(
        {
            "schema_version": "0.1",
            "decisions": [{
                "candidate_id": "pm-current",
                "relation": "unrelated",
                "evidence": "Paraphrased timing text.",
                "reason": "different event",
            }],
        },
        candidates,
    )
    assert decisions[0]["relation"] == "uncertain"
    assert "exact substring" in decisions[0]["validation_warning"]


def test_preview_releases_gate_only_when_every_overlap_is_unrelated(arc) -> None:
    overlaps = ["certificate timing", "cancellation threshold"]
    decisions = [
        {
            "candidate_id": "a",
            "fragment_text": "certificate timing",
            "relation": "unrelated",
            "evidence": "certificate timing",
            "reason": "different event",
            "validation_warning": "",
        },
        {
            "candidate_id": "b",
            "fragment_text": "cancellation threshold",
            "relation": "representable_missing_rule",
            "evidence": "cancellation threshold",
            "reason": "material missing condition",
            "validation_warning": "",
        },
    ]
    preview = arc.build_policy_materiality_preview(overlaps, decisions)
    assert preview["ignored_unrelated"] == ["certificate timing"]
    assert preview["remaining_matches"] == ["cancellation threshold"]
    assert preview["representable_missing_rule"] == ["cancellation threshold"]
    assert preview["gate_released"] is False

    decisions[1] = {**decisions[1], "relation": "unrelated"}
    preview = arc.build_policy_materiality_preview(overlaps, decisions)
    assert preview["remaining_matches"] == []
    assert preview["gate_released"] is True


def test_affects_and_uncertain_remain_fail_closed(arc) -> None:
    overlaps = ["restriction", "unclear"]
    preview = arc.build_policy_materiality_preview(
        overlaps,
        [
            {"fragment_text": "restriction", "relation": "affects_query"},
            {"fragment_text": "unclear", "relation": "uncertain"},
        ],
    )
    assert preview["gate_released"] is False
    assert preview["remaining_matches"] == overlaps


def test_write_materiality_pack_is_isolated_and_has_no_question_or_gold(arc, tmp_path) -> None:
    bd = tmp_path / "dev-x"
    bd.mkdir()
    (bd / "manifest.json").write_text('{"protocol":"test","phases":{}}', encoding="utf-8")
    candidates = [{
        "candidate_id": "pm-1",
        "fragment_text": "You should get a registration certificate within 30 days.",
        "fragment_reason": "advisory timing",
        "source_context": "You should get a registration certificate within 30 days.",
        "query_proposition": "may cancel registration",
        "query_symbol_ids": ["may_cancel_registration"],
    }]
    pack = arc.write_refine_policy_materiality_bundle(
        bd, candidates=candidates, proposal_id="proposal",
    )
    with zipfile.ZipFile(pack["zip"], "r") as zf:
        assert set(zf.namelist()) == {
            f"{arc.POLICY_MATERIALITY_PHASE}.prompt.txt",
            f"{arc.POLICY_MATERIALITY_PHASE}.json",
        }
        prompt = zf.read(f"{arc.POLICY_MATERIALITY_PHASE}.prompt.txt").decode()
    assert "may cancel registration" in prompt
    assert '"question"' not in prompt
    assert '"gold"' not in prompt.lower()


def test_retire_unwritten_materiality_generation_archives_all_artifacts(arc, tmp_path) -> None:
    bd = tmp_path / "dev-x"
    bd.mkdir()
    for name in (
        f"{arc.POLICY_MATERIALITY_PHASE}.json",
        f"{arc.POLICY_MATERIALITY_PHASE}.prompt.txt",
        "policy_materiality_preview.json",
    ):
        (bd / name).write_text("{}", encoding="utf-8")
    zp = arc._isolated_zip_path(bd, arc.POLICY_MATERIALITY_PHASE)
    zp.write_text("zip", encoding="utf-8")

    arc._retire_unwritten_refine_fills(bd, set())

    assert not (bd / f"{arc.POLICY_MATERIALITY_PHASE}.json").exists()
    assert not (bd / "policy_materiality_preview.json").exists()
    assert not zp.exists()
    hist = bd / arc._REFINEMENT_HISTORY_DIR / "stale-policy-materiality"
    generations = list(hist.glob("generation-*"))
    assert len(generations) == 1
    assert (generations[0] / f"{arc.POLICY_MATERIALITY_PHASE}.json").exists()
