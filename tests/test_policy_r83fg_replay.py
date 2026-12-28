from bench.policy_disagreement.r83fg_replay import direct_fallback


def test_offline_fallback_requires_a_failed_mapping_and_preserves_open():
    assert direct_fallback("accepted", "open", "yes") == ("open", "formal")
    assert direct_fallback("timeout", "unanswered", "open") == ("open", "direct")
    assert direct_fallback("abstain", "unanswered", "unanswered") == ("unanswered", "unanswered")
    assert direct_fallback("invalid", "unanswered", "yes") == ("unanswered", "unanswered")
