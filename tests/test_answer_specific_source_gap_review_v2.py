"""V2 source-gap review requires exact-target necessity and overlap accounting."""

import copy

from jsonschema import Draft202012Validator
from test_answer_specific_original_target_v343 import citations, raw
from test_answer_specific_original_target_v353 import _custom_bundle
from test_answer_specific_source_gap_review_v1 import cited, finding
from test_answer_specific_source_gap_review_v1 import reply as v1_reply

from bench import answer_specific_source_gap_review_v2 as G


def _necessity():
    return {
        "target_dependency": (
            "The exact frozen target cannot be decided until this source rule is known."
        ),
        "source_insufficiency": (
            "The cited supplied policy states no rule deciding this target dependency."
        ),
        "nonmaterial_alternative_distinction": (
            "This dependency is part of the frozen target, not a demand to exclude every "
            "imaginable route."
        ),
        "quantifier_scope": "exact_frozen_target",
    }


def _with_v2_fields(req, value):
    for gap in value["gaps"].values():
        if gap["kind"] == "missing_necessary_rule":
            gap["necessity_derivation"] = _necessity()
    value["gap_relationships"] = {
        pair_id: {
            "relation": "distinct",
            "reason": "The two proposed findings concern different target dependencies.",
        }
        for pair_id in req["gap_relationship_pairs"]
    }
    return value


def _prepared(count=1):
    bundle, prop, base = _custom_bundle()
    req = G.prepare_review_request(bundle, prop, [finding(base) for _ in range(count)])
    return bundle, prop, req


def test_missing_necessary_rule_requires_explicit_exact_target_derivation():
    bundle, prop, req = _prepared()
    value = v1_reply(req, kind="missing_necessary_rule")
    value["gap_relationships"] = {}
    validator = Draft202012Validator(req["response_schema"])
    assert list(validator.iter_errors(value))
    assert G.validate_review(bundle, prop, req, raw(value))["status"] == "invalid"

    value = _with_v2_fields(req, value)
    validator.validate(value)
    result = G.validate_review(bundle, prop, req, raw(value))
    assert result["status"] == "valid"
    assert result["decision"] == "reject"


def test_missing_rule_schema_does_not_admit_an_exhaustive_world_quantifier():
    bundle, prop, req = _prepared()
    value = _with_v2_fields(req, v1_reply(req, kind="missing_necessary_rule"))
    value["gaps"]["g000"]["necessity_derivation"]["quantifier_scope"] = (
        "exhaustive_unreported_world"
    )
    assert list(Draft202012Validator(req["response_schema"]).iter_errors(value))
    assert G.validate_review(bundle, prop, req, raw(value))["status"] == "invalid"


def _mixed_pair(req):
    value = _with_v2_fields(req, v1_reply(req, kind="unsupported_alternative"))
    value["gaps"]["g001"] = {
        **cited(req),
        "kind": "missing_necessary_rule",
        "minimal_proposition": "Whether the exact target depends on a separate source rule.",
        "needed_rule": "The source rule that directly decides that exact dependency.",
        "necessity_derivation": _necessity(),
    }
    value["decision"] = "reject"
    return value


def test_same_dependency_cannot_be_nonmaterial_in_one_gap_and_blocking_in_another():
    bundle, prop, req = _prepared(count=2)
    value = _mixed_pair(req)
    value["gap_relationships"]["g000__g001"] = {
        "relation": "same_dependency",
        "reason": "Both findings refer to the same alleged alternative route.",
    }
    Draft202012Validator(req["response_schema"]).validate(value)
    result = G.validate_review(bundle, prop, req, raw(value))
    assert result["status"] == "invalid"
    assert "same dependency" in result["error"]


def test_shared_subject_can_remain_mixed_only_with_an_explicit_distinct_dependency():
    bundle, prop, req = _prepared(count=2)
    value = _mixed_pair(req)
    value["gap_relationships"]["g000__g001"] = {
        "relation": "shared_subject_distinct_dependency",
        "reason": (
            "The first finding is a hypothetical workaround; the second concerns a separate rule "
            "that the frozen target itself requires."
        ),
    }
    Draft202012Validator(req["response_schema"]).validate(value)
    result = G.validate_review(bundle, prop, req, raw(value))
    assert result["status"] == "valid"
    assert result["decision"] == "reject"


def test_relationship_inventory_is_complete_and_code_owned():
    bundle, prop, req = _prepared(count=2)
    assert req["gap_relationship_pairs"] == {"g000__g001": ["g000", "g001"]}
    value = _mixed_pair(req)
    value["gap_relationships"] = {}
    assert list(Draft202012Validator(req["response_schema"]).iter_errors(value))
    assert G.validate_review(bundle, prop, req, raw(value))["status"] == "invalid"

    changed = copy.deepcopy(req)
    changed["gap_relationship_pairs"] = {}
    changed = G.legacy._seal({k: v for k, v in changed.items() if k != "request_sha256"})
    try:
        G.verify_review_request(bundle, prop, changed)
    except ValueError as error:
        assert "relationship inventory" in str(error) or "binding changed" in str(error)
    else:
        raise AssertionError("tampered relationship inventory was accepted")
