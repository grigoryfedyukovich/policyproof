"""Offline qualification for the opt-in target citation-domain schema profile."""

import copy

import pytest
from jsonschema import Draft202012Validator, ValidationError
from test_answer_specific_fact_completion import AT, raw
from test_answer_specific_fact_completion_v2 import envelope, prepared

from bench import answer_specific_fact_completion as V1
from bench import answer_specific_fact_completion_v2 as V2
from bench import answer_specific_reference_v3 as R
from bench import answer_specific_schema_presentation as S


LEGACY_HASHES = {
    None: {
        "basis": "ce90efc08239d7404d77bcf19beeec966a35b90a7c0f129b72a89fc09e2e5cb9",
        "native_target": "977d3bbce84a459e28c5bc8a4539e4ea008d73d3a98d8a1eca93aa624d9d1bc0",
        "rebinding_target": "3467f5d2c3ffffa191f067ee8e09d89f28bbb7e073086f064326ac0e13e48b39",
        "presented_target": "6d389669a53e73e3b10dbe6a03a06b244fbf0cf2b5a6498b04f96a565f7aa8f1",
        "session": "228747906ddf7b32cd5d1c651b7db90cb16011f8249f026fd02eabbe707fe19e",
    },
    S.PROFILE: {
        "basis": "ead8fa7ae1998283b8cfb545dde30eefe87d5868a63fe060fe09bcd60f66a32e",
        "native_target": "834461e7851ecbe30cb3d7c70e3ddfa4d71c348c081c75680c15df5825e857a6",
        "rebinding_target": "1b745a04079711373ce7c035132dc25ef4be147cfa877d1c6f5a2a98ac445583",
        "presented_target": "bf2fccacd93a5dd8bfb53bc3027a9576cdb0f0382197bf43b75ce077432693e3",
        "session": "108b511f9d189dc194f4c786cf9a990aec56b7a22f51febf1485c9533bd18740",
    },
}


def _native_target(draft):
    original = draft["original_bundle"]["target_request"]
    return R.prepare_target_request(
        draft["new_public"],
        source_snapshot_identity=original["source_snapshot_identity"],
        protocol=original["protocol"],
    )


def _ids(request, *sources):
    return [
        entry["citation_id"]
        for entry in request["citation_catalog"]
        if entry["source"] in sources
    ]


def _domain_schema():
    return {
        "type": "object",
        "required": ["target", "policy_evidence_ids"],
        "properties": {
            "target": {"$ref": "#/$defs/LiteralTarget"},
            "policy_evidence_ids": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string"},
            },
            "unrelated_evidence_ids": {
                "type": "array",
                "items": {"type": "string"},
            },
        },
        "$defs": {
            "LiteralTarget": {
                "type": "object",
                "required": ["question_evidence_ids"],
                "properties": {
                    "question_evidence_ids": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string"},
                    },
                    "context_evidence_ids": {
                        "type": "array",
                        "default": [],
                        "items": {"type": "string"},
                    },
                },
            }
        },
    }


def _catalog():
    return [
        {"citation_id": "q1", "source": "question"},
        {"citation_id": "s1", "source": "scenario"},
        {"citation_id": "p1", "source": "policy_text"},
        {"citation_id": "s2", "source": "scenario"},
        {"citation_id": "p2", "source": "policy_text"},
    ]


def test_target_domain_binder_preserves_order_shape_and_inputs():
    schema = _domain_schema()
    catalog = _catalog()
    schema_before = copy.deepcopy(schema)
    catalog_before = copy.deepcopy(catalog)
    bound = S.bind_target_citation_domains(schema, catalog)
    assert schema == schema_before and catalog == catalog_before
    policy = bound["properties"]["policy_evidence_ids"]
    literal = bound["$defs"]["LiteralTarget"]["properties"]
    assert policy["items"]["enum"] == ["p1", "p2"]
    assert literal["question_evidence_ids"]["items"]["enum"] == ["q1"]
    assert literal["context_evidence_ids"]["items"]["enum"] == ["q1", "s1", "s2"]
    assert policy["uniqueItems"] is True
    assert literal["question_evidence_ids"]["uniqueItems"] is True
    assert literal["context_evidence_ids"]["uniqueItems"] is True
    assert literal["context_evidence_ids"]["default"] == []
    assert bound["properties"]["unrelated_evidence_ids"] == schema_before["properties"][
        "unrelated_evidence_ids"
    ]

    reordered = [catalog[1], catalog[0], *catalog[2:]]
    rebound = S.bind_target_citation_domains(schema, reordered)
    assert rebound["$defs"]["LiteralTarget"]["properties"]["context_evidence_ids"]["items"][
        "enum"
    ] == ["s1", "q1", "s2"]


