"""The prospective grammar derives syntax without repairing source semantics."""

import copy

import pytest
import test_source_observation_profile as fixture

from bench import compact_source_authoring as compact


def inputs():
    public, target, source, parent, rule, obs, *_ = fixture.case()
    draft = compact.from_strict_drafts(
        rule["contract"],
        obs["contract"],
        [dict(check_id="not_books", reason="Audited supplementary observation.")],
    )
    return public, target, parent, source, draft


def test_materialization_preserves_semantics_and_generates_disjoint_names():
    public, target, parent, source, draft = inputs()
    original = copy.deepcopy(draft)
    result = compact.materialize(public, target, parent, source, draft)
    assert draft == original
    rebuilt = compact.from_strict_drafts(
        result["rule_draft"], result["observation_draft"], result["scope_reviews"]
    )
    assert compact.SourceDraft.model_validate(rebuilt) == compact.SourceDraft.model_validate(draft)
    checks = result["observation_draft"]["observation_checks"]
    unknowns = result["observation_draft"]["required_uncertainties"]
    assert {c["check_id"] for c in checks}.isdisjoint(u["check_id"] for u in unknowns)
    assert checks[1]["predicate_ids"] == ["books"]
    assert unknowns[0]["predicate_ids"] == ["advertising"]
    compact.verify_materialization(public, target, parent, source, draft, result)
    result["observation_draft"]["observation_checks"][0]["expression"] = dict(
        op="bool", bool_value=True
    )
    with pytest.raises(ValueError, match="differs"):
        compact.verify_materialization(public, target, parent, source, draft, result)


@pytest.mark.parametrize(
    "mutation",
    [
        "inventory",
        "identity",
        "unknown",
        "duplicate",
        "citation",
        "scope",
        "nonfact",
        "uncertainty",
    ],
)
def test_bad_semantic_or_redundant_metadata_remains_fatal(mutation):
    public, target, parent, source, draft = inputs()
    if mutation == "inventory":
        draft["rule_draft"]["target_parts"][0]["predicate_ids"] = []
    elif mutation == "identity":
        draft["observation_draft"]["observation_checks"][0]["check_id"] = "manual"
    elif mutation == "unknown":
        draft["observation_draft"]["observation_checks"][0]["expression"] = dict(
            op="ref", symbol_id="invented"
        )
    elif mutation == "duplicate":
        draft["rule_draft"]["predicates"].append(
            copy.deepcopy(draft["rule_draft"]["predicates"][0])
        )
    elif mutation == "citation":
        draft["rule_draft"]["target_parts"][0]["source_quote_ids"] = ["invented"]
    elif mutation == "scope":
        draft["scope_reviews"][0]["observation_index"] = 0
    elif mutation == "nonfact":
        draft["rule_draft"]["necessary_conditions"][0]["condition"] = dict(
            op="ref", symbol_id="eligible"
        )
    elif mutation == "uncertainty":
        draft["observation_draft"]["required_uncertainties"][0]["symbol_ids"] = ["invented"]
    with pytest.raises(ValueError):
        compact.materialize(public, target, parent, source, draft)


def test_byte_entry_point_binds_actual_response_not_just_semantics():
    public, target, parent, source, draft = inputs()
    raw = compact.profile.canonical(draft)
    first = compact.materialize_bytes(public, target, parent, source, raw)
    second = compact.materialize_bytes(public, target, parent, source, raw + b"\n")
    assert first["rule_draft"] == second["rule_draft"]
    assert first["receipt"]["compact_sha256"] == second["receipt"]["compact_sha256"]
    assert first["receipt"]["raw_response_sha256"] != second["receipt"]["raw_response_sha256"]
    with pytest.raises(ValueError):
        compact.materialize_bytes(public, target, parent, source, raw + b"\\n")
