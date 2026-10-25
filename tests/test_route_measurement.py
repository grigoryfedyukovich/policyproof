"""Frozen generation and condition projection; all examples are synthetic."""
import copy
import json
import zipfile

import pytest
from app.llm.provider import FixtureStructuredOutputProvider
from app.translation.condition_sources import (
    project_source_answers,
    units_from_contents,
    validate_units,
)
from app.translation.conditional_answers import decide_routes
from app.translation.decision import Citation

from bench import route_measurement as measurement
from bench.route_controls import fixture


def test_only_residual_conditions_are_exported_and_polarity_remains_logical():
    public, goal, theory, situation = fixture("shared_requirement", {"a": True})
    result = decide_routes(public, goal, theory, situation)
    projection = project_source_answers(public, goal, theory, situation, result,
                                         units_from_contents(public.policy_text.split("\n")))
    assert projection["answers"] == [["no", ["Submission requires C."]], ["yes", ["Submission requires C."]]]
    assert projection["complete"]
    assert all("An applicant with A may submit." not in cs for _, cs in projection["answers"])
    assert projection["groups"][0]["logical_condition"] != projection["groups"][1]["logical_condition"]


def test_alternative_routes_merge_as_disjunction_without_duplicate_answers():
    public, goal, theory, situation = fixture("alternatives", {})
    result = decide_routes(public, goal, theory, situation)
    assert len(result["conditional_branches"]) == 3
    projection = project_source_answers(public, goal, theory, situation, result,
                                         units_from_contents(public.policy_text.split("\n")))
    assert [a for a, _ in projection["answers"]] == ["no", "yes"]
    assert len(projection["answers"][1][1]) == 2
    assert projection["groups"][1]["logical_condition"]["op"] == "or"


def test_unmapped_source_provenance_does_not_become_an_unconditional_answer():
    public, goal, theory, situation = fixture("open_grant", {})
    result = decide_routes(public, goal, theory, situation)
    result["conditional_branches"][0]["source_evidence"] = []
    projection = project_source_answers(public, goal, theory, situation, result,
                                         units_from_contents(public.policy_text.split("\n")))
    assert not projection["complete"] and not projection["answers"]
    assert projection["unmapped"]


def test_condition_projection_is_bound_to_original_inputs():
    public, goal, theory, situation = fixture("open_grant", {"a": True})
    result = decide_routes(public, goal, theory, situation)
    with pytest.raises(ValueError, match="not bound"):
        project_source_answers(public.model_copy(update={"question": "Changed question"}), goal, theory, situation,
                               result, units_from_contents(public.policy_text.split("\n")))


def test_source_units_preserve_html_and_require_full_ordered_coverage():
    contents = ["<h1>Policy</h1>", "<p>A &amp; B</p>"]
    text = "\n".join(contents)
    units = units_from_contents(contents)
    validate_units(text, units)
    assert [u.quote for u in units] == contents
    with pytest.raises(ValueError):
        validate_units(text, units[:1])
    with pytest.raises(ValueError):
        validate_units(text, (Citation(start=1, end=2, quote="x"),))


@pytest.fixture
def run(tmp_path):
    base = tmp_path / "corpus"
    base.mkdir()
    rows, docs, translations = [], [], []
    for i, family in enumerate(("open_grant", "shared_requirement")):
        public, goal, theory, situation = fixture(family, {"a": True})
        answers = [["yes", []]] if i == 0 else [["yes", ["Submission requires C."]], ["no", ["Submission requires C."]]]
        rows.append({"id": f"example-{i}", "url": str(i), "question": public.question,
                     "scenario": public.scenario, "not_answerable": False, "answers": answers,
                     "evidences": ["EVALUATION_ONLY_SENTINEL"]})
        docs.append({"url": str(i), "contents": public.policy_text.split("\n")})
        translations.append((goal, theory, situation))
    rows.append({**rows[0], "id": "not-binary", "answers": [["cat", []]]})
    measurement.write(base / "dev.json", rows)
    measurement.write(base / "documents.json", docs)
    out = tmp_path / "run"
    measurement.prepare(base, out)
    return base, out, translations


def test_frozen_live_first_pass_scores_tracks_and_never_regenerates_terminal_items(run):
    _, out, translations = run
    provider = FixtureStructuredOutputProvider([value for row in translations for value in row])
    rows = measurement.advance(out, provider, {"model": "fixture"})
    assert [r["answer"] for r in rows] == ["yes", "conditional"]
    report = measurement.score(out)
    assert report["tracks"]["unconditional_binary"]["binary"]["TP"] == 1
    assert report["tracks"]["conditional_binary"]["metrics"]["EM_with_conditions"] == 1
    assert report["tracks"]["conditional_binary"]["outcomes"] == {"conditional": 1}
    assert report["frozen_decisions"]["decisions_frozen_before_scoring"]
    before = copy.deepcopy(rows)
    assert measurement.advance(out, FixtureStructuredOutputProvider([]), {"model": "fixture"}) == before
    assert measurement.score(out) == report


def fill(archive, target, values):
    with zipfile.ZipFile(archive) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    frontier = json.loads(entries["frontier.json"])
    for task, value in zip(frontier["tasks"], values, strict=True):
        entries[task["task"] + "/response.json"] = json.dumps({
            "request_sha256": task["request_sha256"], "model": "synthetic-builder", "provider": "fixture",
            "response": value.model_dump(mode="json")}).encode()
    with zipfile.ZipFile(target, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)


