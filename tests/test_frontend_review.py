from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from app.llm.frontend_review import audit_car, audit_question, source_units

from bench.frontend_audit import run


def atom(quote, *, condition=None, modality="must", **extra):
    return {"condition": condition or {"expression": {"op": "bool", "bool_value": True}},
            "action": {"label": "renew inspection record", "modality": modality},
            "relation": "enables", "source_quote": quote, **extra}


def codes(review):
    return {i["code"] for i in review["issues"]}


def test_missing_passive_obligation_is_found_even_beside_a_quoted_active_rule():
    first = "Operators must retain records."
    missing = "When equipment changes, its inspection record must be renewed."
    review = audit_car(first + " " + missing, [atom(first)])
    gaps = [i for i in review["issues"] if i["code"] == "normative_citation_gap"]
    assert [i["text"] for i in gaps] == [missing]
    assert not review["semantic_fidelity_certified"]


def test_supported_and_explicitly_unsupported_units_are_accounted_separately():
    supported = "Operators must retain records."
    unsupported = "The office may be able to expedite a review."
    review = audit_car(supported + "\n" + unsupported,
                       [atom(supported), {"unsupported": {"text": unsupported, "reason": "Tentative possibility"}}])
    assert review["citation_errors"] == 0
    assert [u["citation_status"] for u in review["units"]] == ["accounted", "accounted"]
    assert not review["semantic_fidelity_certified"]


def test_source_offsets_preserve_unicode_decimals_and_line_endings():
    source = "Charges below £1.5 million\r\nYou must retain the résumé.\n"
    units = source_units(source)
    assert len(units) == 2
    assert all(source[u["start"]:u["end"]] == u["text"] for u in units)
    assert units[0]["text"] == "Charges below £1.5 million"


def test_exact_quote_does_not_hide_dropped_inline_condition():
    source = "If authorised, operators may renew inspection records."
    raw = [atom(source, modality="may")]
    before = copy.deepcopy(raw)
    review = audit_car(source, raw)
    assert "unconditional_scope_review" in codes(review)
    assert review["citation_errors"] == 0  # citation accounting is not a fidelity certificate
    assert raw == before


def test_heading_is_a_review_hint_not_an_inferred_condition():
    quote = "You may renew inspection records."
    source = "Certified operators\n" + quote
    review = audit_car(source, [atom(quote, modality="may")])
    hint = next(i for i in review["issues"] if i["code"] == "preceding_context_review")
    assert hint["context"] == "Certified operators"
    assert hint["severity"] == "warning"
    assert "condition" not in hint


def test_explicit_scope_condition_is_preserved_without_unconditional_hint():
    quote = "You may renew inspection records."
    review = audit_car("Certified operators\n" + quote,
                       [atom(quote, modality="may", scope_conditions=[{"label": "certified operator"}],
                             scope_quote="Certified operators")])
    assert "preceding_context_review" not in codes(review)


def test_citing_governing_text_only_as_scope_does_not_account_for_its_own_rule():
    source = "You must retain records. You may renew inspection records."
    review = audit_car(source, [atom("You may renew inspection records.", modality="may",
                                    scope_quote="You must retain records.")])
    assert "normative_citation_gap" in codes(review)


def test_partial_quote_cannot_hide_the_rest_of_a_normative_clause():
    source = "Operators must retain records and destroy expired credentials."
    review = audit_car(source, [atom("Operators must retain records")])
    assert "normative_citation_gap" in codes(review)
    assert review["units"][0]["citation_status"] == "partial"


def test_broad_quote_accounts_for_text_without_certifying_all_rules():
    source = "Operators must retain records. Operators must destroy expired credentials."
    review = audit_car(source, [atom(source)])
    assert review["citation_errors"] == 0
    assert "multi_clause_quote_review" in codes(review)
    assert not review["semantic_fidelity_certified"]


