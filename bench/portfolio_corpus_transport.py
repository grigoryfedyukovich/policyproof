"""Native usage accounting and journal-backed collector transport."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from bench.portfolio_corpus_checks import Capture, run_case
from bench.portfolio_corpus_journal import DispatchBlocked, claim_attempt, seal_attempt
from bench.roadmap_full_inputs import canonical, digest, read, seal


@dataclass(frozen=True)
class MeteredReply:
    capture: Capture
    observed_tokens: int


Ledger = Callable[[], dict]
Launch = Callable[[str, bytes], MeteredReply]


@dataclass(frozen=True)
class NativeWindow:
    """Registered native journal plus an exact optional starting event."""

    name: str
    role: str
    session: str
    journal: Path
    start: str | None = None

    def observed(self, outside: tuple[tuple[str, str], ...] = ()) -> dict:
        initial = 0 if self.start is None else None
        running = None
        boundaries = {stamp: None for interval in outside for stamp in interval}
        for index, (first, last) in enumerate(outside):
            if (first >= last or (self.start is not None and first < self.start)
                    or (index and first < outside[index - 1][1])):
                raise DispatchBlocked(f"overlapping or out-of-range meter intervals for {self.name}")
        with self.journal.open() as stream:
            try:
                metadata = json.loads(next(stream))
            except (StopIteration, ValueError) as error:
                raise DispatchBlocked(f"invalid native journal for {self.name}") from error
            if metadata.get("type") != "session_meta" or metadata.get("payload", {}).get("id") != self.session:
                raise DispatchBlocked(f"native session identity mismatch for {self.name}")
            for line in stream:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if self.start is not None and row.get("timestamp") == self.start:
                    initial = running
                record = row.get("payload", {})
                if record.get("type") != "token_count":
                    continue
                usage = (record.get("info") or {}).get("total_token_usage")
                if isinstance(usage, dict) and type(usage.get("total_tokens")) is int:
                    running = usage["total_tokens"]
                    if row.get("timestamp") in boundaries:
                        boundaries[row["timestamp"]] = running
        if initial is None or running is None or running < initial:
            raise DispatchBlocked(f"native token window unavailable for {self.name}")
        result = {"name": self.name, "role": self.role, "session": self.session,
                  "observed_tokens": running - initial, "status": "observed"}
        if outside:
            if any(value is None for value in boundaries.values()) or any(
                not initial <= boundaries[first] <= boundaries[last] <= running for first, last in outside
            ):
                raise DispatchBlocked(f"unverified outside-work meter intervals for {self.name}")
            separate = sum(boundaries[last] - boundaries[first] for first, last in outside)
            if separate > result["observed_tokens"]:
                raise DispatchBlocked(f"outside-work usage exceeds its native window for {self.name}")
            result["observed_tokens"] -= separate
            result["outside_coordination_tokens"] = separate
        return result


def native_ledger(
    main: NativeWindow, workers: Sequence[NativeWindow], *, cap: int, reservation: int,
    role_caps: dict[str, int], session_caps: dict[str, int],
) -> dict:
    """Read every registered worker's observed usage before a new launch."""
    try:
        coordinator = main.observed()
        observed = [worker.observed() for worker in workers]
    except OSError as error:
        raise DispatchBlocked(f"registered native journal is unavailable: {error}") from error
    return {"validated": True, "status": "active", "main": coordinator, "workers": observed,
            "registered_workers": [worker.name for worker in workers],
            "role_caps": role_caps, "session_caps": session_caps,
            "budget": {"cap_tokens": cap, "next_dispatch_tokens": reservation,
                       "observed_tokens": sum(row["observed_tokens"] for row in (coordinator, *observed))}}


class JournalTransport:
    """Journal-backed transport. A provider is injected and no live default exists."""

    def __init__(self, root: Path, ledger: Ledger, launch: Launch) -> None:
        self.root, self.ledger, self.launch = root, ledger, launch

    def _require_accounted(self, ledger: dict) -> None:
        workers = [ledger.get("main", {}), *ledger.get("workers", [])]
        observed = {row.get("session"): row.get("observed_tokens") for row in workers
                    if row.get("status") == "observed"}
        for path in self.root.glob("*/seal.json"):
            usage = json.loads((path.parent / "usage.bin").read_bytes())
            if observed.get(usage["session_id"], -1) < usage["observed_tokens"]:
                raise DispatchBlocked("prior sealed session is missing from observed usage")

    def _restore(self, stage: Path, role: str, wire: bytes) -> Capture:
        packet, response, usage = [(stage / name).read_bytes() for name in
                                    ("request.bin", "reply.bin", "usage.bin")]
        seal = json.loads((stage / "seal.json").read_bytes())
        data = json.loads(usage)
        manifest = {"request_sha256": digest(packet), "reply_sha256": digest(response),
                    "usage_sha256": digest(usage)}
        if seal != manifest or packet != wire or data["role"] != role or data["model"] != "gpt-6-luna":
            raise DispatchBlocked("sealed result does not match the requested role, model and bytes")
        return Capture(data["session_id"], digest(packet), response, data["model"])

    def __call__(self, role: str, wire: bytes) -> Capture:
        stage = self.root / digest(canonical([role, digest(wire)]))
        if (stage / "seal.json").is_file():
            return self._restore(stage, role, wire)
        ledger = self.ledger()
        self._require_accounted(ledger)
        decision = claim_attempt(stage, wire, ledger)
        if decision == "sealed_exact_request_no_dispatch":
            return self._restore(stage, role, wire)
        if decision != "dispatch_permitted_once":
            raise DispatchBlocked(decision)
        result = self.launch(role, wire)
        record = result.capture
        if (record.request_sha256 != digest(wire) or not record.session_id
                or record.model != "gpt-6-luna" or type(result.observed_tokens) is not int
                or result.observed_tokens <= 0):
            raise DispatchBlocked("dispatched session lacks a matching native model and usage receipt")
        seal_attempt(stage, wire, record.response, {"role": role, "session_id": record.session_id,
                     "model": record.model, "observed_tokens": result.observed_tokens})
        return record


def execute_rows(rows: Sequence[dict], transport: JournalTransport, out: Path) -> list[dict]:
    """Run registered positions in order and keep unattempted work resumable."""
    ids = [row["case_id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate registered corpus identity")
    result = []
    blocked = None
    for row in rows:
        case_id = row["case_id"]
        public = {key: row[key] for key in ("case_id", "inputs", "response", "candidate")}
        pin = digest(canonical(public))
        terminal = out / (digest(case_id.encode()) + ".json")
        if terminal.is_file():
            saved = read(terminal)
            if saved["input_sha256"] != pin:
                raise ValueError("terminal result is bound to different corpus inputs")
            result.append(saved)
            continue
        if blocked is None:
            try:
                disposition = run_case(public, transport)
            except DispatchBlocked as error:
                blocked = str(error)
            else:
                saved = {"case_id": case_id, "input_sha256": pin, **disposition}
                seal(terminal, saved)
                result.append(saved)
                continue
        result.append({"case_id": case_id, "input_sha256": pin, "response": row["response"],
                       "status": "not_processed_budget_or_access", "reason": blocked})
    return result