@pytest.mark.parametrize(
    "catalog_change",
    [
        lambda c: [x for x in c if x["source"] != "policy_text"],
        lambda c: [x for x in c if x["source"] != "question"],
        lambda c: c + [{"citation_id": "q1", "source": "question"}],
        lambda c: c + [{"citation_id": "x1", "source": "other"}],
    ],
)
def test_target_domain_binder_rejects_malformed_catalogs(catalog_change):
    catalog = catalog_change(_catalog())
    with pytest.raises(ValueError):
        S.bind_target_citation_domains(_domain_schema(), catalog)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda s: s["properties"].pop("policy_evidence_ids"),
        lambda s: s["properties"]["policy_evidence_ids"].pop("minItems"),
        lambda s: s["$defs"].pop("LiteralTarget"),
        lambda s: s["$defs"]["LiteralTarget"]["required"].remove("question_evidence_ids"),
        lambda s: s["$defs"]["LiteralTarget"]["properties"]["context_evidence_ids"].update(
            items={"type": "integer"}
        ),
    ],
)
def test_target_domain_binder_rejects_malformed_expected_schema(mutation):
    schema = _domain_schema()
    mutation(schema)
    with pytest.raises(ValueError):
        S.bind_target_citation_domains(schema, _catalog())


def test_target_request_enforces_exact_native_domains_and_duplicate_rules():
    draft = prepared(
        basis_changes={"schema_presentation_profile": S.CITATION_DOMAINS_PROFILE}
    )[-1]
    before = copy.deepcopy(draft)
    request = V2.evaluate_continuation(draft, {})["next_request"]
    assert draft == before
    assert request["schema_presentation_profile"] == S.CITATION_DOMAINS_PROFILE
    assert request["protocol"] == V2.PROTOCOL + "/" + S.CITATION_DOMAINS_PROFILE + "/target"

    response = request["response_schema"]["properties"]["response"]["properties"]
    literal = request["response_schema"]["$defs"]["LiteralTarget"]["properties"]
    assert response["policy_evidence_ids"]["items"]["enum"] == _ids(request, "policy_text")
    assert literal["question_evidence_ids"]["items"]["enum"] == _ids(request, "question")
    assert literal["context_evidence_ids"]["items"]["enum"] == _ids(
        request, "question", "scenario"
    )

    native = _native_target(draft)
    good = envelope("target", request)
    Draft202012Validator(request["response_schema"]).validate(good)
    assert R.validate_target_qualification(native, raw(good["response"]))["status"] == "valid"

    empty_context = copy.deepcopy(good)
    empty_context["response"]["target"]["context_evidence_ids"] = []
    Draft202012Validator(request["response_schema"]).validate(empty_context)
    assert R.validate_target_qualification(native, raw(empty_context["response"]))["status"] == "valid"

    policy, question = _ids(request, "policy_text")[0], _ids(request, "question")[0]
    scenario = _ids(request, "scenario")[0]
    mutations = []
    wrong_policy = copy.deepcopy(good)
    wrong_policy["response"]["policy_evidence_ids"] = [scenario]
    mutations.append(wrong_policy)
    wrong_question = copy.deepcopy(good)
    wrong_question["response"]["target"]["question_evidence_ids"] = [policy]
    mutations.append(wrong_question)
    wrong_context = copy.deepcopy(good)
    wrong_context["response"]["target"]["context_evidence_ids"] = [policy]
    mutations.append(wrong_context)
    foreign = copy.deepcopy(good)
    foreign["response"]["target"]["question_evidence_ids"] = ["foreign"]
    mutations.append(foreign)
    duplicate = copy.deepcopy(good)
    duplicate["response"]["target"]["question_evidence_ids"] = [question, question]
    mutations.append(duplicate)

    for bad in mutations:
        with pytest.raises(ValidationError):
            Draft202012Validator(request["response_schema"]).validate(bad)
        assert R.validate_target_qualification(native, raw(bad["response"]))["status"] == "invalid"