def test_duplicate_quote_occurrences_remain_ambiguous():
    quote = "You must retain records."
    review = audit_car("Operators\n" + quote + "\nInspectors\n" + quote, [atom(quote)])
    assert "ambiguous_quote" in codes(review)
    assert review["citation_errors"] == 0
    assert review["units"][1]["citation_status"] == "ambiguous"
    assert not review["semantic_fidelity_certified"]


def test_unique_larger_quote_disambiguates_repeated_sentences():
    quote = "You must retain records."
    source = "Operators\n" + quote + "\nInspectors\n" + quote
    review = audit_car(source, [atom("Operators\n" + quote), atom("Inspectors\n" + quote)])
    assert review["citation_errors"] == 0


@pytest.mark.parametrize("quote", ["Invented source clause.", "YOU MUST RETAIN RECORDS."])
def test_nonverbatim_source_quotes_are_errors(quote):
    review = audit_car("You must retain records.", [atom(quote)])
    assert "quote_not_in_source" in codes(review)


def test_descriptive_prediction_does_not_become_permission_without_review():
    source = "The reporting dates will normally coincide every quarter."
    review = audit_car(source, [atom(source, modality="may")])
    assert "descriptive_modal_review" in codes(review)


def test_possibility_and_question_headings_are_review_hints_not_strict_errors():
    source = "Who must renew?\nThe review may take longer.\nHow you can renew"
    review = audit_car(source, [])
    assert "normative_citation_gap" in codes(review)
    assert review["citation_errors"] == 0


@pytest.mark.parametrize("wording", ["are normally permitted", "are usually allowed", "are normally required"])
def test_explicit_normally_permitted_action_is_not_a_descriptive_force_error(wording):
    source = f"Operators {wording} to inspect records."
    review = audit_car(source, [atom(source, modality="may")])
    assert "descriptive_modal_review" not in codes(review)


@pytest.mark.parametrize("prefix", ["When", "Whenever"])
def test_preposed_conditional_duty_is_not_dismissed_as_a_question_heading(prefix):
    source = f"{prefix} equipment changes, operators must renew its record."
    missing = audit_car(source, [])
    assert missing["citation_errors"] == 0
    assert missing["source_review_required"]
    quoted = audit_car(source, [atom(source)])
    assert "unconditional_scope_review" in codes(quoted)


def test_boolean_question_kind_warning_preserves_unmatched_and_unknown():
    raw = {"question_kind": "OTHER", "matched": False,
           "conclusion": {"op": "bool", "bool_value": False}}
    before = copy.deepcopy(raw)
    review = audit_question("Is a review available for this request?", raw)
    assert "boolean_kind_review" in codes(review)
    assert "false_placeholder_not_negative_evidence" in codes(review)
    assert raw == before


def test_open_value_question_does_not_receive_boolean_surface_warning():
    review = audit_question("How long does review take?", {"question_kind": "OTHER", "matched": False})
    assert "boolean_kind_review" not in codes(review)


@pytest.mark.parametrize("field", ["gold", "score", "desired_verdict"])
def test_question_preflight_rejects_evaluation_fields(field):
    with pytest.raises(ValueError, match="unsupported question fields"):
        audit_question("May I inspect records?", {"matched": False, field: "yes"})


def bundle(parent: Path, name: str, source: str, question: str):
    folder = parent / name
    folder.mkdir(parents=True)
    (folder / "formalize_car.prompt.txt").write_text("policy prompt\nINPUT:\n" + json.dumps({"text": source}))
    (folder / "formalize_car.json").write_text(json.dumps({"atoms": [atom(source)]}))
    (folder / "question.prompt.txt").write_text("question prompt\nINPUT:\n" + json.dumps({"question": question}))
    (folder / "question.json").write_text(json.dumps({"question_kind": "OTHER", "matched": False,
                                                    "conclusion": {"op": "bool", "bool_value": False}}))
    return folder


