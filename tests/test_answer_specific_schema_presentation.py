"""Offline schema and native-semantic controls, not new live performance evidence."""

import copy

import pytest
from jsonschema import Draft202012Validator, SchemaError, ValidationError
from test_answer_specific_fact_completion import AT, raw
from test_answer_specific_fact_completion_v2 import advance, envelope, prepared
from test_answer_specific_original_target_v353 import _custom_bundle, _mapping_evidence

from bench import answer_specific_fact_completion as V1
from bench import answer_specific_fact_completion_v2 as V2
from bench import answer_specific_original_target_v353 as P
from bench import answer_specific_schema_presentation as S


def test_presentation_preserves_noncomplete_mapping_shape_constraints():
    _, _, request = _custom_bundle(ordinary=2, uncertainty="Two predicates remain unreported.")
    schema = S.present_schema(request["response_schema"])
    validator = Draft202012Validator(schema["$defs"]["CandidateUncertaintyMapping"])
    mapping = {
        "mapping_kind": "compound",
        "source_fact_ids": ["a000", "a001"],
        "operator": "none",
        "status": "partial",
        "residual_uncertainty": "Neither source predicate has a reported value.",
        "reason": "Preserve both unknown predicates.",
        "evidence_ids": _mapping_evidence(request),
    }
    assert list(validator.iter_errors(mapping))
    mapping["operator"] = "all_of"
    validator.validate(mapping)


def test_normalization_visits_schema_locations_and_preserves_all_literal_data():
    literal = {"allOf": [], "anyOf": [], "enum": []}
    schema = {
        "type": "object",
        "properties": {"data": {"const": literal, "allOf": []}},
        "allOf": [{"required": ["data"], "allOf": []}],
        "$defs": {"unused": {"allOf": [], "default": literal, "examples": [literal]}},
        "dependentSchemas": {"data": {"allOf": []}},
        "additionalProperties": False,
        "x-literal-extension": literal,
    }
    before = copy.deepcopy(schema)
    fixed = S.present_schema(schema)
    assert schema == before
    assert fixed["properties"]["data"] == {"const": literal}
    assert fixed["allOf"] == [{"required": ["data"]}]
    assert fixed["$defs"]["unused"] == {"default": literal, "examples": [literal]}
    assert fixed["dependentSchemas"]["data"] == {}
    assert fixed["x-literal-extension"] == literal
    assert fixed["$schema"] == S.DIALECT
    Draft202012Validator(fixed).validate({"data": literal})
    with pytest.raises(ValidationError):
        Draft202012Validator(fixed).validate({})


@pytest.mark.parametrize(
    "schema",
    [
        {"anyOf": []},
        {"oneOf": []},
        {"enum": []},
        {"allOf": "bad"},
        {"properties": {"x": {"minItems": -1}}},
        {"$schema": "https://example.com/unknown-schema"},
    ],
)
def test_every_other_invalid_constraint_or_dialect_still_fails(schema):
    before = copy.deepcopy(schema)
    with pytest.raises(ValueError):
        S.present_schema(schema)
    assert schema == before


def test_repeat_validation_reuses_only_an_identical_valid_schema(monkeypatch):
    original = Draft202012Validator.check_schema
    seen = []

    def checked(cls, schema):
        seen.append(copy.deepcopy(schema))
        original(schema)

    monkeypatch.setattr(Draft202012Validator, "check_schema", classmethod(checked))
    schema = {"type": "object", "required": ["field"]}
    S.check_schema(schema)
    S.check_schema(copy.deepcopy(schema))
    assert len(seen) == 1

    # A naive JSON key would convert this invalid tuple to the valid cached list.
    schema["required"] = ("field",)
    with pytest.raises(ValueError, match="invalid response schema"):
        S.check_schema(schema)
    schema["required"] = ["different"]
    S.check_schema(schema)
    assert len(seen) == 3


