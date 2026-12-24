"""Exercise the A3 protocol with a synthetic cohort and frozen offline responses."""

import base64
import copy
import json

import pytest

from bench.academic_requirements import blind_transfer as transfer


def cohort():
    spec = {
        "public": {
            "settings": {
                "model": "fixture",
                "reasoning": "fixed",
                "output_budget": 512,
                "request_timeout_seconds": 30,
            },
            "pairs": [],
        },
        "programs": {},
        "sources": {},
        "reviews": [
            {"reviewer": "review-a", "documents": {}},
            {"reviewer": "review-b", "documents": {}},
        ],
    }
    for index in range(6):
        pair = {
            "pair_id": f"pair-{index}",
            "courses": [
                {"course_id": f"c{index}", "facts": "Synthetic three-credit course", "credits": 3}
                for index in range(3)
            ],
        }
        spec["programs"][pair["pair_id"]] = f"program-{index % 3}"
        for side in transfer.SIDES:
            doc = f"doc-{index}-{side}"
            ids = ["c0"] if side == "right" and index < 3 else ["c0", "c1"]
            pair[side] = {
                "document_id": doc,
                "scope": "Synthetic fixture",
                "clauses": {"coverage": f"Require a course from {ids}."},
            }
            spec["sources"][doc] = {"url": "https://example.com/catalog", "edition": "fixture"}
            for review in spec["reviews"]:
                review["documents"][doc] = {
                    "coverage": [
                        [{"ids": ids, "metric": "courses", "relation": "at_least", "limit": 1}]
                    ]
                }
        secondary = spec["reviews"][1]["documents"]
        secondary[doc]["coverage"][0][0]["metric"] = "credits"
        secondary[doc]["coverage"][0][0]["limit"] = 3
        spec["public"]["pairs"].append(pair)
    return spec


def freeze_fixture(tmp_path, spec=None):
    spec_path = tmp_path / "spec.json"
    transfer.write(spec_path, cohort() if spec is None else spec)
    root = tmp_path / "frozen"
    frozen = transfer.freeze(spec_path, root)
    return root, frozen


def response_files(tmp_path, frozen, *, formal_misses=False):
    direct, formal = tmp_path / "direct-inbox", tmp_path / "formal-inbox"
    direct.mkdir()
    formal.mkdir()
    for index in range(6):
        left = {"status": "empty"}
        if index == 1:
            left = {
                "status": "witness",
                "witness": {
                    "courses": ["c1", "c2"],
                    "satisfied": ["coverage"],
                    "failed": "coverage",
                },
            }
        transfer.write(
            direct / f"pair-{index}.json",
            {
                "packet_sha256": transfer.digest(
                    (frozen / "direct" / f"pair-{index}.json").read_bytes()
                ),
                "author": "direct-session",
                "left": left,
                "right": {"status": "empty"},
            },
        )
        for side in transfer.SIDES:
            doc = f"doc-{index}-{side}"
            refs = [{"op": "ref", "symbol_id": f"chosen_{i}"} for i in range(2)]
            formula = (
                refs[0]
                if index < 3 and side == "right" and not formal_misses
                else {"op": "or", "args": refs}
            )
            transfer.write(
                formal / f"{doc}.json",
                {
                    "packet_sha256": transfer.digest(
                        (frozen / "formal" / f"{doc}.json").read_bytes()
                    ),
                    "author": "formal-session",
                    "clauses": {"coverage": formula},
                },
            )
    return direct, formal


def run_score(tmp_path, frozen, hashes, direct, formal):
    packet = frozen / "packet.json"
    direct_receipt, formal_receipt = tmp_path / "direct.json", tmp_path / "formal.json"
    direct_sha = transfer.seal(packet, "direct", direct, direct_receipt)
    formal_sha = transfer.seal(packet, "formal", formal, formal_receipt)
    return transfer.score(
        packet,
        frozen / "custody.json",
        hashes["custody_sha256"],
        direct_receipt,
        direct_sha,
        formal_receipt,
        formal_sha,
        tmp_path / "score.json",
    )


