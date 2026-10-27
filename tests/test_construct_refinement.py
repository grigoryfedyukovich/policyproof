"""Frozen child journals, clean frontiers and finite dependency consumption."""

import copy
import json
import zipfile
from pathlib import Path

import pytest
from app.llm.provider import FixtureStructuredOutputProvider
from app.translation import construct_service
from app.translation.decision import fingerprint

from bench import construct_refinement as controller
from bench import route_measurement as measurement
from bench.construct_controls import fixture
from bench.construct_review_controls import approved_review

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def run(tmp_path):
    base = tmp_path / "corpus"
    base.mkdir()
    rows, documents, translations = [], [], []
    for index, observations in enumerate(
        [
            {"registered": True, "age": 20, "local": True, "active": True, "suspended": False},
            {"registered": True, "age": 20, "local": True, "suspended": False},
        ]
    ):
        public, goal, policy, scenario = fixture(
            observations, action="enter" if index == 0 else "participate"
        )
        rows.append(
            {
                "id": "synthetic-" + str(index),
                "url": str(index),
                "question": public.question,
                "scenario": public.scenario,
                "not_answerable": False,
                "answers": [["yes", []]]
                if index == 0
                else [["yes", ["Participants may participate only with an active pass."]]],
                "evidences": ["PRIVATE_EVALUATOR_SENTINEL"],
            }
        )
        documents.append({"url": str(index), "contents": public.policy_text.split("\n")})
        translations.append((goal, policy, scenario))
    measurement.write(base / "dev.json", rows)
    measurement.write(base / "documents.json", documents)
    parent, child = tmp_path / "parent", tmp_path / "child"
    measurement.prepare(base, parent, source_protocol=construct_service.PROTOCOL)
    measurement.advance(
        parent,
        FixtureStructuredOutputProvider([v for values in translations for v in values]),
        {"model": "fixture"},
    )
    before = controller.snapshot(parent)
    controller.prepare(parent, ROOT, child)
    assert controller.snapshot(parent) == before
    return parent, child, translations


def fill(archive, output, transforms):
    with zipfile.ZipFile(archive) as z:
        entries = {name: z.read(name) for name in z.namelist()}
    frontier = json.loads(entries["frontier.json"])
    for task in frontier["tasks"]:
        request = json.loads(entries[task["task"] + "/request.json"])
        value = transforms(task, request)
        entries[task["task"] + "/response.json"] = json.dumps(
            {
                "request_sha256": task["request_sha256"],
                "provider": "fixture",
                "model": "review-controls",
                "response": value.model_dump(mode="json")
                if hasattr(value, "model_dump")
                else value,
            }
        ).encode()
    with zipfile.ZipFile(output, "w") as z:
        for name, value in entries.items():
            z.writestr(name, value)


def test_review_frontier_is_label_free_and_child_cannot_score_early(run, tmp_path):
    _, child, translations = run
    with pytest.raises(ValueError, match="pending"):
        controller.score(child)
    archive, returned = tmp_path / "tasks.zip", tmp_path / "returned.zip"
    assert controller.export(child, archive) == {"tasks": 2, "phases": {"policy_review": 2}}
    with zipfile.ZipFile(archive) as z:
        assert all(b"PRIVATE_EVALUATOR_SENTINEL" not in z.read(n) for n in z.namelist())
        assert all("evaluation" not in n for n in z.namelist())
    fill(
        archive,
        returned,
        lambda task, request: approved_review(translations[int(task["id"].split("-")[-1])][1]),
    )
    assert controller.import_replies(child, returned) == {"imported": 2, "schema_errors": []}
    rows = controller.advance(child)
    assert [r["answer"] for r in rows] == ["yes", "conditional"]
    assert (child / "decision-freeze.json").exists()
    result = controller.score(child)
    assert result["tracks"]["unconditional_binary"]["binary"]["TP"] == 1
    assert result["generation_provenance"]["new_bound_replies"] == 2
    assert result["generation_provenance"]["reused_bound_replies"] == 6
    before = controller.snapshot(child)
    controller.advance(child)
    controller.score(child)
    assert controller.snapshot(child) == before


def test_wrong_harness_cannot_mutate_a_reviewed_child(run, tmp_path):
    _, child, _ = run
    before = controller.snapshot(child)
    for action in [
        lambda: measurement.advance(child),
        lambda: measurement.export(child, tmp_path / "wrong.zip"),
        lambda: measurement.import_replies(child, tmp_path / "missing.zip"),
        lambda: measurement.score(child),
    ]:
        with pytest.raises(ValueError, match="construct_refinement"):
            action()
    assert controller.snapshot(child) == before


def test_invalid_review_is_preserved_as_terminal_error_without_refill(run, tmp_path):
    _, child, _ = run
    archive, returned = tmp_path / "tasks.zip", tmp_path / "invalid.zip"
    controller.export(child, archive)
    fill(
        archive,
        returned,
        lambda task, request: {
            "candidate_sha256": "0" * 64,
            "outcome": "approved",
            "summary": "A claimed approval without the required complete unit review.",
        },
    )
    controller.import_replies(child, returned)
    assert all(r["status"] == "error" for r in controller.advance(child))
    assert (child / "decision-freeze.json").exists()
    assert controller.score(child)["tracks"]["unconditional_binary"]["binary"]["ERROR"] == 1
    assert controller.export(child, tmp_path / "empty.zip")["tasks"] == 0