@pytest.mark.parametrize("answer", ["yes", "no"])
@pytest.mark.parametrize(
    "conditions",
    [
        {"ordinary": 0, "activations": 0, "overrides": 0},
        {"ordinary": 2, "activations": 0, "overrides": 0},
        {"ordinary": 1, "activations": 2, "overrides": 0},
        {"ordinary": 1, "activations": 1, "overrides": 2},
    ],
)
@pytest.mark.parametrize(
    "uncertainty", [None, "Two candidate caveats remain independently assessed."]
)
def test_real_review_shapes_keep_every_nonempty_constraint(answer, conditions, uncertainty):
    bundle, proposal, request = _custom_bundle(answer=answer, uncertainty=uncertainty, **conditions)
    if uncertainty is not None:
        wire = copy.deepcopy(proposal["wire_answer"])
        wire["uncertainties"].append(
            {**wire["uncertainties"][0], "description": "A distinct second caveat."}
        )
        proposal = P.validate_proposal(bundle, "original", raw(wire))
        assert proposal["status"] == "valid"
        request = P.prepare_review_request(bundle, proposal)
        assert len(request["frozen_candidate"]["uncertainties"]) == 2
    before = copy.deepcopy(request["response_schema"])
    fixed = S.present_schema(before)
    Draft202012Validator.check_schema(fixed)
    assert request["response_schema"] == before

    # All changes must be removal of [] under allOf; dialect declaration is new.
    def compare(old, new):
        if isinstance(old, dict):
            expected_keys = set(old) - ({"allOf"} if old.get("allOf") == [] else set())
            assert set(new) == expected_keys
            for k in expected_keys:
                compare(old[k], new[k])
        elif isinstance(old, list):
            assert len(old) == len(new)
            for a, b in zip(old, new, strict=True):
                compare(a, b)
        else:
            assert old == new

    compare(before, {k: v for k, v in fixed.items() if k != "$schema"})


@pytest.mark.parametrize("answer", ["yes", "no"])
@pytest.mark.parametrize(
    "kind,material,force_retain",
    [
        (None, False, False),
        ("missing_source", False, False),
        ("missing_source", True, True),
        ("missing_source", True, False),
    ],
)
def test_new_profile_matches_native_blockers_and_reduction(answer, kind, material, force_retain):
    value = "true" if answer == "yes" else "false"
    old = prepared(value)[-1]
    new = prepared(value, basis_changes={"schema_presentation_profile": S.PROFILE})[-1]
    before = copy.deepcopy(new)
    results = []
    for draft in [old, new]:
        captures = {}
        for stage in V2.STAGES:
            outcome = V2.evaluate_continuation(draft, captures)
            req = outcome["next_request"]
            if draft is new:
                assert req["schema_presentation_profile"] == S.PROFILE
                assert req["protocol"] == V2.PROTOCOL + "/" + S.PROFILE + "/" + stage
                Draft202012Validator.check_schema(req["response_schema"])
            else:
                assert "schema_presentation_profile" not in req
            body = envelope(
                stage,
                req,
                answer=answer,
                uncertainty_kind=kind,
                material=material,
                force_retain=force_retain,
            )
            Draft202012Validator(req["response_schema"]).validate(body)
            captures[stage] = V2.capture_response(
                stage, req, raw(body), capture_id=stage, captured_at=AT
            )
        results.append(V2.evaluate_continuation(draft, captures))
    assert results[0]["continuation"]["answer"] == results[1]["continuation"]["answer"]
    assert results[0]["continuation"]["status"] == results[1]["continuation"]["status"]
    assert results[0]["stages"][-1]["status"] == results[1]["stages"][-1]["status"]
    assert results[0]["stages"][-1].get("blockers") == results[1]["stages"][-1].get("blockers")
    if material and force_retain:
        assert results[1]["continuation"]["status"] == "review_invalid"
        assert results[1]["continuation"]["answer"] not in {"yes", "no"}
    assert new == before


