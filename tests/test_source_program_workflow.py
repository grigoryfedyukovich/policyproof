import json
import zipfile
from pathlib import Path

import pytest
from app.llm.provider import FixtureStructuredOutputProvider
from app.translation import clause_plan_service
from app.translation import source_program_service as service
from app.translation.clause_pack_validation import validate_pack
from app.translation.decision import fingerprint

from bench import obligation_measurement as c
from bench.clause_plan_controls import fact_fixture as old_fact
from bench.source_program_controls import fact_fixture, fixture
from tests.test_obligation_measurement import fill

ROOT = Path(__file__).resolve().parents[1]
COMPLETE = {"registered": True, "age": 20, "local": True, "active": True, "suspended": False}


def wave(out, tmp_path, values, n):
    empty, returned = tmp_path / f"empty-{n}.zip", tmp_path / f"returned-{n}.zip"
    c.export(out, empty)
    fill(empty, returned, values if callable(values) else lambda _: values)
    return returned


def admit(out, tmp_path, value, n):
    returned = wave(out, tmp_path, value, n)
    before = c.snapshot(out)
    public = validate_pack(returned)
    bound = c.validate_archive(out, returned)
    assert public["ready_for_intake"] and bound["operator_binding_verified"], public
    assert c.snapshot(out) == before
    c.import_replies(out, returned)
    return c.advance(out)


def test_document_meaning_is_generated_once_before_independent_question_dependencies(tmp_path):
    public, catalog, program, binding, scenario = fixture(COMPLETE)
    second = public.model_copy(
        update={
            "question": public.question + " Please answer.",
            "scenario": public.scenario + " A separate record.",
        }
    )
    out = tmp_path / "programs"
    c.prepare_public(
        [
            {"id": "first", **public.model_dump(mode="json")},
            {"id": "second", **second.model_dump(mode="json")},
        ],
        out,
        engine=service,
    )
    assert [t["phase"] for t in c.frontier(out)["tasks"]] == ["source_obligations"]
    admit(out, tmp_path, catalog, 0)
    assert [t["phase"] for t in c.frontier(out)["tasks"]] == ["source_program"]
    admit(out, tmp_path, program, 1)
    assert [t["phase"] for t in c.frontier(out)["tasks"]] == [service.ITEM_PHASE] * 2
    doc_id = next(iter(c.read(out / "document-index.json")))
    accepted_program = (out / f"documents/{doc_id}/source_program.response.json").read_bytes()
    admit(out, tmp_path, binding, 2)
    assert [t["phase"] for t in c.frontier(out)["tasks"]] == ["scenario"] * 2
    rows = admit(out, tmp_path, scenario, 3)
    assert [r["answer"] for r in rows] == ["yes", "yes"]
    assert (out / "decision-freeze.json").exists()
    assert (
        out / f"documents/{doc_id}/source_program.response.json"
    ).read_bytes() == accepted_program
    assert len(list((out / "documents").glob("*/source_program.response.json"))) == 1
    assert len(list((out / "returns").glob("*.zip"))) == 4
    before = c.snapshot(out)
    c.advance(out)
    assert c.snapshot(out) == before
    with pytest.raises(ValueError, match="no evaluation annotations"):
        c.score(out)


def test_one_program_repair_preserves_the_original_and_reports_all_established_faults(tmp_path):
    public, catalog, program, binding = fact_fixture()
    out = tmp_path / "programs"
    c.prepare_public([{"id": "control", **public.model_dump(mode="json")}], out, engine=service)
    admit(out, tmp_path, catalog, 0)
    raw = program.model_dump(mode="json")
    raw.update(source_sha256="0" * 64, catalog_sha256="0" * 64)
    returned = wave(out, tmp_path, raw, 1)
    report = c.validate_archive(out, returned)
    assert {i["code"] for i in report["rows"][0]["preflight"]["issues"]} == {
        "source_binding",
        "catalog_binding",
    }
    c.import_replies(out, returned)
    c.advance(out)
    task = c.frontier(out)["tasks"][0]
    assert task["phase"] == "program_repair"
    folder = out / task["folder"]
    original = (folder / "source_program.response.json").read_bytes()
    request = c.read(folder / "program_repair.request.json")
    assert len(request["payload"]["structural_diagnostics"]["report"]["issues"]) == 2
    admit(out, tmp_path, program, 2)
    assert (folder / "source_program.response.json").read_bytes() == original
    admit(out, tmp_path, binding, 3)
    assert c.read(out / "items/control/result.json")["answer"] == "yes"


