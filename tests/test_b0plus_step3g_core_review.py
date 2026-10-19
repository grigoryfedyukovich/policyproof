"""Step 3G regressions: bind actual replay core; do not manufacture source trust."""
import json
from pathlib import Path

from bench.b0plus_step3g_core_review import (
    _has_consistent_unsat, _proof_rules, assess_review, blank_review,
    canonical_sha, make_dossier, run,
)


def _witness():
    return {
        "rule_id": "r-009", "quote_verified": True,
        "source_quote": "You cannot pay by personal credit card.",
        "source_offsets": {"start": 0, "end": 39},
        "source_condition": {"op": "bool", "bool_value": True},
        "guard": {"op": "bool", "bool_value": True},
        "assertion_antecedent": {"op": "bool", "bool_value": True},
        "replay_rendered_rule": 'RULE r-009 "Boolean condition / pay by personal credit card"\nWHEN TRUE\nASSERT TRUE IMPLIES must not pay by personal credit card',
        "exceptions": [], "relationship": "potential_negative_modal_witness",
    }


def _row():
    return {
        "item": "sample", "mode": "classical", "finding": "INVALID", "score": "ABSTAIN",
        "runtime_matched": True, "gate_reasons": "policy_overlap",
        "query_symbols": ["may_pay_by_personal_credit_card"],
        "witness_rules": [_witness()], "overlapping_unsupported_fragments": [
            {"text": "Bank transfers usually arrive same day.", "reason": "prediction",
             "source_verified": True, "source_offsets": {"start": 40, "end": 79}},
        ], "missing_or_unresolved_source_overlap": False,
    }


def _experiment(tmp_path, *, core="r-009", find="INVALID", checks="premises=sat; premises_and_conclusion=unsat"):
    root = tmp_path / "exp"
    folder = root / "frozen" / "sample"
    folder.mkdir(parents=True)
    src = "You cannot pay by personal credit card. Bank transfers usually arrive same day."
    (folder / "formalize_car.prompt.txt").write_text("header\nINPUT:\n" + json.dumps({"text": src}))
    for name, field in (("question.prompt.txt", "question"), ("scenario.prompt.txt", "scenario")):
        (folder / name).write_text("header\nINPUT:\n" + json.dumps({field: src}))
    for f in ["formalize_car.json", "scenario.json", "question.json"]:
        (folder / f).write_text("{}\n")
    logpath = root / "runs" / "classical" / "logs" / "sample.txt"
    logpath.parent.mkdir(parents=True)
    logpath.write_text(f"  Rules           : {core}\n  Finding         : {find}\n  Solver checks   : {checks}\n"
        + '  [r-009] RULE r-009 "Boolean condition / pay by personal credit card"\nWHEN TRUE\nASSERT TRUE IMPLIES must not pay by personal credit card\nSOURCE span-example\n')
    return root, src


def test_valid_and_invalid_uses_actual_log_unsat_key():
    assert _has_consistent_unsat("INVALID", "Solver checks: premises=sat; premises_and_conclusion=unsat")
    assert _has_consistent_unsat("VALID", "Solver checks: premises=sat; premises_and_not_conclusion=unsat")
    assert not _has_consistent_unsat("VALID", "Solver checks: premises_and_conclusion=unsat")
    assert not _has_consistent_unsat("INVALID", "Solver checks: premises_and_conclusion=sat")


def test_core_extraction_rejects_bad_format_and_empty():
    assert _proof_rules("Rules: r-007,r-009") == ("r-007", "r-009")
    assert _proof_rules("Rules: r-009; r-024") == ("r-009", "r-024")
    assert _proof_rules("No rule metadata") == ()
    assert _proof_rules("Rules: ???") == ()


def test_real_core_binding_and_source_digest(tmp_path):
    root, _ = _experiment(tmp_path)
    out = make_dossier(root, _row())
    assert out["trace_consistent"]
    assert out["replay_core_rule_ids"] == ["r-009"]
    assert out["core_witnesses"][0]["rule_id"] == "r-009"
    assert out["solver_trace_unsat_check"]
    assert len(out["evidence_sha256"]) == 64