def test_frozen_packets_and_end_to_end_positive_decision(tmp_path):
    frozen, hashes = freeze_fixture(tmp_path)
    assert len(list((frozen / "formal").glob("*.json"))) == 12
    assert len(list((frozen / "direct").glob("*.json"))) == 6
    body = (frozen / "formal" / "doc-0-left.json").read_text()
    assert "doc-0-right" not in body and "directional_minima" not in body
    assert "review-a" not in body and "catalog" not in body
    direct, formal = response_files(tmp_path, frozen)
    outcome = run_score(tmp_path, frozen, hashes, direct, formal)
    assert outcome["decision"] == "expand"
    assert outcome["formal_verified_differences"] == 3
    assert outcome["formal_false_alarms"] == 0
    assert outcome["pairs"][0]["additional_verified_difference"]
    assert outcome["pairs"][1]["smaller_shared_witness"]
    assert outcome["pairs"][1]["arms"]["formal"]["directions"]["left"]["size"] == 1
    formal_result = json.loads((tmp_path / "formal.json").read_text())
    assert formal_result["decisions"]["pair-0"]["directions"]["left"]["bound_checks"] == [
        {"bound": 0, "solver_status": "unsat"},
        {"bound": 1, "solver_status": "sat"},
    ]


def test_incomplete_and_malformed_slots_stay_in_denominator_and_negative_stops(tmp_path):
    frozen, hashes = freeze_fixture(tmp_path)
    direct, formal = response_files(tmp_path, frozen, formal_misses=True)
    raw = b'{"author":"one","author":"duplicate"}'
    (direct / "pair-0.json").write_bytes(raw)
    (formal / "doc-0-right.json").unlink()
    score = run_score(tmp_path, frozen, hashes, direct, formal)
    assert len(score["pairs"]) == 6 and score["decision"] == "stop"
    assert [row["arms"]["formal"]["status"] for row in score["pairs"]].count("incomplete") == 1
    receipt = json.loads((tmp_path / "direct.json").read_text())
    invalid = receipt["slots"]["pair-0"]
    assert invalid["status"] == "invalid"
    assert base64.b64decode(invalid["response_b64"]) == raw
    with pytest.raises(FileExistsError):
        transfer.seal(frozen / "packet.json", "direct", direct, tmp_path / "direct.json")


def test_adjudication_disagreement_and_changed_seal_are_rejected(tmp_path):
    spec = cohort()
    broken = copy.deepcopy(spec)
    broken["reviews"][1]["documents"]["doc-0-left"]["coverage"][0][0]["limit"] = 2
    with pytest.raises(ValueError, match="Independent clause assessments disagree"):
        transfer.independently_adjudicate(transfer.Cohort.model_validate(broken))
    frozen, hashes = freeze_fixture(tmp_path, spec)
    direct, formal = response_files(tmp_path, frozen)
    run_score(tmp_path, frozen, hashes, direct, formal)
    receipt = tmp_path / "direct.json"
    expected = transfer.digest(receipt.read_bytes())
    receipt.write_bytes(receipt.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Frozen digest differs"):
        transfer.score(
            frozen / "packet.json",
            frozen / "custody.json",
            hashes["custody_sha256"],
            receipt,
            expected,
            tmp_path / "formal.json",
            transfer.digest((tmp_path / "formal.json").read_bytes()),
            tmp_path / "new-score.json",
        )


def test_zero_course_witness_is_valid_when_translation_forces_difference():
    pair = transfer.Packet.model_validate(cohort()["public"]).pairs[0]
    left = transfer.Translation(
        author="l",
        packet_sha256="0" * 64,
        clauses={
            "coverage": transfer.Expr.boolean(True),
        },
    )
    right = transfer.Translation(
        author="r",
        packet_sha256="0" * 64,
        clauses={
            "coverage": transfer.Expr.boolean(False),
        },
    )
    result = transfer.formal_decision(pair, left, right)
    assert result["left"]["witness"]["courses"] == []
    assert result["left"]["bound_checks"] == [{"bound": 0, "solver_status": "sat"}]
    assert result["right"]["status"] == "empty"


def test_wrong_translation_flags_equivalent_pair_and_blocks_expansion(tmp_path):
    frozen, hashes = freeze_fixture(tmp_path)
    direct, formal = response_files(tmp_path, frozen)
    (direct / "pair-0.json").unlink()
    drifted = formal / "doc-3-right.json"
    response = json.loads(drifted.read_text())
    response["clauses"]["coverage"] = {"op": "ref", "symbol_id": "chosen_0"}
    drifted.write_bytes(transfer.json_bytes(response))
    result = run_score(tmp_path, frozen, hashes, direct, formal)
    assert result["formal_verified_differences"] == 3
    assert result["formal_false_alarms"] == 1
    assert result["decision"] == "stop"
    assert not result["pairs"][0]["additional_verified_difference"]
    false_alarm = result["pairs"][3]["arms"]["formal"]
    assert false_alarm["false_alarm"] and not false_alarm["verified"]
    assert not false_alarm["directions"]["left"]["direction_valid"]
