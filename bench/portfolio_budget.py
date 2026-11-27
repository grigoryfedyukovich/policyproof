"""Resumable, hard-capped Responses transport for the integrated study."""

from __future__ import annotations

import fcntl
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx

from bench.answer_specific_policy_qa_v1 import _strict
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes

ENDPOINT = "https://api.openai.com/v1/responses"
_JOB = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,119}")


def _usage(response: dict[str, Any], count: int, limit: int) -> dict[str, int]:
    usage = response.get("usage")
    if not isinstance(usage, dict):
        raise ValueError("missing usage")
    charged, output = usage.get("input_tokens"), usage.get("output_tokens")
    details = usage.get("input_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    if (
        type(charged) is not int
        or charged != count
        or type(cached) is not int
        or not 0 <= cached <= charged
        or type(output) is not int
        or not 0 <= output <= limit
        or usage.get("total_tokens") != charged + output
    ):
        raise ValueError("unverified provider accounting")
    return {
        "input_tokens": charged,
        "uncached_input_tokens": charged - cached,
        "cached_input_tokens": cached,
        "output_tokens": output,
    }


def _reply(response: dict[str, Any]) -> dict[str, Any] | None:
    if response.get("status") != "completed":
        return None
    output = response.get("output")
    if not isinstance(output, list) or any(
        not isinstance(item, dict) or item.get("type") not in {"message", "reasoning"}
        for item in output
    ):
        return None
    messages = [item for item in output if item["type"] == "message"]
    if len(messages) != 1 or messages[0].get("role") != "assistant":
        return None
    contents = messages[0].get("content")
    if not isinstance(contents, list) or len(contents) != 1:
        return None
    block = contents[0]
    if (
        not isinstance(block, dict)
        or block.get("type") != "output_text"
        or not isinstance(block.get("text"), str)
    ):
        return None
    try:
        return _strict(block["text"].encode())
    except ValueError:
        return None


class BudgetedResponses:
    """Reserve counted input and capped output before crossing the network boundary."""

    def __init__(
        self, root: Path, client: httpx.Client, *, model: str, token_cap: int, http_cap: int
    ):
        if not model.strip() or any(
            type(cap) is not int or cap < 1 for cap in (token_cap, http_cap)
        ):
            raise ValueError("invalid transport configuration")
        self.root, self.client = root, client
        self.model, self.token_cap, self.http_cap = model, token_cap, http_cap
        root.mkdir(parents=True, exist_ok=True)
        seal(
            root / "budget.json",
            {
                "endpoint": ENDPOINT,
                "model": model,
                "token_cap": token_cap,
                "http_cap": http_cap,
                "retries": 0,
                "concurrency": 1,
            },
        )

    @contextmanager
    def _lock(self) -> Iterator[None]:
        with (self.root / "budget.lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _summary(self) -> dict[str, Any]:
        reserved, attempted, unverified = 0, 0, 0
        usage = dict.fromkeys(
            ("input_tokens", "uncached_input_tokens", "cached_input_tokens", "output_tokens"), 0
        )
        for job in (self.root / "slots").glob("*"):
            if (job / "count-attempt.json").is_file():
                attempted += 1
            if (job / "reservation.json").is_file():
                reserved += read(job / "reservation.json")["tokens"]
                attempted += 1
                end = job / "terminal.json"
                row = read(end) if end.is_file() else {}
                if row.get("usage") is None:
                    unverified += 1
                else:
                    for key in usage:
                        usage[key] += row["usage"][key]
        stopped = self.root / "stop.json"
        return {
            "reserved_input_and_output": reserved,
            "attempted_http": attempted,
            "unverified_generation_attempts": unverified,
            "usage": usage,
            "stopped": read(stopped) if stopped.is_file() else None,
        }

    def summary(self) -> dict[str, Any]:
        with self._lock():
            return self._summary()

    def _post(self, endpoint: str, body: bytes, path: Path) -> dict[str, Any]:
        response = self.client.post(
            endpoint, content=body, headers={"Content-Type": "application/json"}
        )
        seal_bytes(path, response.content)
        response.raise_for_status()
        return _strict(response.content)

    def __call__(self, job_id: str, wire: bytes, output_cap: int) -> dict[str, Any] | None:
        if not _JOB.fullmatch(job_id) or type(output_cap) is not int or output_cap < 16:
            raise ValueError("invalid job identifier or output cap")
        base = {
            "model": self.model,
            "input": wire.decode(),
            "reasoning": {"effort": "low"},
            "text": {"format": {"type": "json_object"}},
            "tools": [],
            "tool_choice": "none",
            "truncation": "disabled",
        }
        body = canonical(base | {"max_output_tokens": output_cap, "store": False, "stream": False})
        with self._lock():
            slot = self.root / "slots" / job_id
            seal_bytes(slot / "prompt.txt", wire)
            seal_bytes(slot / "count-request.json", canonical(base))
            seal_bytes(slot / "request.json", body)
            end = slot / "terminal.json"
            if end.is_file():
                terminal = read(end)
                if terminal.get("response_sha256") is not None:
                    raw = (slot / "response.json").read_bytes()
                    if digest(raw) != terminal["response_sha256"]:
                        raise ValueError("saved response changed after capture")
                    return _reply(_strict(raw)) if terminal.get("usage") is not None else None
                return None
            if (slot / "count-attempt.json").is_file():
                seal(end, {"status": "interrupted_first_attempt"})
                seal(
                    self.root / "stop.json", {"job": job_id, "reason": "interrupted_first_attempt"}
                )
                return None

            totals = self._summary()
            if totals["stopped"] or totals["unverified_generation_attempts"]:
                return None
            if (
                totals["attempted_http"] + 2 > self.http_cap
                or totals["reserved_input_and_output"] + output_cap >= self.token_cap
            ):
                seal(self.root / "stop.json", {"job": job_id, "reason": "dispatch_cap"})
                return None
            seal(slot / "count-attempt.json", {"sha256": digest(canonical(base))})
            try:
                counted = self._post(
                    ENDPOINT + "/input_tokens", canonical(base), slot / "count-response.json"
                )
                count = counted.get("input_tokens")
                if (
                    counted.get("object") != "response.input_tokens"
                    or type(count) is not int
                    or count < 1
                ):
                    raise ValueError("unverified input count")
                reserved = count + output_cap
                if totals["reserved_input_and_output"] + reserved > self.token_cap:
                    seal(self.root / "stop.json", {"job": job_id, "reason": "token_cap"})
                    seal(end, {"status": "undispatched_token_cap"})
                    return None
                seal(
                    slot / "reservation.json",
                    {
                        "tokens": reserved,
                        "counted_input_tokens": count,
                        "output_cap": output_cap,
                        "request_sha256": digest(body),
                    },
                )
                response = self._post(ENDPOINT, body, slot / "response.json")
                if (
                    response.get("model") != self.model
                    or response.get("max_output_tokens") != output_cap
                    or response.get("status") not in {"completed", "incomplete"}
                ):
                    raise ValueError("provider did not attest the reserved generation")
                usage = _usage(response, count, output_cap)
            except (ValueError, httpx.HTTPError):
                seal(self.root / "stop.json", {"job": job_id, "reason": "unverified_transport"})
                seal(end, {"status": "unverified_transport"})
                return None
            seal(
                end,
                {
                    "status": response["status"],
                    "usage": usage,
                    "response_sha256": digest((slot / "response.json").read_bytes()),
                },
            )
            return _reply(response)
