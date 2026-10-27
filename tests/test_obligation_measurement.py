import copy
import json
import sys
import zipfile
from pathlib import Path

import pytest
from app.llm.provider import FixtureStructuredOutputProvider
from app.translation import construct_service

from bench import construct_refinement as reviewed
from bench import obligation_measurement as controller
from bench import route_measurement as measurement
from bench.construct_controls import fixture as old_fixture
from bench.construct_review_controls import approved_review
from bench.obligation_controls import fact_fixture, fixture

ROOT = Path(__file__).resolve().parents[1]
COMPLETE = {"registered": True, "age": 20, "local": True, "active": True, "suspended": False}


def fill(source, destination, choose, mutate=None):
    with zipfile.ZipFile(source) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    frontier = json.loads(entries["frontier.json"])
    for task in frontier["tasks"]:
        value = choose(task)
        receipt = {
            "request_sha256": task["request_sha256"],
            "provider": "fixture",
            "model": "obligation-tests",
            "response": value.model_dump(mode="json") if hasattr(value, "model_dump") else value,
        }
        entries[task["task"] + "/response.json"] = json.dumps(receipt).encode()
    if mutate:
        mutate(entries, frontier)
    with zipfile.ZipFile(destination, "w") as z:
        for name, raw in entries.items():
            z.writestr(name, raw)


@pytest.fixture
def child(tmp_path):
    base = tmp_path / "corpus"
    base.mkdir()
    translations, proposals, rows = [], [], []
    for index, observed in enumerate(
        [COMPLETE, {k: v for k, v in COMPLETE.items() if k != "active"}]
    ):
        public, goal, policy, scenario = old_fixture(observed)
        rows.append(
            {
                "id": "control-" + str(index),
                "url": "shared",
                "question": public.question,
                "scenario": public.scenario,
                "not_answerable": False,
                "answers": [["yes", []]]
                if index == 0
                else [["yes", ["Participants may enter only with an active pass."]]],
                "evidences": ["PRIVATE_EVALUATOR_SENTINEL"],
            }
        )
        translations.append((goal, policy, scenario))
        proposals.append(fixture(observed))
    measurement.write(base / "dev.json", rows)
    measurement.write(
        base / "documents.json", [{"url": "shared", "contents": public.policy_text.split("\n")}]
    )
    first = tmp_path / "first"
    measurement.prepare(base, first, source_protocol=construct_service.PROTOCOL)
    measurement.advance(
        first,
        FixtureStructuredOutputProvider([v for t in translations for v in t]),
        {"model": "fixture"},
    )
    parent = tmp_path / "reviewed"
    reviewed.prepare(first, ROOT, parent)
    empty, returned = tmp_path / "old-review.zip", tmp_path / "old-filled.zip"
    reviewed.export(parent, empty)
    fill(empty, returned, lambda t: approved_review(translations[int(t["id"].split("-")[-1])][1]))
    reviewed.import_replies(parent, returned)
    reviewed.advance(parent)
    reviewed.score(parent)
    before = controller.snapshot(parent)
    out = tmp_path / "obligations"
    controller.prepare(parent, ROOT, out)
    assert controller.snapshot(parent) == before
    return parent, out, proposals


def test_document_deduplication_public_frontiers_and_unchanged_scoring_contract(child, tmp_path):
    parent, out, proposals = child
    before = controller.snapshot(parent)
    source, filled = tmp_path / "source.zip", tmp_path / "source-filled.zip"
    assert controller.export(out, source) == {"tasks": 1, "phases": {"source_obligations": 1}}
    with zipfile.ZipFile(source) as z:
        assert all(b"PRIVATE_EVALUATOR_SENTINEL" not in z.read(n) for n in z.namelist())
        task = json.loads(z.read("frontier.json"))["tasks"][0]
        request = json.loads(z.read(task["task"] + "/request.json"))
        assert set(request["payload"]) == {
            "policy_text",
            "source_sha256",
            "source_units",
            "source_outline",
        }
    with pytest.raises(ValueError, match="pending"):
        controller.score(out)
    fill(source, filled, lambda t: proposals[0][1])
    assert controller.import_replies(out, filled) == {"imported": 1, "schema_errors": []}
    controller.advance(out)
    assembly, filled_assembly = tmp_path / "assembly.zip", tmp_path / "assembly-filled.zip"
    assert controller.export(out, assembly) == {"tasks": 2, "phases": {"assembly": 2}}
    fill(assembly, filled_assembly, lambda t: proposals[int(t["id"].split("-")[-1])][2])
    controller.import_replies(out, filled_assembly)
    rows = controller.advance(out)
    assert [r["answer"] for r in rows] == ["yes", "conditional"]
    assert (out / "decision-freeze.json").exists()
    assert len(list((out / "items").glob("*/scenario.reused.json"))) == 2
    result = controller.score(out)
    assert result["tracks"]["unconditional_binary"]["binary"]["TP"] == 1
    assert result["tracks"]["conditional_binary"]["items"] == 1
    assert result["generation_provenance"]["distinct_documents"] == 1
    assert result["generation_provenance"]["admitted_phase_receipts"] == 5
    assert result["generation_provenance"]["reused_scenario_receipts"] == 2
    assert controller.snapshot(parent) == before
    final = controller.snapshot(out)
    controller.advance(out)
    controller.score(out)
    assert controller.snapshot(out) == final
    with pytest.raises(ValueError, match="frozen"):
        controller.import_replies(out, filled_assembly)
    assert controller.snapshot(out) == final