def test_repeated_invalid_program_terminates_all_dependent_items_without_hidden_retry(tmp_path):
    public, catalog, program, _ = fact_fixture()
    out = tmp_path / "programs"
    c.prepare_public([{"id": "control", **public.model_dump(mode="json")}], out, engine=service)
    admit(out, tmp_path, catalog, 0)
    raw = program.model_dump(mode="json")
    raw["source_sha256"] = "0" * 64
    for n in [1, 2]:
        c.import_replies(out, wave(out, tmp_path, raw, n))
        rows = c.advance(out)
    assert rows[0]["status"] == "error"
    assert not c.frontier(out)["tasks"] and (out / "decision-freeze.json").exists()
    result = c.read(out / "items/control/result.json")
    assert "no progress" in result["reason"]
    assert result["repair_plan"]["owner"] == "source_program"
    assert len(list((out / "documents").glob("*/*.response.json"))) == 3


def test_old_accepted_catalog_is_reused_but_new_program_is_a_fresh_dependency(tmp_path):
    public, catalog, plan = old_fact()
    parent = tmp_path / "plans"
    c.prepare_public(
        [{"id": "control", **public.model_dump(mode="json")}], parent, engine=clause_plan_service
    )
    for n, value in enumerate([catalog, plan]):
        admit(parent, tmp_path, value, n)
    before = c.snapshot(parent)
    child = tmp_path / "programs"
    c.prepare(parent, ROOT, child, engine=service, reuse_catalogs=True)
    assert c.snapshot(parent) == before
    assert [t["phase"] for t in c.frontier(child)["tasks"]] == ["source_program"]
    task = c.frontier(child)["tasks"][0]
    folder = child / task["folder"]
    old_folder = parent / task["folder"]
    assert (folder / "source_obligations.response.json").read_bytes() == (
        old_folder / "source_obligations.response.json"
    ).read_bytes()
    assert c.read(child / "run.json")["inputs"][
        str((folder / "source_obligations.response.json").relative_to(child))
    ] == c.sha(folder / "source_obligations.response.json")
    _, _, program, binding = fact_fixture()
    admit(child, tmp_path, program, 2)
    admit(child, tmp_path, binding, 3)
    assert c.read(child / "items/control/result.json")["answer"] == "yes"
    assert c.snapshot(parent) == before
    # Identical accepted programs can also be reused in another fresh child.
    grandchild = tmp_path / "programs-again"
    c.prepare(child, ROOT, grandchild, engine=service, reuse_catalogs=True)
    assert [t["phase"] for t in c.frontier(grandchild)["tasks"]] == [service.ITEM_PHASE]


def test_live_fixture_and_offline_journals_share_the_same_full_program_and_compiler(tmp_path):
    public, catalog, program, binding = fact_fixture()
    cache = {}
    live = service.run_live(
        public, FixtureStructuredOutputProvider([catalog, program, binding]), source_cache=cache
    )
    assert live["answer"] == "yes", live
    again = service.run_live(public, FixtureStructuredOutputProvider([binding]), source_cache=cache)
    assert again["answer"] == "yes" and len(again["receipts"]) == 1
    assert len(cache) == 1
    out = tmp_path / "programs"
    c.prepare_public([{"id": "control", **public.model_dump(mode="json")}], out, engine=service)
    for n, value in enumerate([catalog, program, binding]):
        admit(out, tmp_path, value, n)
    recorded = c.read(out / "items/control/result.json")
    assert (
        recorded[service.TRACE_KEY]["compiled_policy_sha256"]
        == live[service.TRACE_KEY]["compiled_policy_sha256"]
    )
    assert (
        recorded[service.TRACE_KEY]["dependency_slice"]
        == live[service.TRACE_KEY]["dependency_slice"]
    )
    before = c.snapshot(out)
    saved = wave(out, tmp_path, binding, 9)
    with pytest.raises(ValueError, match="frozen"):
        c.import_replies(out, saved)
    assert c.read(out / "decision-freeze.json")["artifacts"]
    assert {k: v for k, v in c.snapshot(out).items() if not k.startswith("frontiers/")} == {
        k: v for k, v in before.items() if not k.startswith("frontiers/")
    }


def test_public_pack_tampering_and_cross_protocol_claims_fail_without_mutation(tmp_path):
    public, catalog, program, _ = fact_fixture()
    out = tmp_path / "programs"
    c.prepare_public([{"id": "control", **public.model_dump(mode="json")}], out, engine=service)
    admit(out, tmp_path, catalog, 0)
    source = tmp_path / "source.zip"
    c.export(out, source)
    with zipfile.ZipFile(source) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    frontier = json.loads(entries["frontier.json"])
    task = frontier["tasks"][0]
    request_path = task["task"] + "/request.json"
    frame = json.loads(entries[request_path])
    frame["payload"]["source_targets"] = []
    frame["request_sha256"] = fingerprint({k: v for k, v in frame.items() if k != "request_sha256"})
    entries[request_path] = json.dumps(frame).encode()
    returned = tmp_path / "changed.zip"
    with zipfile.ZipFile(returned, "w") as z:
        for name, raw in entries.items():
            z.writestr(name, raw)
    before = c.snapshot(out)
    with pytest.raises(ValueError, match="identity changed"):
        c.validate_archive(out, returned)
    assert c.snapshot(out) == before
