"""Verify the HTTP boundary and budget stops without using a live model."""

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from bench.portfolio_conditional_run import (
    COMPACT_ROUTE_PAIR,
    COMPACT_SLOTS,
    ENDPOINT,
    GENERATE,
    LIMITS,
    MODEL,
    OUTPUT_PER_RESPONSE,
    RUN_NAME,
    SLOTS,
    prepare,
    run,
)
from bench.roadmap_full_inputs import digest, read, seal


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    jobs = []
    for slot in SLOTS:
        path = tmp_path / f"{slot}.stdin.txt"
        wire = f"Frozen request for {slot}\n".encode()
        path.write_bytes(wire)
        jobs.append(
            {"slot": slot, "request": path.name, "bytes": len(wire), "sha256": digest(wire)}
        )
    seal(tmp_path / "manifest.json", {"jobs": jobs, "model": MODEL, "limits": LIMITS})
    seal(tmp_path / "responses-pair-v1-plan.json", prepare(tmp_path))
    return tmp_path


def mock_api(
    reply: Callable[[httpx.Request], httpx.Response],
) -> tuple[httpx.Client, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return reply(request)

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def count_response(count: int = 1_100) -> httpx.Response:
    return httpx.Response(200, json={"object": "response.input_tokens", "input_tokens": count})


def generation_response(used: int = 1_100, output: int = 800) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": MODEL,
            "status": "completed",
            "max_output_tokens": OUTPUT_PER_RESPONSE,
            "usage": {
                "input_tokens": used,
                "input_tokens_details": {"cached_tokens": 600},
                "output_tokens": output,
            },
        },
    )


def test_exact_input_count_caps_single_attempt_and_denominator(bundle: Path):
    client, seen = mock_api(
        lambda r: (
            count_response() if r.url.path.endswith("/input_tokens") else generation_response()
        )
    )
    with client:
        result = run(bundle, client)
        with pytest.raises(FileExistsError):
            run(bundle, client)
    assert [str(r.url) for r in seen] == [ENDPOINT + "/input_tokens"] * 2 + [ENDPOINT] * 2
    assert all(r.method == "POST" for r in seen)
    assert result["attempted_http_requests"] == 4
    assert list(result["slots"]) == list(SLOTS)
    assert [r["status"] for r in result["slots"].values()] == [
        "completed",
        "outside_api_pair",
        "completed",
        "outside_api_pair",
    ]
    assert read(bundle / RUN_NAME / "reservation.json") == {
        "input_tokens_including_cached": 2_200,
        "output_tokens_including_reasoning": 4_000,
        "http_requests": 4,
    }
    for index, slot in enumerate(GENERATE):
        count = json.loads(seen[index].content)
        generate = json.loads(seen[index + 2].content)
        assert (bundle / RUN_NAME / f"{slot}-count" / "request.json").read_bytes() == seen[
            index
        ].content
        assert (bundle / RUN_NAME / f"{slot}-generation" / "request.json").read_bytes() == seen[
            index + 2
        ].content
        assert count["input"] == (bundle / f"{slot}.stdin.txt").read_text()
        assert generate == {
            **count,
            "max_output_tokens": OUTPUT_PER_RESPONSE,
            "store": False,
            "stream": False,
        }
        assert count["tools"] == [] and count["tool_choice"] == "none"


def test_rejects_changed_frozen_bytes_before_any_request(bundle: Path):
    (bundle / "submission.stdin.txt").write_text("edited")
    client, seen = mock_api(lambda _: count_response())
    with client, pytest.raises(ValueError, match="frozen request mismatch"):
        run(bundle, client)
    assert not seen
    assert not (bundle / RUN_NAME).exists()


def test_rejects_unsealed_transport_before_any_request(bundle: Path):
    (bundle / "responses-pair-v1-plan.json").unlink()
    client, seen = mock_api(lambda _: count_response())
    with client, pytest.raises(ValueError, match="expected regular artifact"):
        run(bundle, client)
    assert not seen


def test_aggregate_input_preflight_prevents_generation(bundle: Path):
    client, seen = mock_api(lambda _: count_response(60_001))
    with client:
        result = run(bundle, client)
    assert result["stopped_after_error"]
    assert len(seen) == result["attempted_http_requests"] == 2
    assert all(r.url.path.endswith("/input_tokens") for r in seen)
    assert not (bundle / RUN_NAME / "reservation.json").exists()


@pytest.mark.parametrize("used, output", [(1_101, 800), (1_100, 2_001)])
def test_usage_mismatch_preserves_reply_and_stops_second_generation(
    bundle: Path, used: int, output: int
):
    client, seen = mock_api(
        lambda r: (
            count_response()
            if r.url.path.endswith("/input_tokens")
            else generation_response(used, output)
        )
    )
    with client:
        result = run(bundle, client)
    assert result["stopped_after_error"]
    assert len(seen) == 3
    assert (bundle / RUN_NAME / "literal-generation" / "response.json").is_file()
    assert result["slots"]["broadened"]["status"] == "input_counted"


def test_first_http_error_is_captured_without_retry(bundle: Path):
    client, seen = mock_api(lambda _: httpx.Response(429, content=b'{"error":"rate limit"}'))
    with client:
        result = run(bundle, client)
    assert len(seen) == result["attempted_http_requests"] == 1
    assert result["failure_type"] == "HTTPStatusError"
    assert (
        bundle / RUN_NAME / "literal-count" / "response.json"
    ).read_bytes() == b'{"error":"rate limit"}'


def test_compact_route_pair_counts_both_arms_before_generating(tmp_path: Path):
    jobs = []
    for slot in COMPACT_SLOTS:
        path = tmp_path / f"{slot}.stdin.txt"
        wire = f"Frozen compact batch for {slot}\n".encode()
        path.write_bytes(wire)
        jobs.append(
            {"slot": slot, "request": path.name, "bytes": len(wire), "sha256": digest(wire)}
        )
    seal(
        tmp_path / "manifest.json",
        {"experiment": COMPACT_ROUTE_PAIR, "jobs": jobs, "model": MODEL, "limits": LIMITS},
    )
    seal(tmp_path / "responses-pair-v1-plan.json", prepare(tmp_path))
    client, seen = mock_api(
        lambda request: (
            count_response()
            if request.url.path.endswith("/input_tokens")
            else generation_response()
        )
    )
    with client:
        result = run(tmp_path, client)
    assert list(result["slots"]) == list(COMPACT_SLOTS)
    assert all(row["status"] == "completed" for row in result["slots"].values())
    assert [str(request.url) for request in seen] == [ENDPOINT + "/input_tokens"] * 2 + [
        ENDPOINT
    ] * 2
    assert [json.loads(request.content)["input"] for request in seen] == [
        f"Frozen compact batch for {slot}\n" for slot in COMPACT_SLOTS * 2
    ]
