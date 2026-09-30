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

spec = importlib.util.spec_from_file_location("arc_bench_phase2_compat", _REPO_ROOT / "bench" / "arc_bench.py")
arc = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(arc)


def _vocab(*ids: str) -> dict:
    return {
        "enums": [],
        "symbols": [
            {
                "symbol_id": sid,
                "name": sid,
                "sort": {"kind": "Bool", "enum_id": None},
                "description": f"Whether {sid}.",
                "aliases": [],
            }
            for sid in ids
        ],
        "aliases": [],
        "groups": [],
    }


def _write_prompt(path: Path, phase: str, payload: dict, *, system: str = "old instructions") -> None:
    combined = f"{system}\n\nINPUT:\n{json.dumps(payload, ensure_ascii=False)}"
    path.write_text(
        f"# Phase: {phase}\n"
        f"# Isolated pack: test\n"
        f"{'=' * 72}\n\n"
        f"{combined}\n",
        encoding="utf-8",
    )


def _scenario_payload(policy_hash: str, *symbols: str) -> dict:
    return {
        "translator_id": "arc_bench_t0",
        "policy_model_id": "m",
        "policy_semantic_hash": policy_hash,
        "scenario": "The child has lived with me for three years.",
        "policy_vocabulary": _vocab(*symbols),
    }