def test_wrong_frozen_target_is_rejected_by_schema_and_native_continuation_gate():
    draft = prepared(
        basis_changes={"schema_presentation_profile": S.CITATION_DOMAINS_PROFILE}
    )[-1]
    request = V2.evaluate_continuation(draft, {})["next_request"]
    body = envelope("target", request)
    body["response"]["target"]["yes_means"] = "Changed target meaning."
    with pytest.raises(ValidationError):
        Draft202012Validator(request["response_schema"]).validate(body)
    capture = V2.capture_response(
        "target", request, raw(body), capture_id="wrong-target", captured_at=AT
    )
    result = V2.evaluate_continuation(draft, {"target": capture})
    assert result["continuation"]["status"] == "target_invalid"
    assert result["continuation"]["answer"] not in {"yes", "no"}


def test_target_hardening_does_not_mutate_native_request_or_advertise_later_stages():
    draft = prepared(
        basis_changes={"schema_presentation_profile": S.CITATION_DOMAINS_PROFILE}
    )[-1]
    native_target = _native_target(draft)
    rebinding = V1._target_request(draft, native_target)
    before = copy.deepcopy(rebinding)
    presented = V2._present_request("target", rebinding, draft)
    assert rebinding == before
    assert presented["public"] == rebinding["public"]
    assert presented["citation_catalog"] == rebinding["citation_catalog"]

    first = V2.evaluate_continuation(draft, {})
    target_request = first["next_request"]
    capture = V2.capture_response(
        "target",
        target_request,
        raw(envelope("target", target_request)),
        capture_id="target",
        captured_at=AT,
    )
    second = V2.evaluate_continuation(draft, {"target": capture})
    assert second["next_stage"] == "interpretation"
    assert second["next_request"]["schema_presentation_profile"] == S.PROFILE
    assert second["next_request"]["protocol"] == V2.PROTOCOL + "/" + S.PROFILE + "/interpretation"


@pytest.mark.parametrize("profile", [None, S.PROFILE])
def test_preexisting_default_and_v1_hashes_are_exactly_preserved(profile, tmp_path):
    changes = {} if profile is None else {"schema_presentation_profile": profile}
    b, p, plan, basis, _, _, draft = prepared(basis_changes=changes)
    native = _native_target(draft)
    rebinding = V1._target_request(draft, native)
    presented = V2.evaluate_continuation(draft, {})["next_request"]
    session = V2.start_session(
        tmp_path / ("none" if profile is None else "v1"),
        b,
        p,
        plan["specification"],
        basis["specification"],
    )
    expected = LEGACY_HASHES[profile]
    assert basis["record_sha256"] == expected["basis"]
    assert native["request_sha256"] == expected["native_target"]
    assert rebinding["request_sha256"] == expected["rebinding_target"]
    assert presented["request_sha256"] == expected["presented_target"]
    assert session["record_sha256"] == expected["session"]


def test_new_profile_changes_public_binding_and_cannot_reuse_old_capture(tmp_path):
    old = prepared()[-1]
    b, p, plan, basis, ev, cr, draft = prepared(
        basis_changes={"schema_presentation_profile": S.CITATION_DOMAINS_PROFILE}
    )
    assert draft["new_public_sha256"] != old["new_public_sha256"]
    assert draft["new_public"]["question"] == old["new_public"]["question"]
    assert draft["new_public"]["policy_text"] == old["new_public"]["policy_text"]
    assert draft["new_public"]["scenario"] != old["new_public"]["scenario"]

    root = tmp_path / "new-profile"
    manifest = V2.start_session(root, b, p, plan["specification"], basis["specification"])
    assert manifest["schema_presentation_profile"] == S.CITATION_DOMAINS_PROFILE
    for name, value in [("evidence.json", ev), ("context.json", cr), ("draft.json", draft)]:
        V1._write(root / name, value)

    old_request = V2.evaluate_continuation(old, {})["next_request"]
    old_capture = V2.capture_response(
        "target",
        old_request,
        raw(envelope("target", old_request)),
        capture_id="legacy-target",
        captured_at=AT,
    )
    new_request = V2.session_outcome(root)["next_request"]
    assert old_request["request_sha256"] != new_request["request_sha256"]
    with pytest.raises(ValueError):
        V2.evaluate_continuation(draft, {"target": old_capture})
