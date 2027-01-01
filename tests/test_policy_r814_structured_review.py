import json
import shutil
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as legacy
from bench.policy_disagreement import r812_frame_inline as inline_prior
from bench.policy_disagreement import r812_frame_inline_targets as inline
from bench.policy_disagreement import r814_structured_capture as capture
from bench.policy_disagreement import r814_structured_review as structured
from bench.policy_disagreement.study import stable

SOURCE = (
    "Members may edit any document. Owners may edit any document. "
    "The restriction on restricted edits attaches to the stated permissions. "
    "Temporary approval clears the restriction."
)
AMBIGUOUS_WAIVER_SOURCE = (
    "Members may read any document. Owners may edit any document. "
    "A restriction forbids edits to restricted documents. "
    "A restriction forbids reading while suspended. "
    "Exactly one of those restrictions is cleared by temporary approval."
)
ATTRIBUTES = ("approved", "member", "owner", "restricted", "suspended")


def inline_frame(grant_target, waiver_target, *, qualified=False):
    left, right, restriction, waiver = reader.sentence_inventory(SOURCE)
    source_reason = legacy.SourceReason(
        sentence_ids=(restriction,), reason="The source identifies the restricted grants."
    )
    return inline.InlineFrame(
        grants=(
            inline.InlineGrant(
                when=reader.Condition(action="edit", terms={"member": True}, sentence_ids=(left,))
            ),
            inline.InlineGrant(
                when=reader.Condition(
                    action="edit",
                    terms={"owner": True, **({"suspended": False} if qualified else {})},
                    sentence_ids=(right,),
                )
            ),
        ),
        barriers=(
            inline.InlineBarrier(
                when=reader.Condition(
                    action="edit", terms={"restricted": True}, sentence_ids=(restriction,)
                ),
                scope=inline.LocalScope(target=grant_target(source_reason)),
            ),
        ),
        waivers=(
            inline.InlineWaiver(
                when=reader.Condition(
                    action="edit", terms={"approved": True}, sentence_ids=(waiver,)
                ),
                target=waiver_target(waiver, restriction),
            ),
        ),
        unresolved=(),
    )


def targets(kind):
    left, right, _, _ = reader.sentence_inventory(SOURCE)

    def make(reason):
        return kind(
            rules=(
                inline_prior.RuleLocator(sentence_id=left),
                inline_prior.RuleLocator(sentence_id=right),
            ),
            evidence=reason,
        )

    return make


def direct_target(reason):
    left, right, _, _ = reader.sentence_inventory(SOURCE)
    return inline.RuleTarget(
        rules=(
            inline_prior.RuleLocator(sentence_id=left),
            inline_prior.RuleLocator(sentence_id=right),
        ),
        evidence=reason,
    )


def waiver_direct(sentence, restriction):
    return inline.RuleTarget(
        rules=(inline_prior.RuleLocator(sentence_id=restriction),),
        evidence=legacy.SourceReason(
            sentence_ids=(sentence,), reason="The source clears the stated restriction."
        ),
    )


def waiver_one_of():
    _, _, first, second, waiver = reader.sentence_inventory(AMBIGUOUS_WAIVER_SOURCE)
    return inline.OneOfTargets(
        rules=(
            inline_prior.RuleLocator(sentence_id=first),
            inline_prior.RuleLocator(sentence_id=second),
        ),
        evidence=legacy.SourceReason(
            sentence_ids=(waiver,), reason="Exactly one of the two restrictions is cleared."
        ),
    )