def test_phase2_prompt_hash_mismatch_is_not_a_preflight_hard_error(tmp_path: Path) -> None:
    for phase in ("formalize_car", "scenario", "question"):
        (tmp_path / f"{phase}.json").write_text('{"filled": true}', encoding="utf-8")
        (tmp_path / f"{phase}.prompt.txt").write_text(f"actual-{phase}", encoding="utf-8")
    manifest = {
        "protocol": arc._BUNDLE_PROTOCOL,
        "phases": {
            "formalize_car": {"prompt_sha256": arc._sha256_text("actual-formalize_car")},
            "scenario": {"prompt_sha256": arc._sha256_text("different-scenario")},
            "question": {"prompt_sha256": arc._sha256_text("different-question")},
        },
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    # Scenario/question byte hashes are only an audit signal now. Semantic
    # compatibility is checked later when the current Phase-2 payload exists.
    arc.assert_consume_ready(tmp_path)


def test_formalize_prompt_hash_mismatch_remains_strict(tmp_path: Path) -> None:
    for phase in ("formalize_car", "scenario", "question"):
        (tmp_path / f"{phase}.json").write_text('{"filled": true}', encoding="utf-8")
        (tmp_path / f"{phase}.prompt.txt").write_text(f"actual-{phase}", encoding="utf-8")
    manifest = {
        "protocol": arc._BUNDLE_PROTOCOL,
        "phases": {
            phase: {"prompt_sha256": arc._sha256_text(f"different-{phase}")}
            for phase in ("formalize_car", "scenario", "question")
        },
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(arc.BenchConfigError, match="formalize_car.prompt.txt hash mismatch"):
        arc.assert_consume_ready(tmp_path)


def test_scenario_fill_survives_identity_change_and_unused_vocab_removal(tmp_path: Path) -> None:
    old = _scenario_payload("old-hash", "fact_kept", "unused_removed")
    current = _scenario_payload("new-hash", "fact_kept")
    _write_prompt(tmp_path / "scenario.prompt.txt", "scenario", old)
    response = {
        "schema_version": "0.2",
        "translator_id": "arc_bench_t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "old-hash",
        "premise": {"op": "ref", "symbol_id": "fact_kept"},
        "group_instantiations": [],
        "ambiguities": [],
        "unsupported_fragments": [],
    }

    rebound = json.loads(arc._assert_phase2_fill_compatible(
        tmp_path,
        phase="scenario",
        current_payload=current,
        response_content=json.dumps(response),
    ))
    assert rebound["policy_semantic_hash"] == "new-hash"
    assert rebound["premise"]["symbol_id"] == "fact_kept"


def test_scenario_fill_survives_unused_vocab_addition(tmp_path: Path) -> None:
    old = _scenario_payload("old-hash", "fact_kept")
    current = _scenario_payload("new-hash", "fact_kept", "new_possible_fact")
    _write_prompt(tmp_path / "scenario.prompt.txt", "scenario", old)
    response = {
        "schema_version": "0.2",
        "translator_id": "arc_bench_t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "old-hash",
        "premise": {"op": "ref", "symbol_id": "fact_kept"},
        "group_instantiations": [],
        "ambiguities": [],
        "unsupported_fragments": [],
    }

    rebound = json.loads(arc._assert_phase2_fill_compatible(
        tmp_path,
        phase="scenario",
        current_payload=current,
        response_content=json.dumps(response),
    ))
    assert rebound["premise"]["symbol_id"] == "fact_kept"
    assert rebound["policy_semantic_hash"] == "new-hash"


def test_scenario_fill_rejected_when_used_symbol_disappears(tmp_path: Path) -> None:
    old = _scenario_payload("old-hash", "fact_kept")
    current = _scenario_payload("new-hash", "other_fact")
    _write_prompt(tmp_path / "scenario.prompt.txt", "scenario", old)
    response = {
        "schema_version": "0.2",
        "translator_id": "arc_bench_t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "old-hash",
        "premise": {"op": "ref", "symbol_id": "fact_kept"},
        "group_instantiations": [],
        "ambiguities": [],
        "unsupported_fragments": [],
    }

    with pytest.raises(arc.BenchConfigError, match="fact_kept"):
        arc._assert_phase2_fill_compatible(
            tmp_path,
            phase="scenario",
            current_payload=current,
            response_content=json.dumps(response),
        )


def _question_payload(policy_hash: str) -> dict:
    return {
        "translator_id": "arc_bench_t0",
        "policy_model_id": "m",
        "policy_semantic_hash": policy_hash,
        "question": "May I apply?",
        "outcome_candidates": ["may_apply"],
        "outcome_modal_families": [{
            "action_stem": "apply",
            "action_name": "apply",
            "source_symbols": ["may_apply"],
            "query_symbols": {
                "permission": "may_apply",
                "obligation": "must_apply",
                "prohibition": "must_not_apply",
            },
        }],
        "outcome_candidate_rules": {"may_apply": ["RULE r1"]},
        "policy_vocabulary": _vocab("may_apply"),
    }


def test_question_fill_survives_prompt_wording_and_identity_change(tmp_path: Path) -> None:
    old = _question_payload("old-hash")
    current = _question_payload("new-hash")
    _write_prompt(tmp_path / "question.prompt.txt", "question", old, system="old question contract")
    response = {
        "schema_version": "0.2",
        "translator_id": "arc_bench_t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "old-hash",
        "question_kind": "YES_NO_PERMISSION",
        "matched": True,
        "conclusion": {"op": "ref", "symbol_id": "may_apply"},
        "ambiguities": [],
        "unsupported_fragments": [],
    }

    rebound = json.loads(arc._assert_phase2_fill_compatible(
        tmp_path,
        phase="question",
        current_payload=current,
        response_content=json.dumps(response),
    ))
    assert rebound["policy_semantic_hash"] == "new-hash"
    assert rebound["conclusion"]["symbol_id"] == "may_apply"


def test_question_fill_survives_unrelated_candidate_addition_and_rule_changes(tmp_path: Path) -> None:
    old = _question_payload("old-hash")
    current = _question_payload("new-hash")
    current["outcome_candidates"].append("may_new_unrelated")
    current["outcome_candidate_rules"]["may_new_unrelated"] = ["RULE new"]
    current["outcome_candidate_rules"]["may_apply"] = ["RULE r1 with changed antecedent"]
    current["policy_vocabulary"] = _vocab("may_apply", "may_new_unrelated")
    _write_prompt(tmp_path / "question.prompt.txt", "question", old)
    response = {
        "schema_version": "0.2",
        "translator_id": "arc_bench_t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "old-hash",
        "question_kind": "YES_NO_PERMISSION",
        "matched": True,
        "conclusion": {"op": "ref", "symbol_id": "may_apply"},
        "ambiguities": [],
        "unsupported_fragments": [],
    }

    rebound = json.loads(arc._assert_phase2_fill_compatible(
        tmp_path,
        phase="question",
        current_payload=current,
        response_content=json.dumps(response),
    ))
    assert rebound["conclusion"]["symbol_id"] == "may_apply"
    assert rebound["policy_semantic_hash"] == "new-hash"


def test_question_fill_rejected_when_used_target_disappears(tmp_path: Path) -> None:
    old = _question_payload("old-hash")
    current = _question_payload("new-hash")
    current["outcome_candidates"] = ["may_other"]
    current["outcome_modal_families"] = []
    current["outcome_candidate_rules"] = {"may_other": ["RULE other"]}
    current["policy_vocabulary"] = _vocab("may_other")
    _write_prompt(tmp_path / "question.prompt.txt", "question", old)
    response = {
        "schema_version": "0.2",
        "translator_id": "arc_bench_t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "old-hash",
        "question_kind": "YES_NO_PERMISSION",
        "matched": True,
        "conclusion": {"op": "ref", "symbol_id": "may_apply"},
        "ambiguities": [],
        "unsupported_fragments": [],
    }

    with pytest.raises(arc.BenchConfigError, match="may_apply"):
        arc._assert_phase2_fill_compatible(
            tmp_path,
            phase="question",
            current_payload=current,
            response_content=json.dumps(response),
        )


def test_unmatched_question_requires_same_policy_identity(tmp_path: Path) -> None:
    old = _question_payload("old-hash")
    current = _question_payload("new-hash")
    _write_prompt(tmp_path / "question.prompt.txt", "question", old)
    response = {
        "schema_version": "0.2",
        "translator_id": "arc_bench_t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "old-hash",
        "question_kind": "YES_NO_PERMISSION",
        "matched": False,
        "conclusion": {"op": "bool", "value": False},
        "ambiguities": [],
        "unsupported_fragments": ["No suitable sink."],
    }

    with pytest.raises(arc.BenchConfigError, match="semantically different question INPUT"):
        arc._assert_phase2_fill_compatible(
            tmp_path,
            phase="question",
            current_payload=current,
            response_content=json.dumps(response),
        )
