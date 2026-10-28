import json
import sys
import zipfile
from pathlib import Path

import pytest
from app.llm.provider import FixtureStructuredOutputProvider
from app.translation import clause_plan_service as service
from app.translation.clause_pack_validation import validate_pack

from bench import obligation_measurement as c
from bench.clause_plan_controls import fact_fixture, fixture
from tests.test_obligation_measurement import fill

ROOT = Path(__file__).resolve().parents[1]
COMPLETE = {"registered": True, "age": 20, "local": True, "active": True, "suspended": False}


def public_run(tmp_path, *, fact=False):
    values = fact_fixture() if fact else fixture(COMPLETE)
    public = values[0]
    out = tmp_path / "plans"
    c.prepare_public([{"id": "control", **public.model_dump(mode="json")}], out, engine=service)
    return out, values


def wave(out, tmp_path, value, n):
    empty, returned = tmp_path / f"empty-{n}.zip", tmp_path / f"returned-{n}.zip"
    c.export(out, empty)
    fill(empty, returned, lambda task: value)
    return returned


def test_public_context_validation_needs_no_operator_or_evaluator(tmp_path):
    out, (_, catalog, plan, _) = public_run(tmp_path)
    source = wave(out, tmp_path, catalog, 0)
    before = c.snapshot(out)
    assert validate_pack(source)["ready_for_intake"]
    assert c.validate_archive(out, source)["operator_binding_verified"]
    assert c.snapshot(out) == before
    c.import_replies(out, source)
    c.advance(out)
    returned = wave(out, tmp_path, plan, 1)
    before = c.snapshot(out)
    assert (
        validate_pack(returned)["ready_for_intake"]
        and c.validate_archive(out, returned)["ready_for_intake"]
    )
    assert c.snapshot(out) == before


def test_invalid_context_attempt_is_preserved_and_gets_only_one_repair(tmp_path):
    out, (_, catalog, plan, scenario) = public_run(tmp_path)
    c.import_replies(out, wave(out, tmp_path, catalog, 0))
    c.advance(out)
    raw = plan.model_dump(mode="json")
    next(m for m in raw["clauses"] if m["clause_id"] == "entry")["target_symbol_id"] = (
        "unbound_target"
    )
    returned = wave(out, tmp_path, raw, 1)
    before = c.snapshot(out)
    report = c.validate_archive(out, returned)
    assert report["invalid"] == 1 and "unbound" in report["rows"][0]["reason"]
    assert c.snapshot(out) == before
    c.import_replies(out, returned)
    c.advance(out)
    assert c.read(out / "progress.json")["rows"][0]["phase"] == service.REPAIR_PHASE
    original = (out / "items/control/clause_plan.response.json").read_bytes()
    repaired = wave(out, tmp_path, plan, 2)
    assert c.validate_archive(out, repaired)["ready_for_intake"]
    c.import_replies(out, repaired)
    c.advance(out)
    assert (out / "items/control/clause_plan.response.json").read_bytes() == original
    grounded = wave(out, tmp_path, scenario, 3)
    assert validate_pack(grounded)["ready_for_intake"]
    c.import_replies(out, grounded)
    c.advance(out)
    assert c.read(out / "progress.json")["rows"][0]["answer"] == "yes"
    before = c.snapshot(out)
    with pytest.raises(ValueError, match="frozen"):
        c.import_replies(out, grounded)
    assert c.snapshot(out) == before


def test_live_and_offline_use_the_same_compiler_and_empty_grounding(tmp_path):
    out, (public, catalog, plan) = public_run(tmp_path, fact=True)
    live = service.run_live(public, FixtureStructuredOutputProvider([catalog, plan]))
    assert live["answer"] == "yes", live
    for n, value in enumerate([catalog, plan]):
        c.import_replies(out, wave(out, tmp_path, value, n))
        c.advance(out)
    result = c.read(out / "items/control/result.json")
    assert (
        result["answer"] == "yes"
        and result[service.TRACE_KEY]["compiled_policy_sha256"]
        == live[service.TRACE_KEY]["compiled_policy_sha256"]
    )
    assert (out / "decision-freeze.json").exists() and (
        out / "items/control/scenario.automatic.json"
    ).exists()
    assert len(list((out / "returns").glob("*.context-validation.json"))) == 2