def test_audit_and_pilot_selection_ignore_gold_scores_and_history(tmp_path):
    work = tmp_path / "work"
    for n, action in enumerate(["retain records", "renew permits", "update credentials"]):
        b = bundle(work, f"case-{n}", f"Operators must {action}.", f"Must I {action}?")
        (b / "gold.json").write_text('{"answer":"yes"}')
    before = {str(p): p.read_bytes() for p in work.rglob("*") if p.is_file()}
    first = tmp_path / "first"
    run(work, first, pilot_size=2)
    assert before == {str(p): p.read_bytes() for p in work.rglob("*") if p.is_file()}
    for p in work.glob("*/gold.json"):
        p.write_text('{"answer":"no"}')
    (work / "summary.csv").write_text("item,score\ncase-0,FP\n")
    second = tmp_path / "second"
    run(work, second, pilot_size=2)
    assert (first / "pilot.json").read_bytes() == (second / "pilot.json").read_bytes()
    assert len(json.loads((first / "pilot.json").read_text())["items"]) == 2


def test_duplicate_policies_do_not_fill_the_pilot_with_the_same_source(tmp_path):
    work = tmp_path / "work"
    for n in range(3):
        bundle(work, f"case-{n}", "Operators must retain records.", f"Must operator {n} retain records?")
    run(work, tmp_path / "out", pilot_size=3)
    assert len(json.loads((tmp_path / "out/pilot.json").read_text())["items"]) == 1


def test_pilot_selection_ignores_volatile_translator_identity(tmp_path):
    work = tmp_path / "work"
    for n in range(4):
        bundle(work, f"case-{n}", f"Operator {n} must retain records.", "Must I retain records?")
    run(work, tmp_path / "first", pilot_size=2)
    for path in work.glob("*/question.json"):
        response = json.loads(path.read_text())
        response["translator_id"] = f"new-random-identity-{path.parent.name}"
        path.write_text(json.dumps(response))
    run(work, tmp_path / "second", pilot_size=2)
    first = json.loads((tmp_path / "first/pilot.json").read_text())
    second = json.loads((tmp_path / "second/pilot.json").read_text())
    assert first["items"] == second["items"]


def test_audit_refuses_overwrite_and_symlinked_inputs(tmp_path):
    work = tmp_path / "work"
    b = bundle(work, "case", "Operators must retain records.", "Must I retain records?")
    out = tmp_path / "out"
    run(work, out)
    with pytest.raises(ValueError, match="new directory"):
        run(work, out)
    target = tmp_path / "target.json"
    target.write_bytes((b / "formalize_car.json").read_bytes())
    (b / "formalize_car.json").unlink()
    (b / "formalize_car.json").symlink_to(target)
    summary = run(work, tmp_path / "symlink-out")
    assert len(summary["failures"]) == 1


def test_emitted_pilot_car_tasks_exclude_question_scenario_and_old_answers(tmp_path):
    import zipfile

    work = tmp_path / "work"
    b = bundle(work, "case", "Operators must retain records.", "PRIVATE_QUESTION_MARKER")
    (b / "scenario.json").write_text('{"text":"PRIVATE_SCENARIO_MARKER"}')
    (b / "gold.json").write_text('{"answer":"PRIVATE_GOLD_MARKER"}')
    output = tmp_path / "out"
    run(work, output, emit_pilot=True, external_model="independent-fill-model")
    zpath = output / "pilot-packs/case_formalize_car.zip"
    with zipfile.ZipFile(zpath) as archive:
        assert set(archive.namelist()) == {"formalize_car.prompt.txt", "formalize_car.json"}
        prompt = archive.read("formalize_car.prompt.txt").decode()
        assert not any(x in prompt for x in ("PRIVATE_QUESTION_MARKER", "PRIVATE_SCENARIO_MARKER", "PRIVATE_GOLD_MARKER"))
        assert json.loads(archive.read("formalize_car.json"))["_fill_me"] is True
    manifest = json.loads((output / "pilot-packs/case/manifest.json").read_text())
    assert manifest["external_model"] == "independent-fill-model"