def test_candidate_rule_is_not_a_core_when_trace_uses_other_rule(tmp_path):
    root, _ = _experiment(tmp_path, core="r-024")
    out = make_dossier(root, _row())
    assert out["unresolved_core_rule_ids"] == ["r-024"]
    assert not out["trace_consistent"]


def test_missing_or_unknown_core_fails_closed(tmp_path):
    for core in ("", "r-009,r-010"):
        root, _ = _experiment(tmp_path / core.replace(",", "_"), core=core)
        assert not make_dossier(root, _row())["trace_consistent"]


def test_review_requires_every_fragment_and_all_checks(tmp_path):
    root, source = _experiment(tmp_path)
    dossier = make_dossier(root, _row())
    blank = blank_review(dossier)
    default = assess_review(dossier, blank, source)
    assert default["review_valid"] and not default["reviewed_candidate"]
    assert not default["release_certified"]
    blank["fragments"] = []
    assert assess_review(dossier, blank, source)["reason"] == "missing_extra_or_duplicate_fragment_review"
    blank = blank_review(dossier)
    blank["evidence_sha256"] = "stale"
    assert assess_review(dossier, blank, source)["reason"] == "stale_or_wrong_evidence"


def test_evidence_bound_candidate_is_still_not_certificate(tmp_path):
    root, source = _experiment(tmp_path)
    dossier = make_dossier(root, _row())
    review = blank_review(dossier)
    for entry in review["checks"].values():
        entry.update(verdict="supported", evidence="You cannot pay by personal credit card.", reason="reviewer checked")
    for entry in review["fragments"]:
        entry.update(verdict="non_defeating", evidence="Bank transfers usually arrive same day.", reason="different action")
    status = assess_review(dossier, review, source)
    assert status["review_valid"] and status["reviewed_candidate"]
    assert not status["release_certified"]
    review["fragments"][0]["evidence"] = "invented evidence"
    assert assess_review(dossier, review, source)["reason"] == "missing_or_unanchored_evidence"


def test_source_and_replay_mutations_invalidate_freshness(tmp_path):
    root, source = _experiment(tmp_path)
    old = make_dossier(root, _row())
    review = blank_review(old)
    path = root / "runs" / "classical" / "logs" / "sample.txt"
    path.write_text(path.read_text() + "# modified\n")
    new = make_dossier(root, _row())
    assert old["evidence_sha256"] != new["evidence_sha256"]
    assert assess_review(new, review, source)["reason"] == "stale_or_wrong_evidence"


def test_report_never_licenses_release_on_incomplete_current_evidence(tmp_path):
    # Synthetic snapshots are covered by Step 3E freeze/hash tests; here verify
    # that a non-conclusive or unmatched candidate can never become trace-bound.
    root, _ = _experiment(tmp_path)
    row = _row()
    row["runtime_matched"] = False
    assert not make_dossier(root, row)["trace_consistent"]
    row = _row()
    row["finding"] = "SATISFIABLE_BUT_NOT_ENTAILED"
    assert not make_dossier(root, row)["trace_consistent"]


def test_replay_rule_listing_mismatch_fails_closed(tmp_path):
    root, _ = _experiment(tmp_path)
    good = make_dossier(root, _row())
    assert good["core_rules_match_replay_listing"] is True
    mutated = _row()
    mutated["witness_rules"][0]["replay_rendered_rule"] = (
        'RULE r-009 "Boolean condition / pay by personal credit card"\n'
        'WHEN NOT fee waived\nASSERT TRUE IMPLIES must not pay by personal credit card'
    )
    bad = make_dossier(root, mutated)
    assert not bad["core_rules_match_replay_listing"]
    assert not bad["trace_consistent"]
    assert assess_review(bad, blank_review(bad), "You cannot pay by personal credit card.")["release_certified"] is False
