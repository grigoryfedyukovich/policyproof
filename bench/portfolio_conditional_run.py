"""Count and capture a registered two-response PolicyProof diagnostic.

The four HTTP requests include two provider token counts. Run directories are
single use.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from bench.answer_specific_policy_qa_v1 import _strict
from bench.roadmap_full_inputs import canonical, digest, seal, seal_bytes

MODEL = "gpt-6.2-sol"
ENDPOINT = "https://api.openai.com/v1/responses"
SLOTS = ("literal", "submission", "broadened", "known-region")
GENERATE = ("literal", "broadened")
COMPACT_ROUTE_PAIR = "compact-route-pair-v1"
COMPACT_SLOTS = ("baseline", "route")
LIMITS = {
    "requests": 4,
    "workers": 1,
    "retries": 0,
    "automatic_follow_up": False,
    "input_tokens_including_cached": 120_000,
    "output_tokens_including_reasoning": 8_000,
}
OUTPUT_PER_RESPONSE = 2_000
RUN_NAME = "responses-pair-v1-run"


def _read(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected regular artifact: {path}")
    return path.read_bytes()


def _json(raw: bytes) -> dict[str, Any]:
    value = _strict(raw)
    canonical(value)  # Reject numeric exponents that overflowed during decoding.
    return value


def prepare(root: Path) -> dict[str, Any]:
    """Bind the complete API request bodies to the original frozen messages."""
    raw_manifest = _read(root / "manifest.json")
    manifest = _json(raw_manifest)
    if manifest["model"] != MODEL or canonical(manifest["limits"]) != canonical(LIMITS):
        raise ValueError("unexpected model or budget in the frozen manifest")
    jobs = manifest["jobs"]
    experiment = manifest.get("experiment")
    slots: tuple[str, ...]
    if experiment == COMPACT_ROUTE_PAIR:
        slots, generation_slots = COMPACT_SLOTS, COMPACT_SLOTS
    elif experiment is None:
        slots, generation_slots = SLOTS, GENERATE
    else:
        raise ValueError("unexpected experiment in the frozen manifest")
    if tuple(job["slot"] for job in jobs) != slots:
        raise ValueError("unexpected frozen slots")
    plan: dict[str, Any] = {
        "protocol": "responses-pair-v1",
        "manifest_sha256": digest(raw_manifest),
        "output_reservation": len(generation_slots) * OUTPUT_PER_RESPONSE,
        "http_request_reservation": 2 * len(generation_slots),
        "slots": {},
    }
    for job in jobs:
        slot = job["slot"]
        request_path = f"{slot}.stdin.txt"
        wire = _read(root / request_path)
        if (job["request"], job["bytes"], job["sha256"]) != (request_path, len(wire), digest(wire)):
            raise ValueError(f"frozen request mismatch for {slot}")
        row = {"source_request_sha256": digest(wire), "planned": slot in generation_slots}
        if slot in generation_slots:
            count = {
                "model": MODEL,
                "input": wire.decode("utf-8"),
                "reasoning": {"effort": "low"},
                "text": {"format": {"type": "json_object"}},
                "tools": [],
                "tool_choice": "none",
                "truncation": "disabled",
            }
            generate = {
                **count,
                "max_output_tokens": OUTPUT_PER_RESPONSE,
                "store": False,
                "stream": False,
            }
            row.update(count_request=count, generation_request=generate)
        plan["slots"][slot] = row
    if (
        plan["output_reservation"] > LIMITS["output_tokens_including_reasoning"]
        or plan["http_request_reservation"] > LIMITS["requests"]
    ):
        raise ValueError("request or output reservation exceeds the frozen budget")
    return plan


def _call(
    client: httpx.Client,
    path: Path,
    endpoint: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    path.mkdir()
    body = canonical(payload)
    seal_bytes(path / "request.json", body)
    seal(path / "attempt.json", {"endpoint": endpoint, "sha256": digest(body)})
    response = client.post(endpoint, content=body, headers={"Content-Type": "application/json"})
    raw = response.content
    seal_bytes(path / "response.json", raw)
    seal(path / "capture.json", {"http_status": response.status_code, "sha256": digest(raw)})
    response.raise_for_status()
    return _json(raw)


def run(root: Path, client: httpx.Client) -> dict[str, Any]:
    """Run one registered pair, stopping further dispatch on a transport or budget error."""
    plan = prepare(root)
    sealed_plan = _read(root / "responses-pair-v1-plan.json")
    if sealed_plan != canonical(plan):
        raise ValueError("the API run plan must be frozen before dispatch")
    out = root / RUN_NAME
    out.mkdir()
    generate = tuple(slot for slot, spec in plan["slots"].items() if spec["planned"])
    rows: dict[str, dict[str, Any]] = {
        slot: {"status": "undispatched" if slot in generate else "outside_api_pair"}
        for slot in plan["slots"]
    }
    result: dict[str, Any] = {"attempted_http_requests": 0, "slots": rows}
    try:
        for slot in generate:
            row = rows[slot]
            row["status"] = "input_count_attempted"
            result["attempted_http_requests"] += 1
            report = _call(
                client,
                out / f"{slot}-count",
                ENDPOINT + "/input_tokens",
                plan["slots"][slot]["count_request"],
            )
            count = report.get("input_tokens")
            if (
                report.get("object") != "response.input_tokens"
                or type(count) is not int
                or count < 1
            ):
                raise ValueError("invalid provider input count")
            row.update(status="input_counted", reserved_input_tokens=count)

        input_reserve = sum(rows[slot]["reserved_input_tokens"] for slot in generate)
        if input_reserve > LIMITS["input_tokens_including_cached"]:
            raise ValueError("provider counts exceed the input reservation ceiling")
        seal(
            out / "reservation.json",
            {
                "input_tokens_including_cached": input_reserve,
                "output_tokens_including_reasoning": plan["output_reservation"],
                "http_requests": plan["http_request_reservation"],
            },
        )

        for slot in generate:
            row = rows[slot]
            row["status"] = "generation_attempted"
            result["attempted_http_requests"] += 1
            report = _call(
                client,
                out / f"{slot}-generation",
                ENDPOINT,
                plan["slots"][slot]["generation_request"],
            )
            usage = report.get("usage")
            row["reported_usage"] = usage
            if not isinstance(usage, dict) or not isinstance(
                usage.get("input_tokens_details"), dict
            ):
                raise ValueError("provider omitted token totals or cache accounting")
            used_in = usage.get("input_tokens")
            cached = usage["input_tokens_details"].get("cached_tokens")
            used_out = usage.get("output_tokens")
            if (
                type(used_in) is not int
                or used_in != row["reserved_input_tokens"]
                or type(cached) is not int
                or not 0 <= cached <= used_in
                or type(used_out) is not int
                or not 0 <= used_out <= OUTPUT_PER_RESPONSE
                or report.get("model") != MODEL
                or report.get("max_output_tokens") != OUTPUT_PER_RESPONSE
            ):
                raise ValueError("observed model or usage differs from the reserved request")
            status = report.get("status")
            if status not in ("completed", "incomplete"):
                raise ValueError("provider response lacks a scorable terminal result")
            row["status"] = status
    except (httpx.HTTPError, ValueError) as error:
        result["stopped_after_error"] = True
        result["failure_type"] = type(error).__name__
        if isinstance(error, ValueError):
            result["reason"] = str(error)
    finally:
        seal(out / "ledger.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--dispatch", action="store_true")
    args = parser.parse_args()
    plan = prepare(args.bundle)
    seal(args.bundle / "responses-pair-v1-plan.json", plan)
    if not args.dispatch:
        print("Frozen two count requests and two inference requests. No dispatch.")
        return 0
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        parser.error("OPENAI_API_KEY is required for the Responses API")
    with httpx.Client(
        headers={"Authorization": f"Bearer {key}"},
        timeout=90.0,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        result = run(args.bundle, client)
    print(args.bundle / RUN_NAME / "ledger.json")
    return int(result.get("stopped_after_error", False))


if __name__ == "__main__":
    raise SystemExit(main())
