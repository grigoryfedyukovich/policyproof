import json

import pytest

from bench.portfolio_corpus_planning import forecast, pack
from bench.roadmap_full_inputs import canonical, digest


def _request(policy="same policy", document="doc"):
    return {"instruction": "check", "schema": {"type": "object"},
            "inputs": {"policy": policy, "document": document}}


def test_pack_deduplicates_and_builds_deterministic_reference_wire():
    cases = [{"role": "reviewer", "case_id": case, "request": _request()} for case in ("b", "a", "a")]
    result = pack(cases, 5, 10000)
    assert result == pack(list(reversed(cases)), 5, 10000)
    batch = result["batches"][0]
    assert batch["case_ids"] == ["a", "b"]
    assert list(batch["members"].values()) == [["a", "b"]]
    wire = json.loads(batch["wire"])
    assert len(wire["rows"]) == 1 and len(wire["policies"]) == 1
    row = wire["rows"][0]
    req = row["request"]
    rebuilt = {"instruction": wire["instructions"][req["instruction"]["$ref"]],
               "schema": wire["schemas"][req["schema"]["$ref"]],
               "inputs": {"policy": wire["policies"][req["inputs"]["policy"]["$ref"]],
                          "document": req["inputs"]["document"]}}
    assert canonical(rebuilt) == canonical(_request())
    assert batch["request_sha256"][row["id"]] == digest(canonical(_request()))


def test_pack_obeys_batch_and_utf8_wire_limits_and_reports_oversized():
    cases = [{"role": "r", "case_id": str(i), "request": _request(str(i), "é" * 80)} for i in range(3)]
    packed = pack(cases, 1, 10000)
    assert len(packed["batches"]) == 3
    assert all(len(b["members"]) <= 1 and len(b["wire"].encode("utf-8")) <= 10000 for b in packed["batches"])
    tiny = pack(cases, 2, 8)
    assert tiny["batches"] == []
    assert sum(len(row["case_ids"]) for row in tiny["oversized"]) == 3
    with pytest.raises(ValueError):
        pack(cases, 0, 8)


def test_policy_sharing_avoids_repeating_large_policy_bodies_across_packs():
    cases = [{"role": "reviewer", "case_id": str(index),
              "request": _request("xy"[index % 2] * 4096, str(index))}
             for index in range(16)]
    packed = pack(cases, 20, 9000)
    assert packed == pack(list(reversed(cases)), 20, 9000)
    assert len(packed["batches"]) == 2
    assert all(len(json.loads(batch["wire"])["policies"]) == 1 for batch in packed["batches"])
    assert sorted(case for batch in packed["batches"] for case in batch["case_ids"]) == sorted(
        row["case_id"] for row in cases
    )


def _forecast_input():
    return {"schema_version": 1,
            "samples": [{"sessions": 2, "delivered_bytes": 200, "observed_tokens": 1000,
                         "max_session_tokens": 500, "proposals": 3, "cases": 10, "independent_readers": 2},
                        {"sessions": 2, "delivered_bytes": 240, "observed_tokens": 1200,
                         "max_session_tokens": 600, "proposals": 2, "cases": 10, "independent_readers": 2}],
            "outstanding": {"sessions": 2, "bytes": 100},
            "role_outstanding": {"role-a": {"sessions": 2, "bytes": 100}},
            "admission_reserve": {"sessions": 1, "bytes": 50},
            "independent_eval_reserve": {"sessions": 1, "bytes": 60},
            "caps": {"total_sessions": 8, "total_bytes": 1000, "total_tokens": 5000},
            "role_caps": {"role-a": {"sessions": 4, "bytes": 210}}}


def test_forecast_projects_conservatively_and_fails_closed_on_invalid_or_excess_cost():
    result = forecast(_forecast_input())
    assert result["permit"] is True and result["status"] == "within_caps"
    assert result["projected_completion"] == {"sessions": 8, "bytes": 650, "tokens": 4600}
    assert result["proposal_rate_per_case"] == "5/20"
    bad = _forecast_input()
    bad["samples"].pop()
    with pytest.raises(ValueError, match="exactly two"):
        forecast(bad)
    bad = _forecast_input()
    bad["caps"]["total_tokens"] = 4599
    with pytest.raises(ValueError, match="exceed total cap"):
        forecast(bad)
