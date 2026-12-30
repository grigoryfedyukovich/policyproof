import pytest

from bench.policy_disagreement import r89_frame_review as frames

SOURCE = "Catalog members may read unrestricted documents."
CAPTURE_ID = "a" * 32


def test_frame_packet_is_bound_and_has_only_source_inputs():
    left, right = (frames.packet(SOURCE, slot, CAPTURE_ID) for slot in frames.REVIEWERS)
    assert left["source"] == right["source"] == SOURCE
    assert left["reviewer"] != right["reviewer"]
    assert left["capture_id"] == CAPTURE_ID
    assert not {"packet_sha256", "author", "formula", "references"} & left.keys()
    assert left["response_schema"] == frames.REPLY.json_schema()
    with pytest.raises(ValueError, match="invalid frame review binding"):
        frames.packet(SOURCE, "foreign-slot", CAPTURE_ID)


def test_registration_checks_original_prompt_bytes(tmp_path):
    capture = tmp_path / "capture"
    frames.prepare(capture, SOURCE)
    record = frames.registered(capture)
    assert record["settings"] == frames.RUNNER.SETTINGS
    prompt = capture / frames.REVIEWERS[0] / "prompt.txt"
    prompt.write_bytes(prompt.read_bytes() + b"altered")
    with pytest.raises(ValueError, match="frame packet or prompt changed"):
        frames.registered(capture)