def frame_with_ambiguous_waiver():
    member, owner, first, second, waiver = reader.sentence_inventory(AMBIGUOUS_WAIVER_SOURCE)
    first_target = inline.RuleTarget(
        rules=(inline_prior.RuleLocator(sentence_id=owner),),
        evidence=legacy.SourceReason(
            sentence_ids=(first,), reason="This restriction applies to edits."
        ),
    )
    return inline.InlineFrame(
        grants=(
            inline.InlineGrant(
                when=reader.Condition(action="read", terms={"member": True}, sentence_ids=(member,))
            ),
            inline.InlineGrant(
                when=reader.Condition(action="edit", terms={"owner": True}, sentence_ids=(owner,))
            ),
        ),
        barriers=(
            inline.InlineBarrier(
                when=reader.Condition(
                    action="edit", terms={"restricted": True}, sentence_ids=(first,)
                ),
                scope=inline.LocalScope(target=first_target),
            ),
            inline.InlineBarrier(
                when=reader.Condition(
                    action="read", terms={"suspended": True}, sentence_ids=(second,)
                ),
                scope=inline.LocalScope(
                    target=inline.RuleTarget(
                        rules=(inline_prior.RuleLocator(sentence_id=member),),
                        evidence=legacy.SourceReason(
                            sentence_ids=(second,), reason="This restriction applies to reading."
                        ),
                    )
                ),
            ),
        ),
        waivers=(
            inline.InlineWaiver(
                when=reader.Condition(
                    action="any", terms={"approved": True}, sentence_ids=(waiver,)
                ),
                target=waiver_one_of(),
            ),
        ),
        unresolved=(),
    )


def with_nullable_terms(payload):
    result = json.loads(json.dumps(payload))
    for rule in (
        *result["response"]["frame"]["grants"],
        *result["response"]["frame"]["barriers"],
        *result["response"]["frame"]["waivers"],
    ):
        terms = rule["when"]["terms"]
        rule["when"]["terms"] = {attribute: terms.get(attribute) for attribute in ATTRIBUTES}
    return result


def wire_payload(frame):
    return with_nullable_terms(
        {"response": {"status": "reviewed", "frame": frame.model_dump(mode="json")}}
    )


def slot_packet(source=SOURCE):
    return structured.packet(source, "reviewer-1", "0" * 32)


def native_enumeration(source, frame):
    packet = inline.packet(source, "reviewer-1", "0" * 32)
    response = {"status": "reviewed", "frame": frame.model_dump(mode="json")}
    result, _ = inline.admit(stable(response), packet)
    return result["enumeration"]


