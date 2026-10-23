"""New policy repairs must not lose malformed grants/restrictions to salvage."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def arc():
    source = Path(__file__).resolve().parents[1] / "bench/arc_bench.py"
    spec = importlib.util.spec_from_file_location("arc_strict_repair", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rule():
    return {"kind": "mixed", "condition": {"expression": {"op": "and", "args": [
        {"op": "fact", "label": "permit current"}, {"op": "fact", "label": "trained"}]}},
        "action": {"label": "enter workshop", "modality": "may"}, "relation": "enables",
        "source_quote": "You may enter the workshop if your permit is current and you are trained."}


def malformed():
    atom = rule()
    atom["scope_quote"] = "Only trained people"
    return {"atoms": [atom]}


def files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("defect", ["scope", "unknown_field", "relation"])
def test_whole_submitted_car_is_rejected_without_compatibility_salvage(arc, monkeypatch, defect):
    atom = rule()
    if defect == "scope":
        atom["scope_quote"] = "Only trained people"
    elif defect == "unknown_field":
        atom["action"]["invented_field"] = "extra"
    else:
        atom.pop("relation")
    monkeypatch.setattr(arc, "_parse_formalize_car_payload", lambda *a: pytest.fail("compatibility parser reached"))
    with pytest.raises(arc.BenchConfigError, match="failed raw CAR schema validation"):
        arc._parse_refinement_car_payload({"atoms": [rule(), atom]})


def test_valid_boolean_car_remains_accepted(arc):
    parsed = arc._parse_refinement_car_payload({"atoms": [rule()]})
    assert len(parsed.atoms) == 1
    assert parsed.atoms[0].condition.expression.op == "and"


def test_legacy_initial_parsing_remains_separate_from_new_repair_acceptance(arc):
    atom = rule()
    atom["action"]["symbol_id"] = None  # old envelopes included this obsolete field
    raw = {"atoms": [atom]}
    assert arc._parse_formalize_car_payload(raw).atoms[0].action.label == "enter workshop"
    with pytest.raises(arc.BenchConfigError, match="raw CAR schema validation"):
        arc._parse_refinement_car_payload(raw)


def test_invalid_preview_does_not_replace_old_preview_or_emit_dependent_packs(arc, tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "formalize_car.json").write_text(json.dumps({"atoms": [rule()]}))
    (bundle / "refine_car.json").write_text(json.dumps(malformed()))
    (bundle / "refine_question.json").write_text('{"previous": true}')
    (bundle / ".refinement_preview").mkdir()
    (bundle / ".refinement_preview/retained.json").write_text('{"original": true}')
    before = files(bundle)
    monkeypatch.setattr(arc, "advance_frontier_bundle", lambda *a, **kw: pytest.fail("invalid policy advanced"))
    with pytest.raises(arc.BenchConfigError, match="scope_quote without represented"):
        arc.apply_refine_car_only(bundle, item_id="synthetic", formalize_mode="car_monolithic",
            scenario_text="", question_text="", proposal_id="p", document_id="d", span_id="s", norm_doc=None)
    assert files(bundle) == before


def test_invalid_batch_cannot_be_archived_as_noop_or_promoted(arc, tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    # Even a malformed reply identical to an older malformed base is not a valid no-op submission.
    for name in ["formalize_car.json", "refine_car.json"]:
        (bundle / name).write_text(json.dumps(malformed()))
    (bundle / "refine_action_identity.json").write_text('{"pending": true}')
    before = files(bundle)
    with pytest.raises(arc.BenchConfigError, match="failed raw CAR schema validation"):
        arc.apply_refine_all_bundle(bundle)
    assert files(bundle) == before


def test_old_preview_is_revalidated_against_raw_car_before_commit(arc, tmp_path, monkeypatch):
    live = tmp_path / "live"
    candidate = tmp_path / "candidate"
    live.mkdir()
    candidate.mkdir()
    (live / "formalize_car.json").write_text(json.dumps({"atoms": [rule()]}))
    (candidate / "formalize_car.json").write_text(json.dumps(malformed()))
    arc._ACTIVE_REFINEMENT_RUNTIME = SimpleNamespace(bundle=live)
    monkeypatch.setattr(arc, "_parse_formalize_car_payload", lambda *a: pytest.fail("invalid candidate was salvaged"))
    with pytest.raises(arc.BenchConfigError, match="failed raw CAR schema validation"):
        arc._validate_refinement_candidate(candidate, False, norm_doc=None, span_id="s",
            proposal_id="p", document_id="d", source_text="synthetic source")
