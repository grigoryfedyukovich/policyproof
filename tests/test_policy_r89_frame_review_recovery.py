from bench.policy_disagreement import r89_frame_review_recovery as recovery


def test_malformed_frame_is_an_invalid_terminal_reply():
    outcome, frame = recovery.decode(b'{"status":"reviewed", "frame": {"grants": [}}')
    assert outcome["status"] == "invalid"
    assert outcome["recovery"] is None
    assert frame is None


def test_bounded_syntax_recovery_retains_valid_abstention():
    for suffix, expected in (
        (b"}", "single_extra_object_close"),
        (b"}}", "surplus_closing_delimiters"),
    ):
        outcome, frame = recovery.decode(b'{"status":"abstain", "note":"scope unclear"}' + suffix)
        assert outcome == {"status": "abstain", "recovery": expected}
        assert frame is None