def test_changed_frames_and_replaced_attempts_are_rejected_before_any_write(run, tmp_path):
    _, child, translations = run
    archive, returned = tmp_path / "tasks.zip", tmp_path / "returned.zip"
    controller.export(child, archive)
    fill(
        archive,
        returned,
        lambda task, request: approved_review(translations[int(task["id"].split("-")[-1])][1]),
    )
    with zipfile.ZipFile(returned) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    name = next(n for n in entries if n.endswith("prompt.txt"))
    entries[name] += b"\nchanged"
    changed = tmp_path / "changed.zip"
    with zipfile.ZipFile(changed, "w") as z:
        for name, value in entries.items():
            z.writestr(name, value)
    before = controller.snapshot(child)
    with pytest.raises(ValueError, match="prompt changed"):
        controller.import_replies(child, changed)
    assert controller.snapshot(child) == before
    controller.import_replies(child, returned)
    with zipfile.ZipFile(returned) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    name = next(n for n in entries if n.endswith("response.json"))
    receipt = json.loads(entries[name])
    receipt["model"] = "different attempt"
    entries[name] = json.dumps(receipt).encode()
    with zipfile.ZipFile(changed, "w") as z:
        for name, value in entries.items():
            z.writestr(name, value)
    with pytest.raises(ValueError, match="cannot be replaced"):
        controller.import_replies(child, changed)


def test_frozen_seed_and_generation_admissions_are_verified(run, tmp_path):
    _, child, _ = run
    seed = child / "refinement-inputs/items/synthetic-0/scenario.response.json"
    original = seed.read_bytes()
    receipt = json.loads(original)
    receipt["response"]["observations"] = []
    measurement.write(seed, receipt)
    with pytest.raises(ValueError, match="inputs changed"):
        controller.verify(child)
    seed.write_bytes(original)
    manifest = measurement.read(child / "run.json")
    altered = copy.deepcopy(manifest)
    altered["refinement"]["budgets"]["policy_review"] = 2
    measurement.write(child / "run.json", altered)
    with pytest.raises(ValueError, match="identity changed"):
        controller.verify(child)


@pytest.mark.parametrize("recompute_hash", [False, True])
def test_pending_request_is_bound_before_a_response_exists(run, recompute_hash):
    _, child, _ = run
    path = child / "items/synthetic-0/policy_review.request.json"
    request = measurement.read(path)
    request["prompt"] += "A changed instruction."
    if recompute_hash:
        request["request_sha256"] = fingerprint(
            {k: v for k, v in request.items() if k != "request_sha256"}
        )
    measurement.write(path, request)
    with pytest.raises(ValueError, match="request changed|dependency changed"):
        controller.verify(child)


def test_duplicate_json_keys_are_rejected_before_consumption(run, tmp_path):
    _, child, translations = run
    archive, returned = tmp_path / "tasks.zip", tmp_path / "returned.zip"
    controller.export(child, archive)
    fill(
        archive,
        returned,
        lambda task, request: approved_review(translations[int(task["id"].split("-")[-1])][1]),
    )
    with zipfile.ZipFile(returned) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    name = next(n for n in entries if n.endswith("response.json"))
    entries[name] = entries[name].replace(
        b'"request_sha256":', b'"request_sha256":"wrong","request_sha256":', 1
    )
    with zipfile.ZipFile(returned, "w") as z:
        for name, raw in entries.items():
            z.writestr(name, raw)
    before = controller.snapshot(child)
    with pytest.raises(ValueError, match="duplicate JSON key"):
        controller.import_replies(child, returned)
    assert controller.snapshot(child) == before


def test_sealed_review_phase_replay_reuses_only_exact_frames_and_preserves_original(run, tmp_path):
    parent, original, translations = run
    archive, returned = tmp_path / "tasks.zip", tmp_path / "returned.zip"
    controller.export(original, archive)
    fill(
        archive,
        returned,
        lambda task, request: approved_review(translations[int(task["id"].split("-")[-1])][1]),
    )
    controller.import_replies(original, returned)
    before = controller.snapshot(original)
    replay = tmp_path / "compatibility-replay"
    manifest = controller.prepare(
        parent, ROOT, replay, review_parent=original, review_parent_source=ROOT
    )
    assert manifest["refinement"]["compatibility_replay"]["review_complete"] is False
    result = controller.replay_reviews(replay)
    assert result["reused_replies"] == {"policy_review": 2}
    assert controller.snapshot(original) == before
    assert controller.score(replay)["generation_provenance"]["new_bound_replies"] == 0
    assert controller.score(replay)["generation_provenance"]["reused_review_replies"] == 2
    for item in ["synthetic-0", "synthetic-1"]:
        assert controller.read(
            replay / "items" / item / "policy_review.response.json"
        ) == controller.read(original / "items" / item / "policy_review.response.json")
    marker = replay / "items/synthetic-0/policy_review.review-reuse.json"
    marker.write_text("{}")
    with pytest.raises(ValueError, match="replay changed|decision artifacts changed"):
        controller.verify(replay)


def test_review_replay_rejects_an_unpaired_source_argument(run, tmp_path):
    parent, original, _ = run
    with pytest.raises(ValueError, match="both its original journal and exact source"):
        controller.prepare(parent, ROOT, tmp_path / "invalid-replay", review_parent=original)
