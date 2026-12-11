import pytest

from bench.portfolio_supervision_comparison import (
    MODEL,
    _decode,
    _pack_group,
    _paired_groups,
    capture_first_replies,
)
from bench.roadmap_full_inputs import canonical, digest


def test_conditions_resolve_to_original_source_units():
    source = {"u001": "<p>A permit is required.</p>", "u002": "<li>Payment is due.</li>"}
    raw = {"branches": [{"answer": "yes", "condition_ids": ["u001"]}]}
    assert _decode(raw, source) == [["yes", ["<p>A permit is required.</p>"]]]
    for invalid in (["u000"], ["u001", "u001"], [{"quote": source["u001"]}]):
        assert _decode({"branches": [{"answer": "yes", "condition_ids": invalid}]}, source) is None
    assert _decode({"branches": []}, source) == []


def test_paired_grouping_includes_every_case_once_under_byte_limit():
    payloads = {str(i): {"instruction": "Fix", "schema": {}, "inputs": {"text": "x" * size}}
                for i, size in enumerate([13_500] * 4 + [5_500] * 4 + [3_500] * 4)}
    groups = _paired_groups(payloads)
    assert sorted(cid for group in groups for cid in group) == sorted(payloads)
    assert all(len(group) <= 5 and len(_pack_group(payloads, group)) <= 46_000 for group in groups)


@pytest.mark.parametrize("role", ["assessment", "direct"])
def test_captured_footer_recovery_is_opt_in_and_assessment_only(tmp_path, role):
    stage = tmp_path / "attempts" / "packet"
    stage.mkdir(parents=True)
    reply = rb'CASE a {"stage_dependency":"unsupported"}\n\nNext step test'
    wire = b"sealed request"
    manifest_pin = digest(b"delivery manifest")
    usage = canonical({"session_id": "luna-reader", "model": MODEL, "delivery_manifest_sha256": manifest_pin, "role": role})
    (stage / "terminal.json").write_bytes(canonical({"session_id": "luna-reader", "status": "verified_reply"}))
    (stage / "seal.json").write_bytes(canonical({"reply_sha256": digest(reply), "request_sha256": digest(wire),
                                                "usage_sha256": digest(usage)}))
    for name, payload in (("reply.bin", reply), ("request.bin", wire), ("usage.bin", usage)):
        (stage / name).write_bytes(payload)
    registered = {"arms": ["review"], "jobs": [{"arm": "review", "key": "packet", "ids": ["a"],
                                                 "wire_sha256": digest(wire), "delivery_sha256": manifest_pin}]}
    assert capture_first_replies(tmp_path, registered)["review"]["a"] == ("invalid", None)
    parsed = capture_first_replies(tmp_path, registered, allow_escaped_review_footer=True)["review"]["a"]
    assert parsed == (("present", {"stage_dependency": "unsupported"}) if role == "assessment" else ("invalid", None))
    assert (stage / "reply.bin").read_bytes() == reply
    (stage / "reply.bin").write_bytes(reply.replace(b"unsupported", b"supported"))
    with pytest.raises(ValueError, match="recorded first reply differs"):
        capture_first_replies(tmp_path, registered, allow_escaped_review_footer=True)
