import json
from hashlib import sha256

from bench.policy_disagreement import sara


def test_stage_binds_identical_source_and_settings_without_case_material(tmp_path, monkeypatch):
    slot = "sara_s2_section63"
    settings = {"model": "gpt-6-luna", "reasoning": "medium", "policy_output_budget_tokens": 8192}
    packet = {
        "primary_section": "63",
        "module_id": slot,
        "statutes": {"section63": "First paragraph.\n\nSecond paragraph."},
        "source_context": "Fixture context",
        "source_document_ids": ["section63"],
        "settings": settings,
    }
    raw = (json.dumps(packet) + "\n").encode()
    monkeypatch.setattr(
        sara, "receipts", lambda: ({"manifest_sha256": "a" * 64, "settings": settings}, {slot: raw})
    )

    root = tmp_path / "paired"
    sara.stage(root)
    original = root / "original" / f"{slot}.json"
    revised = root / "revised" / f"{slot}.json"
    assert original.read_bytes() == raw
    body = json.loads(revised.read_bytes())
    assert body["settings"] == settings
    assert body["clauses"]["section63:p0002"]["text"] == "Second paragraph."
    assert body["development_vocabulary"]
    assert not {"cases", "scenario", "label"}.intersection(body)
    manifest = json.loads((root / "manifest.json").read_bytes())
    assert manifest["packets"][slot]["revised"] == sha256(revised.read_bytes()).hexdigest()


def test_section68_fixture_exposes_the_named_boolean_trigger():
    contract = sara.section68_trigger("Unadjusted statute text.")
    body = contract.packet()
    assert body["output"]["id"] == "trigger"
    assert body["output"]["sort"] == "Bool"
    assert "deduction amount is outside" in body["output"]["definition"]
    assert {row["symbol_id"] for row in body["inputs"]} == {
        "joint_return",
        "surviving_spouse",
        "tax_year",
        "agi_usd",
    }