def test_scenario_owner_error_is_reported_without_retry_or_abstention_miscount(
    tmp_path, monkeypatch, capsys
):
    out, (public, catalog, plan, _) = public_run(tmp_path)
    for n, value in enumerate([catalog, plan]):
        c.import_replies(out, wave(out, tmp_path, value, n))
        c.advance(out)
    raw = {
        "observations": [],
        "diagnostics": [
            {
                "issue_id": "unresolved",
                "owner": "scenario",
                "kind": "unresolved_reference",
                "symbols": [],
                "reason": "There is no identified reference for this observation.",
            }
        ],
    }
    returned = wave(out, tmp_path, raw, 2)
    assert validate_pack(returned)["invalid"] == 1
    assert len(c.import_replies(out, returned)["schema_errors"]) == 1
    c.advance(out)
    result = c.read(out / "items/control/result.json")
    assert result["status"] == "error" and result["repair_plan"]["owner"] == "scenario"
    assert not (out / "items/control/plan_repair.request.json").exists()
    from bench.source_decision import main

    source = tmp_path / "public.json"
    source.write_text(json.dumps({"id": "control", **public.model_dump(mode="json")}))
    monkeypatch.setattr(
        sys,
        "argv",
        ["source_decision", "--input", str(source), "--out", str(out), "--action", "consume"],
    )
    assert main() == 1
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary["errors"] == 1 and summary["answers"]["abstain"] == 0


def test_exact_parent_catalog_journals_are_reused_without_source_refills(tmp_path):
    parent, (_, catalog, plan) = public_run(tmp_path, fact=True)
    for n, value in enumerate([catalog, plan]):
        c.import_replies(parent, wave(parent, tmp_path, value, n))
        c.advance(parent)
    before = c.snapshot(parent)
    child = tmp_path / "child"
    c.prepare(parent, ROOT, child, engine=service, reuse_catalogs=True)
    assert (
        c.snapshot(parent) == before
        and c.frontier(child)["tasks"][0]["phase"] == service.ITEM_PHASE
    )
    for p in (parent / "documents").rglob("*"):
        if p.is_file():
            assert (child / p.relative_to(parent)).read_bytes() == p.read_bytes()
    assert len(c.read(child / "run.json")["refinement"]["catalog_reuse"]["documents"]) == 1
    assert not list((child / "items").glob("*/clause_plan.response.json"))


def test_tampered_archive_is_rejected_before_any_admission(tmp_path):
    out, (_, catalog, _, _) = public_run(tmp_path)
    returned = wave(out, tmp_path, catalog, 0)
    with zipfile.ZipFile(returned) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    key = next(n for n in entries if n.endswith("/prompt.txt"))
    entries[key] += b"changed"
    bad = tmp_path / "tampered.zip"
    with zipfile.ZipFile(bad, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    before = c.snapshot(out)
    with pytest.raises(ValueError, match="prompt"):
        c.import_replies(out, bad)
    assert c.snapshot(out) == before


def test_public_validator_cli_has_no_run_dependency(tmp_path, monkeypatch):
    from bench.validate_clause_pack import main

    out, (_, catalog, _, _) = public_run(tmp_path)
    returned = wave(out, tmp_path, catalog, 0)
    report = tmp_path / "validation.json"
    before = c.snapshot(out)
    monkeypatch.setattr(
        sys, "argv", ["validate_clause_pack", "--archive", str(returned), "--report", str(report)]
    )
    assert main() == 0 and json.loads(report.read_text())["ready_for_intake"]
    assert c.snapshot(out) == before


def test_public_scenario_validation_matches_runtime_unique_quote_alignment(tmp_path):
    out, (_, catalog, plan, scenario) = public_run(tmp_path)
    for n, value in enumerate([catalog, plan]):
        c.import_replies(out, wave(out, tmp_path, value, n))
        c.advance(out)
    raw = scenario.model_dump(mode="json")
    raw["observations"][0]["evidence"][0].update(start=999999, end=9999999)
    returned = wave(out, tmp_path, raw, 2)
    assert validate_pack(returned)["ready_for_intake"]
    c.import_replies(out, returned)
    c.advance(out)
    assert c.read(out / "items/control/result.json")["answer"] == "yes"
    assert c.read(out / "items/control/scenario.response.json")["response"] == raw


def test_live_plan_generation_accepts_verified_catalog_reuse_without_relabeling_it(tmp_path):
    parent, (_, catalog, plan) = public_run(tmp_path, fact=True)
    for n, value in enumerate([catalog, plan]):
        c.import_replies(parent, wave(parent, tmp_path, value, n))
        c.advance(parent)
    child = tmp_path / "live-child"
    c.prepare(parent, ROOT, child, engine=service, reuse_catalogs=True)
    before = {
        p.relative_to(child).as_posix(): p.read_bytes()
        for p in (child / "documents").rglob("*.response.json")
    }
    rows = c.advance(child, FixtureStructuredOutputProvider([plan]), {"model": "fixture"})
    assert rows[0]["answer"] == "yes"
    assert (child / "items/control/clause_plan.api.json").exists()
    assert not list((child / "documents").glob("*/*.api.json"))
    assert all((child / name).read_bytes() == value for name, value in before.items())
