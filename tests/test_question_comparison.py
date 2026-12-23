"""Offline tests for the frozen cohort, reader boundary and reply inventory."""

import pytest

from bench.fresh_grounded_campaign import _canonical, _read, _sha
from bench.question_comparison import (
    SCHEMA,
    SELECTION,
    SOLVER_BUDGET,
    SOURCE_REPLY,
    freeze_source_replies,
    source_packet,
    verify_source_packets,
)
from bench.question_comparison_custodian import _archived_votes, select_positions

PIN = "a" * 64


def test_selects_in_hash_order_at_the_best_available_tier():
    votes = {
        ("e", "astra"): "yes",
        ("e", "sol"): "yes",
        ("f", "astra"): "yes",
        ("c1", "astra"): "yes",
        ("c1", "sol"): "yes",
        ("c2", "astra"): "yes",
        ("c2", "sol"): "yes",
        ("c3", "luna"): "yes",
        ("c4", "astra"): "no",
    }
    wrong = {("e", "astra"), ("e", "sol"), ("f", "astra")}
    primary, matches = select_positions(votes, wrong)
    authors = (("e", "astra"), ("e", "sol"))

    def keyed(position):
        case, author = position
        return _sha(f"policyproof-question-v1|{case}|{author}".encode())

    first = min(authors, key=keyed)
    assert primary == [first, ("f", "astra")]
    assert matches[first] == [
        (control, "author_and_polarity")
        for control in sorted([("c1", first[1]), ("c2", first[1])], key=keyed)
    ]
    assert matches["f", "astra"] == [(("c3", "luna"), "polarity"), (("c4", "astra"), "author")]
    assert select_positions(dict(reversed(list(votes.items()))), wrong) == (primary, matches)
    with pytest.raises(ValueError, match="disjoint"):
        select_positions({key: vote for key, vote in votes.items() if key[0] != "c4"}, wrong)


def test_missing_archived_formula_reply_is_rejected(tmp_path):
    public_cases = {f"dev-{number}": {} for number in range(106)}
    manifest = {
        "schema": "question-comparison-m0-inputs-v1",
        "public_cases": public_cases,
        "proofs": {
            "dev-1": {"astra": {"slot": "archive/slot", "vote": "yes", "response_sha256": PIN}}
        },
    }
    scores = {"schema": "question-comparison-m0-custodian-score-v1", "input_manifest_sha256": PIN}
    with pytest.raises(ValueError, match="Missing regular file: response.json"):
        _archived_votes(tmp_path, manifest, scores, PIN)


def _store(path, value):
    data = _canonical(value)
    path.write_bytes(data)
    return _sha(data)


@pytest.fixture
def review(tmp_path):
    root = tmp_path / "review"
    (root / "source").mkdir(parents=True)
    manifest = {
        "schema": SCHEMA,
        "run_id": "synthetic",
        "base_source_commit": "a" * 40,
        "environment": {"python": "3.13", "z3-solver": "4.16.0.0"},
        "input_manifest_sha256": PIN,
        "driver_sha256": {"question_comparison.py": PIN, "question_comparison_custodian.py": PIN},
        "selection_algorithm": SELECTION,
        "solver_budget": SOLVER_BUDGET,
        "source_packets": {},
    }
    for index in range(15):
        case_id = f"c-{index:024x}"
        packet = source_packet(
            {
                "id": case_id,
                "question": f"Is step {index} permitted?",
                "scenario": "The claimant is a member.",
                "policy_text": "Members can apply.",
            }
        )
        manifest["source_packets"][case_id] = _store(root / "source" / f"{case_id}.json", packet)
    return root, manifest, _store(root / "manifest.json", manifest)


@pytest.mark.parametrize("mutation", ["unsealed", "evaluator_field", "duplicate_question"])
def test_rejects_mutated_source_packets(review, mutation):
    root, manifest, digest = review
    first, second = list(manifest["source_packets"])[:2]
    path = root / "source" / f"{first}.json"
    packet = _read(path)
    if mutation == "evaluator_field":
        packet["benchmark_label"] = "yes"
    else:
        packet["question"] = _read(root / "source" / f"{second}.json")["question"]
    actual = _store(path, packet)
    if mutation != "unsealed":
        manifest["source_packets"][first] = actual
        digest = _store(root / "manifest.json", manifest)
    with pytest.raises(ValueError):
        verify_source_packets(root, digest)


def test_complete_replies_freeze_and_missing_malformed_or_mismatched_replies_fail(review, tmp_path):
    root, manifest, digest = review
    replies = tmp_path / "replies"
    replies.mkdir()
    for index, (case_id, packet_sha) in enumerate(manifest["source_packets"].items()):
        payload = (
            {"status": "unavailable", "reason": "Insufficient evidence."}
            if index == 0
            else {"status": "recorded", "reading": "YES would affirm permission."}
        )
        path = replies / f"{case_id}.json"
        reply = {"schema": SOURCE_REPLY, "case_id": case_id, "packet_sha256": packet_sha, **payload}
        _store(path, reply)
    receipt = tmp_path / "source-freeze.json"
    original = path.read_bytes()
    path.unlink()
    with pytest.raises(ValueError, match="Incomplete"):
        freeze_source_replies(root, digest, replies, receipt)
    path.write_bytes(b'{"schema":')
    with pytest.raises(ValueError):
        freeze_source_replies(root, digest, replies, receipt)
    _store(path, {**reply, "packet_sha256": PIN})
    with pytest.raises(ValueError, match="mismatched"):
        freeze_source_replies(root, digest, replies, receipt)
    assert not receipt.exists()
    path.write_bytes(original)
    result = freeze_source_replies(root, digest, replies, receipt)
    assert result == _read(receipt)
    assert receipt.stat().st_mode & 0o777 == 0o400
    assert len(result["replies"]) == 15
    assert {item["status"] for item in result["replies"].values()} == {"unavailable", "recorded"}
    assert freeze_source_replies(root, digest, replies, receipt) == result
    _store(path, {**reply, "reading": "Changed after the freeze."})
    with pytest.raises(ValueError, match="Immutable artifact changed"):
        freeze_source_replies(root, digest, replies, receipt)
