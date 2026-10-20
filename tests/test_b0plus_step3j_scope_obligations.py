"""Step 3J proof obligation regressions; synthetic, score-agnostic, fail-closed."""
from __future__ import annotations

import copy
import json

import pytest

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3j_scope_obligations import (
    EvidenceError, audit_one, build, reports, risk_kinds, require_hash,
)


def seal(obj):
    obj = copy.deepcopy(obj)
    obj["evidence_sha256"] = canonical_sha(obj)
    return obj


def evidence(*, domain=True):
    fragment = {
        "fragment_id": "fragment-one", "text": (
            "You're also an agency worker if you look for work through modelling agencies. "
            "You're not an agency worker if you use an agency to find permanent employment."
            if domain else "There is a fee if you pay by corporate debit card."
        ), "source_verified": True, "source_offsets": {"start": 0, "end": 20},
    }
    dossier = seal({
        "item": "synthetic", "mode": "classical", "trace_consistent": True,
        "all_review_fragments_source_verified": True,
        "score": "ABSTAIN", "finding": "INVALID",
        "replay_core_rule_ids": ["r-1"],
        "core_witnesses": [{"rule_id": "r-1", "source_quote": "Your agency cannot refuse to pay.",
                            "quote_verified": True, "source_offsets": {"start": 200, "end": 232}}],
        "overlapping_fragments": [fragment],
        "question_text": "Can the agency refuse to pay?",
        "scenario_text": "The applicant signed up with a modelling agency.",
        "source_sha256": "a" * 64,
    })
    support = seal({
        "item": "synthetic", "mode": "classical", "trace_bound": True,
        "status": "scenario_supports_recorded_core",
        "source_evidence_sha256": dossier["evidence_sha256"],
        "scenario_sha256": "b" * 64,
        "rules": [{"rule_id": "r-1", "scenario_symbols": ["has_signed_up_to_modelling_agency"],
                   "premise_check": {"status": "entailed"}}],
    })
    return dossier, support


def test_domain_definition_remains_unresolved_when_scenario_uses_similar_words():
    d, s = evidence()
    result = audit_one(d, s)
    kinds = [x["kind"] for x in result["obligations"]]
    assert kinds.count("source_defined_domain_membership") == 1
    assert "participant_and_actor_binding" in kinds
    assert all(x["status"] == "unresolved" and x["certified"] is False for x in result["obligations"])
    assert not result["source_applicability_certified"] and not result["release_certified"]
    assert result["core_ids"] == ["r-1"]
    require_hash(result, "computed report")


def test_categorical_direct_prohibition_still_requires_fragment_review():
    d, s = evidence(domain=False)
    out = audit_one(d, s)
    assert len([o for o in out["obligations"] if o["kind"] == "unsupported_fragment_relevance"]) == 1
    assert len([o for o in out["obligations"] if o["kind"] == "source_defined_domain_membership"]) == 0
    assert not out["release_certified"]


def test_source_language_risk_cues_are_not_relevance_certificates():
    assert "actor_or_subject_domain_definition" in risk_kinds({"text": "You're an agency worker if you work temporarily for a hirer."})
    assert "possible_scope_or_exception" in risk_kinds({"text": "Not available unless registered."})
    assert "qualified_or_noncategorical_language" in risk_kinds({"text": "You may also have to file."})
    assert "potential_example_or_context" in risk_kinds({"text": "Action | Date: example row."})
    assert risk_kinds({"text": "This payment has a fixed fee."}) == ["unclassified_potentially_material"]


def test_mutated_report_or_source_link_is_rejected():
    d, s = evidence()
    d["scenario_text"] = "different actor"  # digest stale
    with pytest.raises(EvidenceError, match="altered"):
        audit_one(d, s)
    d, s = evidence()
    s["source_evidence_sha256"] = "x" * 64
    s["evidence_sha256"] = canonical_sha({k:v for k,v in s.items() if k != "evidence_sha256"})
    with pytest.raises(EvidenceError, match="not bound"):
        audit_one(d, s)


def test_inconsistent_core_ids_fail_closed():
    d, s = evidence()
    s["rules"][0]["rule_id"] = "r-different"
    s["evidence_sha256"] = canonical_sha({k:v for k,v in s.items() if k != "evidence_sha256"})
    with pytest.raises(EvidenceError, match="proof core differs"):
        audit_one(d, s)


def test_unbound_or_unentailed_proof_fails_closed():
    d, s = evidence()
    d["trace_consistent"] = False
    d["evidence_sha256"] = canonical_sha({k:v for k,v in d.items() if k != "evidence_sha256"})
    s["source_evidence_sha256"] = d["evidence_sha256"]
    s["evidence_sha256"] = canonical_sha({k:v for k,v in s.items() if k != "evidence_sha256"})
    with pytest.raises(EvidenceError, match="unbound"):
        audit_one(d, s)
    d, s = evidence()
    s["rules"][0]["premise_check"]["status"] = "not_entailed"
    s["evidence_sha256"] = canonical_sha({k:v for k,v in s.items() if k != "evidence_sha256"})
    with pytest.raises(EvidenceError, match="not every recorded"):
        audit_one(d, s)


def test_duplicate_fragment_or_missing_pair_fails_closed():
    d, s = evidence()
    d["overlapping_fragments"] += [copy.deepcopy(d["overlapping_fragments"][0])]
    d["evidence_sha256"] = canonical_sha({k:v for k,v in d.items() if k != "evidence_sha256"})
    s["source_evidence_sha256"] = d["evidence_sha256"]
    s["evidence_sha256"] = canonical_sha({k:v for k,v in s.items() if k != "evidence_sha256"})
    with pytest.raises(EvidenceError, match="duplicate fragments"):
        audit_one(d, s)
    d, s = evidence()
    with pytest.raises(EvidenceError, match="count mismatch"):
        build([d], [])


def test_output_never_contains_certified_release(tmp_path):
    d, s = evidence()
    out = build([d], [s])
    reports(tmp_path, out, archive_only=True)
    rows = json.loads((tmp_path / "scope_obligations.json").read_text())
    assert rows[0]["release_certified"] is False
    assert rows[0]["source_applicability_certified"] is False
    md = (tmp_path / "scope_obligations.md").read_text()
    assert "did not independently" in md