def test_offline_frontiers_are_label_free_and_dependency_bound(run, tmp_path):
    _, out, translations = run
    for wave in range(3):
        measurement.advance(out)
        with pytest.raises(ValueError, match="pending"):
            measurement.score(out)
        archive, returned = tmp_path / f"wave-{wave}.zip", tmp_path / f"filled-{wave}.zip"
        assert measurement.export(out, archive)["tasks"] == 2
        with zipfile.ZipFile(archive) as z:
            assert all(b"EVALUATION_ONLY_SENTINEL" not in z.read(n) for n in z.namelist())
        fill(archive, returned, [t[wave] for t in translations])
        assert measurement.import_replies(out, returned) == {"imported": 2}
    measurement.advance(out)
    assert measurement.score(out)["tracks"]["conditional_binary"]["metrics"]["exact_answers_and_conditions"] == 1


def test_frozen_inputs_manifest_and_results_cannot_change(run):
    _, out, translations = run
    measurement.advance(out, FixtureStructuredOutputProvider([v for row in translations for v in row]), {"model": "fixture"})
    path = out / "items/example-0/result.json"
    original = path.read_bytes()
    result = measurement.read(path)
    result["answer"] = "no"
    measurement.write(path, result)
    with pytest.raises(ValueError, match="result changed"):
        measurement.verify(out)
    path.write_bytes(original)
    manifest = measurement.read(out / "run.json")
    manifest["support_reviews"] = 1
    measurement.write(out / "run.json", manifest)
    with pytest.raises(ValueError, match="identity changed"):
        measurement.verify(out)


def test_incomplete_tasks_are_not_counted_as_abstention_and_settings_cannot_drift(run):
    _, out, translations = run
    measurement.advance(out)
    with pytest.raises(ValueError, match="pending"):
        measurement.score(out)
    measurement.advance(out, FixtureStructuredOutputProvider([v for row in translations for v in row]), {"model": "fixture"})
    with pytest.raises(ValueError, match="settings changed"):
        measurement.advance(out, FixtureStructuredOutputProvider([]), {"model": "other"})


def test_generation_does_not_parse_evaluator_annotations(run, monkeypatch):
    _, out, _ = run
    original = measurement.read
    def restricted(path):
        if "evaluation" in str(path):
            raise AssertionError("generation parsed evaluation annotations")
        return original(path)
    monkeypatch.setattr(measurement, "read", restricted)
    assert all(r["status"] == "pending" for r in measurement.advance(out))


def test_finished_prompt_and_response_inventory_is_frozen_before_scoring(run):
    _, out, translations = run
    measurement.advance(out, FixtureStructuredOutputProvider([v for row in translations for v in row]), {"model": "fixture"})
    path = out / "items/example-0/goal.prompt.txt"
    path.write_text(path.read_text() + "\nChanged after generation.")
    with pytest.raises(ValueError, match="decision artifacts changed"):
        measurement.score(out)


def test_nonbinary_ids_are_excluded_explicitly_not_scored_as_abstention(run, tmp_path):
    base, out, _ = run
    manifest = measurement.verify(out)
    assert manifest["ids"] == ["example-0", "example-1"]
    assert manifest["dataset"]["original_track_counts"]["other_answer_types"] == 1
    with pytest.raises(ValueError, match="binary tracks"):
        measurement.prepare(base, tmp_path / "invalid", ["not-binary"])
    assert not (tmp_path / "invalid").exists()


def test_disabled_provider_records_not_run_without_an_accuracy_result(run):
    import os
    import subprocess
    import sys
    from pathlib import Path
    _, out, _ = run
    env = {**os.environ, "POLICYPROOF_LLM_PROVIDER": "disabled"}
    result = subprocess.run([sys.executable, "bench/route_measurement.py", "--action", "run", "--out", str(out)],
                            cwd=Path(__file__).parents[1], env=env, capture_output=True, text=True)
    assert result.returncode == 2
    assert measurement.read(out / "blocked.json")["model_calls"] == 0
    assert not (out / "scores.json").exists()


def test_invalid_first_reply_is_recorded_as_error_and_valid_items_advance(run, tmp_path):
    _, out, translations = run
    measurement.advance(out)
    archive, returned = tmp_path / "goals.zip", tmp_path / "returned.zip"
    measurement.export(out, archive)
    fill(archive, returned, [t[0] for t in translations])
    with zipfile.ZipFile(returned) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    first = json.loads(entries["frontier.json"])["tasks"][0]["task"] + "/response.json"
    raw = json.loads(entries[first])
    raw["response"]["unexpected"] = "invalid schema"
    entries[first] = json.dumps(raw).encode()
    with zipfile.ZipFile(returned, "w") as z:
        for n, v in entries.items():
            z.writestr(n, v)
    imported = measurement.import_replies(out, returned)
    assert imported["imported"] == 2 and len(imported["validation_errors"]) == 1
    rows = measurement.advance(out)
    assert rows[0]["status"] == "error"
    assert rows[1]["status"] == "pending" and rows[1]["phase"] == "policy"
    # A corrected reply cannot replace the first measurement attempt.
    corrected = tmp_path / "corrected.zip"
    fill(archive, corrected, [t[0] for t in translations])
    with pytest.raises(ValueError, match="replace an existing"):
        measurement.import_replies(out, corrected)


def test_imported_reply_cannot_be_edited_before_advance(run, tmp_path):
    _, out, translations = run
    measurement.advance(out)
    archive, returned = tmp_path / "goals.zip", tmp_path / "returned.zip"
    measurement.export(out, archive)
    fill(archive, returned, [t[0] for t in translations])
    measurement.import_replies(out, returned)
    path = out / "items/example-0/goal.response.json"
    value = measurement.read(path)
    value["model"] = "changed after import"
    measurement.write(path, value)
    with pytest.raises(ValueError, match="imported first-pass response changed"):
        measurement.advance(out)
