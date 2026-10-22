"""Canonical source coordinates, legacy citation compatibility, and CLI use."""

from __future__ import annotations

import copy
import hashlib
import json

import pytest
from app.documents.normalization import normalize_text
from app.llm.schemas import AtomListEnvelope
from app.llm.source_alignment import align_car_source


def envelope(quote):
    return AtomListEnvelope.model_validate({"atoms": [{
        "condition": {"expression": {"op": "bool", "bool_value": True}},
        "action": {"label": "inspect the ledger", "modality": "may"},
        "relation": "enables", "source_quote": quote,
    }]})


@pytest.mark.parametrize("source", [
    "You may inspect\u00a0the ledger.",
    "You may inspect the \ufb03le ledger.",
    "You may inspect the re\u0301sume\u0301 ledger.",
    "You may inspect\r\nthe ledger.",
])
def test_projection_changes_only_source_metadata(source):
    car = envelope(source)
    before = car.model_dump()
    result, receipt = align_car_source(car, supplied_source=source, canonical_source=normalize_text(source))
    assert result.atoms[0].source_quote == normalize_text(source)
    assert result.atoms[0].action == car.atoms[0].action
    assert result.atoms[0].condition == car.atoms[0].condition
    assert result.atoms[0].relation == car.atoms[0].relation
    assert receipt["changes"] and not receipt["semantic_fields_changed"]
    assert car.model_dump() == before


def test_invented_quote_is_not_normalized_into_evidence():
    source = "You may inspect the ledger."
    car = envelope("You may inspect\u00a0the ledger.")
    result, receipt = align_car_source(car, supplied_source=source, canonical_source=source)
    assert result.atoms[0].source_quote == car.atoms[0].source_quote
    assert not receipt["changes"]


def test_active_policy_mismatch_is_rejected():
    with pytest.raises(ValueError, match="active policy"):
        align_car_source(envelope("You may inspect the ledger."),
                         supplied_source="You may inspect the ledger.",
                         canonical_source="You must inspect the ledger.")


def test_canonical_quote_that_was_not_in_original_prompt_is_rejected():
    source = "You may inspect\u00a0the ledger."
    canonical = normalize_text(source)
    with pytest.raises(ValueError, match="quote is not exact"):
        align_car_source(envelope(canonical), supplied_source=source,
                         canonical_source=canonical)


def test_legacy_scope_offsets_are_projected_and_checked():
    from test_condition_scopes import compose, excerpt, fixture

    source, car = fixture()
    prefix = "\ufb03le archive\r\n"
    source = prefix + source
    scope = car["scope_definitions"][0]
    for evidence in [scope["evidence"], *scope["members"], car["atoms"][0]["source_evidence"]]:
        evidence["start"] += len(prefix)
        evidence["end"] += len(prefix)
    before = copy.deepcopy(car)
    projected, receipt = align_car_source(AtomListEnvelope.model_validate(car),
        supplied_source=source, canonical_source=normalize_text(source))
    assert receipt["changes"]
    out = projected.model_dump(mode="json", exclude_none=True)
    assert out["atoms"][0]["source_evidence"] == excerpt(normalize_text(source), car["atoms"][0]["source_quote"])
    assert len(compose(normalize_text(source), out)["rules"]) == 1
    assert car == before


def test_legacy_excerpt_with_wrong_offsets_cannot_be_rescued():
    from test_condition_scopes import fixture

    source, car = fixture()
    source = "\u00a0" + source
    with pytest.raises(ValueError, match="not exact"):
        align_car_source(AtomListEnvelope.model_validate(car), supplied_source=source,
                         canonical_source=normalize_text(source))


def legacy_bundle(tmp_path):
    from test_frontend_pilot import execute, seed

    source = "You may inspect\u00a0the ledger."
    car = envelope(source).model_dump(mode="json", exclude_none=True)
    base, bundle = seed(tmp_path, source, car["atoms"], question="May I inspect the ledger?")
    prompt = bundle / "formalize_car.prompt.txt"
    old = prompt.read_text()
    prefix, body = old.rsplit("INPUT:\n", 1)
    payload = json.loads(body)
    assert payload["text"] == normalize_text(source)  # current emission is canonical
    payload["text"] = source  # explicitly construct a pre-fix legacy fixture
    prompt.write_text(prefix + "INPUT:\n" + json.dumps(payload, ensure_ascii=False))
    manifest = json.loads((bundle / "manifest.json").read_text())
    manifest["phases"]["formalize_car"]["prompt_sha256"] = hashlib.sha256(prompt.read_bytes()).hexdigest()
    (bundle / "manifest.json").write_text(json.dumps(manifest))
    return base, bundle, execute


def test_legacy_fill_advances_and_consumes_without_modifying_user_inputs(tmp_path):
    from test_frontend_pilot import fill_phase2

    base, bundle, execute = legacy_bundle(tmp_path)
    before = {name: (bundle / name).read_bytes() for name in ["formalize_car.json", "formalize_car.prompt.txt"]}
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict")
    receipt = json.loads((bundle / "car_source_alignment.json").read_text())
    assert len(receipt["changes"]) == 1
    fill_phase2(bundle, premise={"op": "bool", "bool_value": True})
    assert "Score           : TP" in execute(base, bundle, "--consume-bundle")
    assert before == {name: (bundle / name).read_bytes() for name in before}


def test_legacy_nonverbatim_quote_still_fails_strict_advance(tmp_path):
    base, bundle, execute = legacy_bundle(tmp_path)
    car = json.loads((bundle / "formalize_car.json").read_text())
    car["atoms"][0]["source_quote"] = "You may inspect a different ledger."
    (bundle / "formalize_car.json").write_text(json.dumps(car))
    execute(base, bundle, "--advance-bundle", "--car-preflight", "strict", success=False)
    assert not (bundle / "question.prompt.txt").exists()