def test_schema_is_closed_required_and_has_only_supported_constructs():
    schema = structured.response_schema()
    Draft202012Validator.check_schema(schema)
    assert schema["type"] == "object"
    assert schema["required"] == ["response"]
    assert schema["additionalProperties"] is False
    assert "oneOf" not in json.dumps(schema)
    assert '"discriminator"' not in json.dumps(schema)

    def visit(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(schema)


@pytest.mark.parametrize("grant_kind", [inline.RuleTarget, inline.OneOfTargets])
def test_structured_review_preserves_grant_and_waiver_enumeration(grant_kind):
    grant_target = targets(grant_kind)
    frame = inline_frame(
        grant_target, lambda sentence, restriction: waiver_direct(sentence, restriction)
    )
    issued = slot_packet()
    wire = stable(wire_payload(frame))
    assert Draft202012Validator(issued["response_schema"]).is_valid(json.loads(wire))

    actual, compiled = structured.admit(wire, issued)
    expected = native_enumeration(SOURCE, frame)
    assert actual["status"] == expected["status"] == "complete"
    assert actual["enumeration"] == expected
    assert actual["enumeration"]["alternatives"]
    assert compiled is not None
    assert actual["response_sha256"] != actual["semantic_reply_sha256"]


def test_structured_one_of_waiver_preserves_both_ambiguous_clearance_options():
    frame = frame_with_ambiguous_waiver()
    wire = stable(wire_payload(frame))
    result, _ = structured.admit(wire, slot_packet(AMBIGUOUS_WAIVER_SOURCE))
    expected = native_enumeration(AMBIGUOUS_WAIVER_SOURCE, frame)
    assert result["status"] == "complete"
    assert result["enumeration"] == expected
    assert len(expected["alternatives"]) == 2


def test_structured_terms_preserve_false_and_remove_only_null():
    frame = inline_frame(targets(inline.RuleTarget), waiver_direct, qualified=True)
    wire = wire_payload(frame)
    terms = wire["response"]["frame"]["grants"][1]["when"]["terms"]
    assert terms["suspended"] is False
    assert terms["member"] is None
    result, _ = structured.admit(stable(wire), slot_packet())
    assert result["status"] == "complete"
    assert result["enumeration"] == native_enumeration(SOURCE, frame)


@pytest.mark.parametrize(
    ("raw", "status"),
    [
        (b'{"response":', "invalid_json"),
        (b'{"response": {}, "response": {}}', "invalid_json"),
        (b'{"response": {"status": "abstain"}}', "invalid_schema"),
    ],
)
def test_malformed_duplicate_and_incomplete_wire_replies_remain_unavailable(raw, status):
    result, compiled = structured.admit(raw, slot_packet())
    assert result["status"] == status
    assert compiled is None


def test_abstention_and_unissued_wire_properties_are_preserved_as_failures():
    abstain = stable(
        {"response": {"status": "abstain", "note": "The target is unclear."}}
        | {"extra": "not permitted"}
    )
    result, compiled = structured.admit(abstain, slot_packet())
    assert result["status"] == "invalid_schema"
    assert compiled is None

    accepted = structured.response_schema()
    response = {"status": "abstain", "note": "The target is unclear."}
    valid = stable({"response": response})
    assert Draft202012Validator(accepted).is_valid(json.loads(valid))
    result, compiled = structured.admit(valid, slot_packet())
    assert result["status"] == "abstain"
    assert result["note"] == response["note"]
    assert compiled is None


def test_capture_pins_cli_schema_and_registered_capture_replays_after_relocation(tmp_path):
    original = tmp_path / "original"
    capture.prepare(original, SOURCE)
    capture_module, registration = capture.registered(original)
    assert "--output-schema" in registration["options"]
    assert registration["options"][-1] == str(original / capture.SCHEMA_FILE)
    assert registration["code"]["structured_capture"]
    assert registration["code"]["structured_review"]
    assert len(registration["slots"]) == 2
    assert (original / capture.SCHEMA_FILE).read_bytes() == stable(structured.response_schema())

    moved = tmp_path / "moved"
    shutil.move(original, moved)
    _, moved_registration = capture.registered(moved)
    assert moved_registration == registration
    with pytest.raises(ValueError, match="dispatch requires"):
        capture.registered(moved, dispatch=True)

    sidecar = moved / capture.SCHEMA_FILE
    sidecar.write_bytes(sidecar.read_bytes() + b" ")
    with pytest.raises(ValueError, match="schema changed"):
        capture.registered(moved)


def test_capture_seals_one_attestation_failure_and_retains_healthy_sibling(tmp_path):
    attempts = {
        "reviewer-1": {"selected_attempt": "attempt-01", "attempts": {"attempt-01": {}}},
        "reviewer-2": {"selected_attempt": "attempt-01", "attempts": {"attempt-01": {}}},
    }

    def selected_binding(root, registration, slot, name, attempt, *, attest_native):
        if slot == "reviewer-1":
            raise ValueError("native journal mismatch")
        return b'{"ok":true}', {"slot": slot}

    fake_capture = SimpleNamespace(
        runner=SimpleNamespace(receipt=lambda root, registration: {"slots": attempts}),
        selected_binding=selected_binding,
    )
    seal, responses = capture.attested_capture(fake_capture, tmp_path, {}, attest_native=True)
    assert responses == {"reviewer-2": b'{"ok":true}'}
    assert seal["integrity_errors"] == {
        "reviewer-1": {"type": "ValueError", "message": "native journal mismatch"}
    }
    assert seal["bindings"] == {"reviewer-2": {"slot": "reviewer-2"}}

    from bench.policy_disagreement.r88c_run import keep

    keep(tmp_path / "sealed.json", seal, save=True)
    replay, responses = capture.attested_capture(fake_capture, tmp_path, {}, attest_native=False)
    assert responses == {"reviewer-2": b'{"ok":true}'}
    assert replay["integrity_errors"] == seal["integrity_errors"]


def test_escaped_lone_surrogate_is_rejected_as_invalid_json():
    raw = b'{"response":{"status":"abstain","note":"\\ud800"}}'
    result, compiled = structured.admit(raw, slot_packet())
    assert result["status"] == "invalid_json"
    assert compiled is None
