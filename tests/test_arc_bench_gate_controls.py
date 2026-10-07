"""Flag-gated answer-layer gate controls in bench/arc_bench.py and the
sole-blocker table script. Every default must reproduce prior behavior."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def arc():
    return _load(_REPO_ROOT / "bench" / "arc_bench.py", "arc_bench_gate_controls")


@pytest.fixture(scope="module")
def table():
    return _load(_REPO_ROOT / "bench" / "gate_ablation_table.py", "gate_ablation_table")


# ── --question-unsupported-gate ───────────────────────────────────────────────

def _qgate(arc, mode, **kw):
    base = dict(question_unsupported=True, relevant_matches=[], finding_value="INVALID",
                conclusion_is_bool_literal=False)
    return arc._question_unsupported_gate(mode, **{**base, **kw})


def test_question_gate_no_leftover_never_vetoes(arc) -> None:
    for mode in ("strict", "relevant", "invalid-ok"):
        assert _qgate(arc, mode, question_unsupported=False) is False


def test_question_gate_strict_always_vetoes_leftover(arc) -> None:
    for finding in ("VALID", "INVALID", "SATISFIABLE_BUT_NOT_ENTAILED"):
        assert _qgate(arc, "strict", finding_value=finding) is True
    assert _qgate(arc, "strict", relevant_matches=["x"]) is True


def test_question_gate_relevant_vetoes_only_overlapping_leftover(arc) -> None:
    assert _qgate(arc, "relevant", relevant_matches=[]) is False
    assert _qgate(arc, "relevant", relevant_matches=["overlap"]) is True
    # It also releases VALID -- the documented reason it is not the recommended mode.
    assert _qgate(arc, "relevant", finding_value="VALID") is False


def test_question_gate_invalid_ok_releases_only_clean_invalid(arc) -> None:
    assert _qgate(arc, "invalid-ok") is False
    assert _qgate(arc, "invalid-ok", finding_value="VALID") is True
    assert _qgate(arc, "invalid-ok", finding_value="SATISFIABLE_BUT_NOT_ENTAILED") is True
    assert _qgate(arc, "invalid-ok", relevant_matches=["overlap"]) is True


def test_question_gate_invalid_ok_keeps_vacuous_bool_literal_invalid_vetoed(arc) -> None:
    # An unmatched question compiles to the placeholder `bool FALSE`; its INVALID is vacuous.
    assert _qgate(arc, "invalid-ok", conclusion_is_bool_literal=True) is True


def test_question_gate_rejects_unknown_mode(arc) -> None:
    with pytest.raises(ValueError):
        _qgate(arc, "lenient")


# ── --ambiguity-gate ──────────────────────────────────────────────────────────

def test_ambiguity_gate_modes(arc) -> None:
    g = arc._ambiguity_gate
    assert g("always", has_ambiguity=True, finding_already_conclusive=True) is True
    assert g("always", has_ambiguity=False, finding_already_conclusive=True) is False
    assert g("non-conclusive", has_ambiguity=True, finding_already_conclusive=True) is False
    assert g("non-conclusive", has_ambiguity=True, finding_already_conclusive=False) is True
    assert g("non-conclusive", has_ambiguity=False, finding_already_conclusive=False) is False
    with pytest.raises(ValueError):
        g("never", has_ambiguity=True, finding_already_conclusive=True)


# ── --policy-overlap-gate ─────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "unless the vehicle is exempt", "Apart from cars, the rule applies",
    "except for registered keepers", "other than the owner", "but not for trailers",
    "only if you apply", "provided that you pay", "you cannot do this",
    "you can\u2019t do this", "you must not drive", "this is not allowed",
    "you are not eligible", "ineligible applicants", "the rule does not apply",
])
def test_defeater_cue_positives(arc, text) -> None:
    assert arc._DEFEATER_CUE_RE.search(text)


@pytest.mark.parametrize("text", [
    "you may claim a refund", "must be a resident", "eligible applicants may apply",
    "entitled to leave", "the exceptional case", "an unlessened claim",
])
def test_defeater_cue_negatives(arc, text) -> None:
    # Unlike _HARD_POLICY_CUE_RE, plain must/may/eligible/entitled are NOT defeater cues.
    assert not arc._DEFEATER_CUE_RE.search(text)


_POLICY = (
    "Owners may take the permit test. "
    "Owners may book a slot online. "
    + "Filler sentence about unrelated matters. " * 12
    + "Registered keepers may exchange the voucher at the desk. "
    + "Filler sentence about unrelated matters. " * 12
    + "This does not apply to trailers."
)


def test_defeater_filter_releases_fragment_with_no_cue_in_window(arc) -> None:
    assert arc._policy_overlap_defeater_filter(["Owners may book a slot online."], _POLICY) == []


def test_defeater_filter_keeps_fragment_with_cue_in_its_own_text(arc) -> None:
    frag = "Owners may book unless the slot is full."
    assert arc._policy_overlap_defeater_filter([frag], _POLICY) == [frag]


def test_defeater_filter_keeps_fragment_with_cue_in_neighbouring_window(arc) -> None:
    policy = "Owners may book a slot online. However this cannot be done in winter."
    frag = "Owners may book a slot online."
    assert arc._policy_overlap_defeater_filter([frag], policy, radius=200) == [frag]


def test_defeater_filter_cue_outside_window_releases_the_veto(arc) -> None:
    # Documented known risk: a cue beyond the window does not keep the veto.
    frag = "Registered keepers may exchange the voucher at the desk."
    assert arc._policy_overlap_defeater_filter([frag], _POLICY, radius=40) == []


def test_defeater_filter_fails_closed_when_fragment_unlocatable_or_no_source(arc) -> None:
    frag = "Text that is nowhere in the policy."
    assert arc._policy_overlap_defeater_filter([frag], _POLICY) == [frag]
    assert arc._policy_overlap_defeater_filter([frag], "") == [frag]


def test_defeater_filter_locates_fragment_across_whitespace_differences(arc) -> None:
    policy = "Owners may book a\n   slot online. " + "Filler about nothing. " * 15
    assert arc._policy_overlap_defeater_filter(["Owners may book a slot online."], policy) == []


_FRAGS = [
    {"text": "A special guardian may change the child's surname with permission.", "reason": "unparsed"},
    {"text": "A special guardian may change the child's surname unless a court forbids it.",
     "reason": "unparsed"},
]
_CONC = {"op": "ref", "symbol_id": "may_change_child_surname"}
_NAMES = {"may_change_child_surname": "may change child surname"}
_QUESTION = "Can a special guardian change a child's surname?"


def test_overlap_default_mode_equals_explicit_lexical_and_is_unchanged(arc) -> None:
    default = arc.unsupported_fragments_overlapping_query(_FRAGS, _QUESTION, _CONC, name_map=_NAMES)
    explicit = arc.unsupported_fragments_overlapping_query(
        _FRAGS, _QUESTION, _CONC, name_map=_NAMES, overlap_mode="lexical")
    assert default == explicit == [f["text"] for f in _FRAGS]


def test_overlap_defeater_mode_is_a_subset_of_lexical(arc) -> None:
    policy = " ".join(f["text"] for f in _FRAGS)
    kept = arc.unsupported_fragments_overlapping_query(
        _FRAGS, _QUESTION, _CONC, name_map=_NAMES, overlap_mode="defeater", policy_text=policy)
    # Both fragments sit within each other's window, and the second carries "unless",
    # so the conservative window keeps the veto on both.
    assert set(kept) <= {f["text"] for f in _FRAGS}
    assert _FRAGS[1]["text"] in kept
    far = _FRAGS[0]["text"] + (" Filler text about nothing at all." * 40) + " " + _FRAGS[1]["text"]
    kept_far = arc.unsupported_fragments_overlapping_query(
        _FRAGS[:1], _QUESTION, _CONC, name_map=_NAMES, overlap_mode="defeater", policy_text=far)
    assert kept_far == []


def test_overlap_defeater_mode_without_policy_text_fails_closed(arc) -> None:
    kept = arc.unsupported_fragments_overlapping_query(
        _FRAGS, _QUESTION, _CONC, name_map=_NAMES, overlap_mode="defeater")
    assert kept == [f["text"] for f in _FRAGS]


def test_overlap_rejects_unknown_mode(arc) -> None:
    with pytest.raises(ValueError):
        arc.unsupported_fragments_overlapping_query(
            _FRAGS, _QUESTION, _CONC, name_map=_NAMES, overlap_mode="semantic")


# ── legacy-gate probe ─────────────────────────────────────────────────────────

def _legacy(arc, conclusion, finding, question="Can I do it?", candidates=(), tautology=False):
    return arc._legacy_answer_gate_flags(
        conclusion=conclusion, finding_value=finding, question_text=question,
        outcome_candidates=list(candidates), is_bool_true=tautology)


def test_legacy_probe_flags_negated_positive_modality_on_either_finding(arc) -> None:
    c = {"op": "not", "arg": {"op": "ref", "symbol_id": "may_opt_out"}}
    assert _legacy(arc, c, "INVALID")["polarity"] is True
    assert _legacy(arc, c, "VALID")["polarity"] is True
    assert _legacy(arc, c, "SATISFIABLE_BUT_NOT_ENTAILED")["polarity"] is False


def test_legacy_probe_flags_valid_bare_must_not_without_negation_cue(arc) -> None:
    c = {"op": "ref", "symbol_id": "must_not_drive"}
    assert _legacy(arc, c, "VALID", question="Is driving here allowed?")["polarity"] is True
    assert _legacy(arc, c, "VALID", question="Is it forbidden to drive here, not allowed?")["polarity"] is False
    assert _legacy(arc, c, "INVALID")["polarity"] is False


def test_legacy_probe_leaves_plain_positive_ref_alone(arc) -> None:
    flags = _legacy(arc, {"op": "ref", "symbol_id": "may_claim"}, "VALID")
    assert flags == {"tautology": False, "polarity": False, "narrow_permission": False}


def test_legacy_probe_flags_narrow_permission_only_on_invalid(arc) -> None:
    c = {"op": "ref", "symbol_id": "may_apply_directly"}
    cands = ["may_apply_directly", "may_apply_to_court"]
    assert _legacy(arc, c, "INVALID", candidates=cands)["narrow_permission"] is True
    assert _legacy(arc, c, "VALID", candidates=cands)["narrow_permission"] is False


def test_legacy_probe_passes_tautology_through(arc) -> None:
    assert _legacy(arc, {"op": "ref", "symbol_id": "may_x"}, "VALID", tautology=True)["tautology"] is True


# ── logging / manifest ────────────────────────────────────────────────────────

def test_gate_log_lines_format_and_round_trip_through_table_parser(arc, table, tmp_path) -> None:
    lines = arc._gate_log_lines(
        fired=["policy_overlap", "question_unsupported"], hard=["question_matched"],
        finding_value="VALID", question_matched=False, conclusion_kind="ref",
        legacy={"tautology": False, "polarity": True, "narrow_permission": False})
    assert lines[0] == ("Gate reasons", "policy_overlap,question_unsupported,question_matched")
    assert lines[1] == ("Gate context", "finding=VALID matched=false conclusion_kind=ref")
    log = "\n".join(f"  {k:<16}: {v}" for k, v in lines) + "\n  Ground truth: yes   →   TRUE POSITIVE\n"
    path = tmp_path / "dev-1.txt"
    path.write_text(log)
    row = table.parse(path)
    assert row["gates"] == {"policy_overlap", "question_unsupported", "question_matched"}
    assert row["finding"] == "VALID" and row["matched"] is False and row["gold"] == "yes"
    assert row["legacy"] == {"polarity"} and row["has_legacy"] is True


def test_gate_log_lines_none_when_nothing_fired(arc) -> None:
    lines = arc._gate_log_lines(fired=[], hard=[], finding_value="INVALID", question_matched=True,
                                conclusion_kind="ref")
    assert lines[0] == ("Gate reasons", "none")
    assert len(lines) == 2  # no legacy line unless asked


def test_gate_config_manifest_is_empty_by_default(arc) -> None:
    import argparse
    args = argparse.Namespace(ablate_gate=[], question_unsupported_gate="strict",
                              ambiguity_gate="always", policy_overlap_gate="lexical",
                              legacy_answer_gates=False)
    assert arc._gate_config_manifest(args) == {}
    args.ablate_gate = ["ambiguity", "ambiguity", "fragmentation"]
    args.question_unsupported_gate = "invalid-ok"
    args.legacy_answer_gates = True
    assert arc._gate_config_manifest(args) == {
        "ablated_gates": ["ambiguity", "fragmentation"],
        "question_unsupported_gate": "invalid-ok",
        "legacy_answer_gates": True,
    }


def test_expression_op_value_handles_models_dicts_and_none(arc) -> None:
    assert arc._expression_op_value({"op": "bool"}) == "bool"
    assert arc._expression_op_value(None) == ""
    import types
    assert arc._expression_op_value(types.SimpleNamespace(op=types.SimpleNamespace(value="ref"))) == "ref"


def test_cli_exposes_gate_flags_with_prior_behavior_defaults(arc, capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        old = sys.argv
        sys.argv = ["arc_bench.py", "--help"]
        try:
            arc.main()
        finally:
            sys.argv = old
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for flag in ("--ablate-gate", "--question-unsupported-gate", "--ambiguity-gate",
                 "--policy-overlap-gate", "--legacy-answer-gates"):
        assert flag in out


def test_ablatable_and_mode_constants(arc) -> None:
    assert arc.ABLATABLE_GATES == {"policy_overlap", "scenario_structural", "question_unsupported",
                                   "question_structural", "fragmentation", "ambiguity"}
    assert not (set(arc.HARD_GATES) & arc.ABLATABLE_GATES)
    assert arc.QUESTION_UNSUPPORTED_GATE_MODES[0] == "strict"
    assert arc.AMBIGUITY_GATE_MODES[0] == "always"
    assert arc.POLICY_OVERLAP_GATE_MODES[0] == "lexical"


# ── bench/gate_ablation_table.py ──────────────────────────────────────────────

def _write(tmp_path, name, gates, finding, gold, legacy=None, matched="true"):
    text = f"  Gate reasons    : {gates}\n  Gate context    : finding={finding} matched={matched} conclusion_kind=ref\n"
    if legacy is not None:
        text += f"  Legacy gates    : {legacy}\n"
    text += f"  Ground truth: {gold}   →   x\n"
    (tmp_path / f"{name}.txt").write_text(text)


def test_table_sole_blocker_release_and_multi_gate(table, tmp_path, capsys) -> None:
    _write(tmp_path, "a", "none", "VALID", "yes")                                  # committed TP
    _write(tmp_path, "b", "question_unsupported", "INVALID", "no")                 # sole -> TN
    _write(tmp_path, "c", "question_unsupported", "VALID", "no")                   # sole -> FP
    _write(tmp_path, "d", "policy_overlap,ambiguity", "VALID", "yes")              # multi
    _write(tmp_path, "e", "question_matched", "INVALID", "no", matched="false")   # hard, sole
    _write(tmp_path, "f", "none", "SATISFIABLE_BUT_NOT_ENTAILED", "no")           # not conclusive
    (tmp_path / "g.txt").write_text("no instrumentation here\n")
    assert table.main([str(tmp_path), "--release", "question_unsupported,question_matched,bogus"]) == 0
    out = capsys.readouterr()
    assert "binary instrumented items: 6; conclusive: 5" in out.out
    assert "committed now      : TP=1 TN=0 FP=0 FN=0" in out.out
    assert "pre-gate           : TP=2 TN=2 FP=1 FN=0" in out.out
    assert "question_unsupported" in out.out and "n=  2  TP=0 TN=1 FP=1 FN=0" in out.out
    assert "question_matched (hard)" in out.out
    assert "  1  ambiguity+policy_overlap" in out.out
    # question_matched is hard: not releasable, so item e stays blocked; d needs two gates.
    assert "RELEASE SET ['question_unsupported']: newly committed n=2  TP=0 TN=1 FP=1 FN=0" in out.out
    assert "committed after    : TP=1 TN=1 FP=1 FN=0" in out.out
    assert "not releasable" in out.err


def test_table_legacy_probe(table, tmp_path, capsys) -> None:
    _write(tmp_path, "a", "none", "VALID", "no", legacy="narrow_permission=false polarity=true tautology=false")   # FP legacy catches
    _write(tmp_path, "b", "none", "VALID", "yes", legacy="narrow_permission=false polarity=false tautology=false") # TP kept
    _write(tmp_path, "c", "none", "INVALID", "no")                                                                  # old log, no legacy line
    assert table.main([str(tmp_path), "--legacy"]) == 0
    out = capsys.readouterr().out
    assert "conclusive items with a 'Legacy gates' line: 2" in out
    assert "legacy would veto  : n=1 TP=0 TN=0 FP=1 FN=0" in out
    assert "legacy would pass  : n=1 TP=1 TN=0 FP=0 FN=0" in out
    assert "polarity" in out