def test_one_invalid_shared_source_attempt_and_one_repair_preserve_every_item(child, tmp_path):
    _, out, proposals = child
    raw = proposals[0][1].model_dump(mode="json")
    raw["clauses"].pop()
    for wave, expected in [(0, "source_obligations"), (1, "source_repair")]:
        archive, filled = tmp_path / f"{wave}.zip", tmp_path / f"{wave}-filled.zip"
        assert controller.export(out, archive) == {"tasks": 1, "phases": {expected: 1}}
        fill(archive, filled, lambda task: raw)
        controller.import_replies(out, filled)
        rows = controller.advance(out)
    assert len(rows) == 2 and all(r["status"] == "error" for r in rows)
    assert len(list((out / "documents").glob("*/source_obligations.response.json"))) == 1
    assert len(list((out / "documents").glob("*/source_repair.response.json"))) == 1
    assert not controller.frontier(out)["tasks"]
    assert controller.score(out)["tracks"]["unconditional_binary"]["binary"]["ERROR"] == 1


@pytest.mark.parametrize("defect", ["prompt", "frame", "profile", "duplicate_json_key"])
def test_archive_preflight_is_atomic(child, tmp_path, defect):
    _, out, proposals = child
    source, invalid = tmp_path / "public.zip", tmp_path / "invalid.zip"
    controller.export(out, source)

    def mutate(entries, frontier):
        prefix = frontier["tasks"][0]["task"] + "/"
        if defect == "prompt":
            entries[prefix + "prompt.txt"] += b"changed"
        elif defect == "frame":
            value = json.loads(entries[prefix + "request.json"])
            value["payload"]["policy_text"] += "changed"
            entries[prefix + "request.json"] = json.dumps(value).encode()
        elif defect == "profile":
            value = json.loads(entries[prefix + "response.json"])
            value["model"] = ""
            entries[prefix + "response.json"] = json.dumps(value).encode()
        else:
            entries[prefix + "response.json"] = b'{"response": null, "response": {}}'

    fill(source, invalid, lambda t: proposals[0][1], mutate)
    before = controller.snapshot(out)
    with pytest.raises(ValueError):
        controller.import_replies(out, invalid)
    assert controller.snapshot(out) == before


def test_a_new_primitive_card_question_creates_only_a_real_new_grounding_dependency(
    child, tmp_path
):
    _, out, proposals = child
    source, filled = tmp_path / "source.zip", tmp_path / "source-filled.zip"
    controller.export(out, source)
    fill(source, filled, lambda t: proposals[0][1])
    controller.import_replies(out, filled)
    controller.advance(out)
    assembly, returned = tmp_path / "assembly.zip", tmp_path / "returned.zip"
    controller.export(out, assembly)

    def modified(task):
        raw = copy.deepcopy(proposals[int(task["id"].split("-")[-1])][2].model_dump(mode="json"))
        raw["policy"]["facts"][0]["observation_question"] += (
            " Use the newly bound factual question."
        )
        return raw

    fill(assembly, returned, modified)
    controller.import_replies(out, returned)
    controller.advance(out)
    tasks = controller.frontier(out)["tasks"]
    assert len(tasks) == 2 and {t["phase"] for t in tasks} == {"scenario"}
    assert not list((out / "items").glob("*/scenario.reused.json"))


def test_other_harnesses_cannot_mutate_the_new_child(child, tmp_path):
    _, out, _ = child
    before = controller.snapshot(out)
    for action in [
        lambda: measurement.advance(out),
        lambda: reviewed.advance(out),
        lambda: measurement.score(out),
    ]:
        with pytest.raises(ValueError):
            action()
    assert controller.snapshot(out) == before


def test_default_cli_shares_source_documents_and_binds_mode(tmp_path, monkeypatch):
    from bench.source_decision import main

    public, _, _, _ = fixture(COMPLETE)
    path = tmp_path / "public.json"
    path.write_text(
        json.dumps([{"id": str(i), **public.model_dump(mode="json")} for i in range(2)])
    )
    out = tmp_path / "default"
    args = ["source_decision", "--input", str(path), "--out", str(out), "--action", "prepare"]
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 0
    assert len(controller.read(out / "document-index.json")) == 1
    assert len(controller.frontier(out)["tasks"]) == 1
    before = controller.snapshot(out)
    monkeypatch.setattr(sys, "argv", [*args, "--answer-mode", "determinate"])
    with pytest.raises(SystemExit):
        main()
    assert controller.snapshot(out) == before
    monkeypatch.setattr(sys, "argv", [*args, "--protocol", "constructs-reviewed"])
    with pytest.raises(SystemExit):
        main()
    assert controller.snapshot(out) == before


def test_zero_card_grounding_is_journaled_and_the_shared_document_is_decision_frozen(tmp_path):
    public, catalog, proposal = fact_fixture()
    out = tmp_path / "facts"
    controller.prepare_public(
        [{"id": "fact-" + str(i), **public.model_dump(mode="json")} for i in range(2)], out
    )
    for wave, value in enumerate([catalog, proposal]):
        empty, filled = tmp_path / f"empty-{wave}.zip", tmp_path / f"filled-{wave}.zip"
        controller.export(out, empty)
        fill(empty, filled, lambda task, value=value: value)
        controller.import_replies(out, filled)
        controller.advance(out)
    assert [r["answer"] for r in controller.read(out / "progress.json")["rows"]] == ["yes", "yes"]
    assert not controller.frontier(out)["tasks"]
    assert len(list((out / "items").glob("*/scenario.automatic.json"))) == 2
    frozen = controller.read(out / "decision-freeze.json")["artifacts"]
    assert any(n.startswith("documents/") for n in frozen)
    assert any(n.startswith("returns/") for n in frozen)
    with pytest.raises(ValueError, match="no evaluation"):
        controller.score(out)
    path = next((out / "documents").glob("*/source_obligations.response.json"))
    path.write_text(path.read_text() + "\n")
    with pytest.raises(ValueError):
        controller.verify(out)