@pytest.mark.parametrize("mutation", ["missing", "foreign-citation", "wrong-basis"])
def test_formal_schema_and_native_validation_still_reject_mandatory_review_violations(mutation):
    draft = prepared(basis_changes={"schema_presentation_profile": S.PROFILE})[-1]
    captures = {}
    out = advance(draft, captures, until="review")
    request = out["next_request"]
    body = envelope("review", request)
    if mutation == "missing":
        del body["response"]["literal_target_truth"]
    elif mutation == "foreign-citation":
        body["response"]["literal_target_truth"]["evidence_ids"] = ["foreign"]
    else:
        body["assessment_basis"] = "external_verification"
    with pytest.raises(ValidationError):
        Draft202012Validator(request["response_schema"]).validate(body)
    captures["review"] = V2.capture_response(
        "review", request, raw(body), capture_id="bad", captured_at=AT
    )
    final = V2.evaluate_continuation(draft, captures)
    assert final["continuation"]["answer"] not in {"yes", "no"}
    assert final["continuation"]["status"] == "review_invalid"


def test_opt_in_profile_is_pinned_in_session_and_cannot_borrow_a_legacy_capture(tmp_path):
    b, p, plan, basis, ev, cr, draft = prepared(
        basis_changes={"schema_presentation_profile": S.PROFILE}
    )
    root = tmp_path / "new-session"
    manifest = V2.start_session(root, b, p, plan["specification"], basis["specification"])
    assert manifest["schema_presentation_profile"] == S.PROFILE
    for name, value in [("evidence.json", ev), ("context.json", cr), ("draft.json", draft)]:
        V1._write(root / name, value)
    outcome = V2.session_outcome(root)
    old = prepared()[-1]
    req = V2.evaluate_continuation(old, {})["next_request"]
    capture = V2.capture_response(
        "target", req, raw(envelope("target", req)), capture_id="old", captured_at=AT
    )
    assert req["request_sha256"] != outcome["next_request"]["request_sha256"]
    with pytest.raises(ValueError):
        V2.evaluate_continuation(draft, {"target": capture})
    changed = copy.deepcopy(manifest)
    del changed["schema_presentation_profile"]
    V1._read(root / "session-v2.json")
    (root / "session-v2.json").write_bytes(raw(changed))
    with pytest.raises(ValueError):
        V2.session_outcome(root)


def test_legacy_schema_bug_is_preserved_in_legacy_profile():
    draft = prepared()[-1]
    req = advance(draft, {}, until="review")["next_request"]
    with pytest.raises(SchemaError):
        Draft202012Validator.check_schema(req["response_schema"])
    assert "schema_presentation_profile" not in draft["assessment_basis"]["specification"]


def test_new_profile_still_requires_external_verification_when_target_demands_it():
    draft = prepared(
        basis_changes={"schema_presentation_profile": S.PROFILE, "basis": "external_verification"}
    )[-1]
    out = V2.evaluate_continuation(draft, {})
    assert out["next_request"] is None
    assert out["continuation"]["status"] == "external_verification_required"


def test_missing_schema_dependency_exits_cli_before_request_creation(tmp_path, monkeypatch, capsys):
    b, p, plan, basis, ev, cr, draft = prepared(
        basis_changes={"schema_presentation_profile": S.PROFILE}
    )
    root = tmp_path / "new-session"
    V2.start_session(root, b, p, plan["specification"], basis["specification"])
    for name, value in [("evidence.json", ev), ("context.json", cr), ("draft.json", draft)]:
        V1._write(root / name, value)
    import builtins

    original = builtins.__import__

    def unavailable(name, *args, **kwargs):
        if name == "jsonschema":
            raise ImportError("fixture: unavailable")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", unavailable)
    assert V2.main(["next", "--session", str(root)]) == 2
    assert "declared jsonschema dev dependency" in capsys.readouterr().err
    assert not (root / "request-target.json").exists()
    assert not list(root.glob("capture-*.json"))
