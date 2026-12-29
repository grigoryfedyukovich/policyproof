from bench.policy_disagreement.r85_replay import route


def test_direct_fallback_preserves_a_formal_open_and_a_shared_nonanswer():
    assert route("open", "yes", True) == {"verdict": "open", "provenance": "formal"}
    assert route("unanswered", "no", True) == {"verdict": "no", "provenance": "direct"}
    assert route("unanswered", "no", False)["verdict"] == "unanswered"
    assert route("unanswered", "unanswered", True)["provenance"] == "unanswered"
