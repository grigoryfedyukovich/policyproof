"""Plan and journal label-blind batches for an isolated Luna launcher."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from itertools import accumulate
from math import ceil
from pathlib import Path

from pydantic import ValidationError

from bench.portfolio_corpus_carryforward import load_resume
from bench.portfolio_corpus_checks import CHECKS, Capture, packet_for, run_case
from bench.portfolio_compact import CandidateReply
from bench.portfolio_corpus_journal import claim_attempt, delivery_chunks, parse_batch, prepare_delivery, seal_attempt, verify_receipt
from bench.portfolio_corpus_planning import forecast as forecast_completion, pack
from bench.portfolio_corpus_transport import DispatchBlocked, JournalTransport, NativeWindow, native_ledger
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes

ROLES = ("proposal/source/1", "proposal/source/2", "proposal/polarity/1", "proposal/polarity/2",
         "admission/1", "admission/2", "outcome/1", "outcome/2")
DELIVERY_MODES = {"sequential_chunks", "paired_chunks", "single_call_chunks"}


def dispatch_stop(cap: int) -> int:
    """Keep one million tokens for the final native-session overrun reserve."""
    return cap - 1000000


def experimental_sessions(workers) -> int:
    return sum(worker["role"] in {"production", "outcome"} for worker in workers)


def runtime_pins() -> dict:
    sources = (Path(__file__), *(Path(__file__).with_name(name + ".py") for name in (
        "portfolio_corpus_checks", "portfolio_corpus_transport", "portfolio_polarity_check",
        "portfolio_source_check", "portfolio_revision", "portfolio_runtime", "portfolio_compact",
        "roadmap_full_inputs", "answer_specific_policy_qa_v1", "portfolio_corpus_outcomes",
        "portfolio_corpus_journal", "portfolio_corpus_planning",
        "portfolio_corpus_carryforward",
    )))
    return {p.name: digest(p.read_bytes()) for p in sources}


class Pending(Exception):
    def __init__(self, role: str, wire: bytes) -> None:
        self.role, self.wire = role, wire


class BatchRun:
    """The launcher may act only on a successful claim from this run."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.config = read(root / "run.json")
        if self.config["model"] != "gpt-6-luna":
            raise ValueError("the registered transport must use Luna")
        self.delivery_mode = self.config.get("delivery_mode", "sequential_chunks")
        if self.delivery_mode not in DELIVERY_MODES:
            raise ValueError("invalid registered delivery mode")
        if self.config["runtime_sha256"] != runtime_pins():
            raise DispatchBlocked("registered Python runtime has changed")
        self.fingerprint = digest(canonical(self.config))
        self.carried_batches = self._load_carried_failures()
        self.resumed_batches = load_resume(self.root, self.config)

    def _load_carried_failures(self) -> list[dict]:
        pin = self.config.get("failure_carryforward")
        if pin is None:
            return []
        raw = (self.root / "carried-failures.json").read_bytes()
        data = json.loads(raw)
        if (digest(raw) != pin["sha256"] or data["schema"] != "policyproof-proposal-failures-v1"
                or data["predecessor_sha256"] != pin["predecessor_sha256"]
                or data["baseline_sha256"] != self.config["baseline_sha256"]
                or data["evaluator_labels_sha256"] != self.config["evaluator_labels_sha256"]):
            raise DispatchBlocked("carried failures differ from the registered predecessor or inputs")
        batches = data["batches"]
        sessions = {row["session_id"] for row in batches}
        slots = [(row["role"], request) for row in batches for request in row["request_sha256"]]
        if (len(sessions) != len(batches) or len(set(slots)) != len(slots)
                or any(row["role"] not in ROLES[:4] or not row["request_sha256"] for row in batches)):
            raise DispatchBlocked("carried proposal failures have duplicate or invalid identities")
        return batches

    def _carried_failures(self) -> dict:
        return {(row["role"], request): None for row in self.carried_batches for request in row["request_sha256"]}

    def _terminal_captures(self) -> dict:
        captures = self._carried_failures()
        for row in self.resumed_batches:
            for request, response in row["responses"].items():
                slot = row["role"], request
                if row["role"] not in ROLES or slot in captures:
                    raise DispatchBlocked("resume results contain a duplicate or invalid request identity")
                captures[slot] = (Capture(row["session_id"], request, canonical(response), self.config["model"])
                                  if response is not None else None)
        return captures

    def _id(self, batch: dict) -> str:
        return digest(canonical([self.fingerprint, batch]))

    def _batch(self, key: str) -> dict:
        if len(key) != 64 or any(ch not in "0123456789abcdef" for ch in key):
            raise DispatchBlocked("invalid batch identity")
        batch = read(self.root / "queue" / (key + ".json"))
        if self._id(batch) != key or batch["role"] not in ROLES:
            raise DispatchBlocked("batch request hash or role does not reproduce")
        return batch

    def _stage(self, key: str) -> Path:
        return self.root / "attempts" / key

    def _delivery_manifest(self, key: str) -> Path:
        return (self.root / "deliveries" / key).resolve() / "manifest.json"

    def _keys(self) -> list[str]:
        def order(key):
            batch = self._batch(key)
            role = ROLES.index(batch["role"])
            group = digest(canonical(sorted(batch["request_sha256"].values())))
            return role // 2, group, role
        return sorted((path.stem for path in (self.root / "queue").glob("*.json")), key=order)

    def _parse(self, batch: dict, stage: Path) -> list[dict]:
        try:
            envelope = read(stage / "reply.bin")
        except ValueError:
            envelope = None
        result = parse_batch(list(batch["members"]), envelope)
        seal(stage / "parse.json", result)
        return result["cases"]

    def _first_proposal(self) -> str | None:
        sample = self.root / "initial-sample.json"
        ids = read(sample)["ids"] if sample.is_file() else []
        return ids[0] if ids else None

    def _qualify_first_reply(self, key: str, batch: dict, items: list[dict]) -> dict:
        wire = json.loads(batch["wire"])
        targets = {row["id"]: row["request"]["inputs"]["question"] for row in wire["rows"]}
        review_type = CHECKS[batch["role"].split("/")[1]].Review
        usable = 0
        for item in items:
            if item["status"] != "present":
                continue
            try:
                review = review_type.model_validate(item["row"].get("response"))
            except ValidationError:
                continue
            usable += review.target == targets[item["id"]]
        evidence = {"id": key, "expected_rows": len(items), "usable_rows": usable,
                    "seal_sha256": digest((self._stage(key) / "seal.json").read_bytes())}
        seal(self.root / "first-delivery.json", evidence)
        return evidence

    def _require_first_reply(self, key: str) -> None:
        first = self._first_proposal()
        if first is None or key == first:
            return
        stage = self._stage(first)
        if not (stage / "seal.json").is_file():
            raise DispatchBlocked("first proposal has not sealed")
        path = self.root / "first-delivery.json"
        if path.is_file():
            evidence = read(path)
        else:
            batch = self._batch(first)
            JournalTransport(stage.parent, lambda: {}, lambda *_: None)._restore(
                stage, batch["role"], batch["wire"].encode()
            )
            evidence = self._qualify_first_reply(first, batch, self._parse(batch, stage))
        if evidence["id"] != first or evidence["seal_sha256"] != digest((stage / "seal.json").read_bytes()):
            raise DispatchBlocked("first proposal qualification differs from its seal")
        if evidence["usable_rows"] == 0:
            raise DispatchBlocked("first proposal batch returned zero usable review rows")

    def _captures(self, keys: list[str]) -> dict:
        captured = self._terminal_captures()
        for path in (self.root / "oversized").glob("*.json"):
            rejected = read(path)
            captured[(rejected["role"], rejected["request_sha256"])] = None
        for key in keys:
            batch, stage = self._batch(key), self._stage(key)
            if not (stage / "seal.json").is_file():
                continue
            journal = JournalTransport(stage.parent, lambda: {}, lambda *_: None)
            whole = journal._restore(stage, batch["role"], batch["wire"].encode())
            for item in self._parse(batch, stage):
                slot = (batch["role"], batch["request_sha256"][item["id"]])
                if slot in captured:
                    raise DispatchBlocked("one role and request has multiple terminal outcomes")
                reply = (item.get("row") or {}).get("response")
                captured[slot] = (Capture(whole.session_id, slot[1], canonical(reply), whole.model)
                                  if item["status"] == "present" and isinstance(reply, dict) else None)
        return captured

    def plan(self, baseline: Path) -> dict:
        raw = baseline.read_bytes()
        if digest(raw) != self.config["baseline_sha256"]:
            raise DispatchBlocked("baseline file differs from registration")
        keys = self._keys()
        pending = [key for key in keys if not (self._stage(key) / "seal.json").is_file()]
        if pending:
            return {"queue": pending, "state": "resume_queue"}
        captured = self._captures(keys)
        frontier, final, enrolled = [], [], set()

        def get_capture(role, wire):
            slot = (role, digest(wire))
            if slot not in captured:
                raise Pending(role, wire)
            return captured[slot]

        for line in raw.splitlines():
            stored = json.loads(line)
            q = stored["case_id"]
            if q in enrolled:
                raise ValueError("duplicate corpus position")
            enrolled.add(q)
            row = {k: stored[k] for k in ("inputs", "response", "candidate")}
            try:
                outcome = run_case(row, get_capture)
            except Pending as p:
                frontier.append({"case_id": q, "role": p.role, "request": json.loads(p.wire)})
            else:
                final.append({"case_id": q, **outcome})
        if not frontier:
            raw_final = b"".join(canonical(row) + b"\n" for row in final)
            if self.config.get("resumed_final_sha256", digest(raw_final)) != digest(raw_final):
                raise DispatchBlocked("resumed production ledger differs from the sealed predecessor")
            seal_bytes(self.root / "final-ledger.jsonl", raw_final)
            return {"completed": len(final), "pending": 0, "queue": []}
        role = min((row["role"] for row in frontier), key=ROLES.index)
        rows = [row for row in frontier if row["role"] == role]
        roles = {role}
        if role.endswith("/1"):
            partner = role[:-1] + "2"
            roles.add(partner)
            rows += [row | {"role": partner} for row in rows
                     if (partner, digest(canonical(row["request"]))) not in captured]
        queued = self._queue(rows, roles)
        if role.startswith("proposal/") and not (self.root / "initial-sample.json").exists():
            # Each pair has the same input hashes. The queue orders paired roles
            # together so the first two packs can be metered before continuation.
            sample = queued["queue"][:4]
            seal(self.root / "initial-sample.json", {"ids": sample, "role": role})
        return {"completed": len(final), "pending": len(frontier), "role": role, **queued}

    def _pack(self, rows: list[dict]) -> dict:
        caps = self.config["limits"]
        if not (0 < caps["cases"] <= 20 and 0 < caps["bytes"] <= 100000):
            raise DispatchBlocked("invalid registered batch limits")
        return pack(rows, caps["cases"], caps["bytes"])

    def _delivery_work(self, batches: list[dict]) -> tuple[int, int]:
        turns = prefix_bytes = 0
        for batch in batches:
            sizes = [len(chunk) for chunk in delivery_chunks(batch["wire"].encode())]
            group_size = {"sequential_chunks": 1, "paired_chunks": 2, "single_call_chunks": len(sizes)}[self.delivery_mode]
            groups = [sum(sizes[start:start + group_size]) for start in range(0, len(sizes), group_size)]
            turns += len(groups) + 1
            prefix_bytes += sum(accumulate(groups))
        return turns, prefix_bytes

    def _proposal_inventory(self, rows: list[dict], captured: dict) -> dict:
        remaining, eligible = [], set()
        carried = {slot for slot in self._terminal_captures() if slot[0].startswith("proposal/")}
        matched_carried = set()
        for row in rows:
            if row["response"] is None or row["candidate"] is None:
                continue
            packet = packet_for(row["inputs"], row["response"])
            candidate = CandidateReply.model_validate(row["candidate"])
            for name, checker in CHECKS.items():
                wire = checker.request(packet, candidate)
                if wire is None:
                    continue
                eligible.add(row["case_id"])
                for n in (1, 2):
                    role = f"proposal/{name}/{n}"
                    slot = (role, digest(wire))
                    if slot in carried:
                        matched_carried.add(slot)
                    if slot not in captured:
                        remaining.append({"case_id": row["case_id"], "role": role, "request": json.loads(wire)})
        if matched_carried != carried:
            raise DispatchBlocked("a carried failure no longer matches a frozen proposal request")
        packed = self._pack(remaining)
        batches = packed["batches"]
        turns, prefix_bytes = self._delivery_work(batches)
        return {"proposal_sessions": len(batches), "proposal_bytes": sum(len(b["wire"].encode()) for b in batches),
                "proposal_delivery_turns": turns, "proposal_prefix_bytes": prefix_bytes,
                "positions_eligible": len(eligible), "oversized_proposal_requests": len(packed["oversized"])}

    def preflight(self, baseline: Path, labels: Path) -> dict:
        """Freeze the proposal inventory and an unchanged-outcome cost scenario."""
        from bench.portfolio_corpus_outcomes import prepare

        base, evaluator = baseline.read_bytes(), labels.read_bytes()
        if (digest(base) != self.config["baseline_sha256"]
                or digest(evaluator) != self.config["evaluator_labels_sha256"]):
            raise DispatchBlocked("preflight requires registered input bytes")
        rows = [json.loads(line) for line in base.splitlines()]
        inventory = self._proposal_inventory(rows, self._terminal_captures())
        outcomes = self.config["outcomes"]
        final = rows
        if "resumed_final_sha256" in self.config:
            raw_final = (self.root / "final-ledger.jsonl").read_bytes()
            if digest(raw_final) != self.config["resumed_final_sha256"]:
                raise DispatchBlocked("outcome preflight requires the pinned production ledger")
            final = [json.loads(line) for line in raw_final.splitlines()]
        requests, _ = prepare(rows, final, json.loads(evaluator),
                              fixed_count=outcomes["fixed_count"], audit_count=outcomes["audit_count"])
        pending_outcomes = self._outstanding_outcomes(requests)
        packed = self._pack(pending_outcomes)
        baseline_outcomes = packed["batches"]
        turns, prefix_bytes = self._delivery_work(baseline_outcomes)
        work = {"baseline_outcome_sessions": len(baseline_outcomes),
                "baseline_outcome_bytes": sum(len(batch["wire"].encode()) for batch in baseline_outcomes),
                "baseline_outcome_delivery_turns": turns, "baseline_outcome_prefix_bytes": prefix_bytes,
                "oversized_outcome_requests": len(packed["oversized"])}
        preflight = {"run_sha256": self.fingerprint, "carried_failed_requests": len(self._carried_failures()),
                     **inventory, **work}
        seal(self.root / "preflight.json", preflight)
        return preflight

    def _require_preflight(self, receipt: dict) -> None:
        path = self.root / "preflight.json"
        if not path.is_file():
            raise DispatchBlocked("run preflight before the first paired packs")
        plan = read(path)
        if plan["run_sha256"] != self.fingerprint:
            raise DispatchBlocked("preflight differs from the frozen run")
        prior = experimental_sessions(receipt["workers"])
        sealed = [self._batch(p.parent.name) for p in (self.root / "attempts").glob("*/seal.json")]
        sessions = plan["proposal_sessions"] + plan["baseline_outcome_sessions"] - len(sealed)
        sealed_turns, sealed_prefix_bytes = self._delivery_work(sealed)
        turns = plan["proposal_delivery_turns"] + plan["baseline_outcome_delivery_turns"] - sealed_turns
        prefix_bytes = plan["proposal_prefix_bytes"] + plan["baseline_outcome_prefix_bytes"] - sealed_prefix_bytes
        limits = self.config["budget"]
        if prior + sessions > limits["sessions"]:
            raise DispatchBlocked("proposal and baseline outcome schedule exceeds the experimental session cap")
        calibration = limits.get("preflight_calibration")
        if not isinstance(calibration, dict) or calibration.get("delivery_mode") != self.delivery_mode or any(
                type(calibration.get(key)) is not int or calibration[key] <= 0
                for key in ("turn_tokens", "tokens_per_prefix_kib", "reply_tokens")):
            raise DispatchBlocked("preflight has no token calibration for the registered delivery mode")
        estimated = (turns * calibration["turn_tokens"] + max(sessions, 0) * calibration["reply_tokens"]
                     + ceil(prefix_bytes * calibration["tokens_per_prefix_kib"] / 1024))
        if estimated + receipt["budget"]["next_dispatch_tokens"] + receipt["budget"]["observed_tokens"] > limits["cap"]:
            raise DispatchBlocked(f"preflight estimates {estimated} tokens for proposals and baseline outcomes, exceeding remaining budget")

    def _queue(self, rows: list[dict], roles: set[str]) -> dict:
        packed = self._pack(rows)
        by_id = {(row["role"], row["case_id"]): digest(canonical(row["request"])) for row in rows}
        covered = set()
        rejected = []

        def bind(batch_role, ids, pin):
            slots = [(batch_role, q) for q in ids]
            if not ids or any(q in covered or by_id.get(q) != pin for q in slots) or len(ids) != len(set(ids)):
                raise DispatchBlocked("batch aliases do not match their canonical input requests")
            covered.update(slots)
        for item in packed["oversized"]:
            if item["role"] not in roles:
                raise DispatchBlocked("oversized row belongs to another role")
            pin = by_id[(item["role"], item["case_ids"][0])]
            bind(item["role"], item["case_ids"], pin)
            key = digest(canonical([item["role"], pin]))
            rejected.append((key, item | {"request_sha256": pin}))
        batches = []
        for batch in packed["batches"]:
            if batch["role"] not in roles:
                raise DispatchBlocked("batch role differs from the current frontier")
            for item_id, aliases in batch["members"].items():
                bind(batch["role"], aliases, batch["request_sha256"][item_id])
            key = self._id(batch)
            batches.append((key, batch))
        if covered != by_id.keys():
            raise DispatchBlocked("packer omitted frontier positions")
        for key, item in rejected:
            seal(self.root / "oversized" / (key + ".json"), item)
        for key, batch in batches:
            seal(self.root / "queue" / (key + ".json"), batch)
        new = {key for key, _ in batches}
        return {"queue": [key for key in self._keys() if key in new], "oversized": len(rejected)}

    def _outcome_inputs(self, baseline: Path, labels: Path):
        from bench.portfolio_corpus_outcomes import prepare

        base = baseline.read_bytes()
        final = (self.root / "final-ledger.jsonl").read_bytes()
        evaluator = labels.read_bytes()
        if digest(base) != self.config["baseline_sha256"]:
            raise DispatchBlocked("outcomes require the registered baseline")
        if digest(evaluator) != self.config["evaluator_labels_sha256"]:
            raise DispatchBlocked("outcomes require the registered evaluator labels")
        baseline_rows = [json.loads(line) for line in base.splitlines()]
        final_rows = [json.loads(line) for line in final.splitlines()]
        frozen = self.config.get("outcomes", {})
        frontier, key = prepare(baseline_rows, final_rows, json.loads(evaluator),
                                fixed_count=frozen.get("fixed_count", 106),
                                audit_count=frozen.get("audit_count", 100))
        seal(self.root / "evaluator" / "blind-key.json", key)
        return frontier, key

    def plan_outcomes(self, baseline: Path, labels: Path) -> dict:
        frontier, _ = self._outcome_inputs(baseline, labels)
        queued = self._queue(self._outstanding_outcomes(frontier), {"outcome/1", "outcome/2"})
        pending = [key for key in queued["queue"] if not (self._stage(key) / "seal.json").is_file()]
        return queued | {"queue": pending, "requests": len(frontier)}

    def _outstanding_outcomes(self, frontier: list[dict]) -> list[dict]:
        carried = {slot for slot in self._terminal_captures() if slot[0].startswith("outcome/")}
        matched = set()
        pending = []
        for row in frontier:
            slot = row["role"], digest(canonical(row["request"]))
            if slot in carried:
                matched.add(slot)
            else:
                pending.append(row)
        if matched != carried:
            raise DispatchBlocked("a carried assessment no longer matches a frozen outcome request")
        return pending

    def _sample_pins(self) -> dict:
        ids = read(self.root / "initial-sample.json")["ids"]
        return {key: digest((self._stage(key) / "seal.json").read_bytes()) for key in ids}

    def _checkpoint(self, key: str) -> dict | None:
        initial = self.root / "initial-sample.json"
        if not initial.is_file() or key in read(initial)["ids"]:
            return None
        path = self.root / "cost-checkpoint.json"
        if not path.is_file():
            raise DispatchBlocked("cost checkpoint required after the initial paired packs")
        receipt = read(path)
        if receipt["sample_pins"] != self._sample_pins() or receipt["run_sha256"] != self.fingerprint:
            raise DispatchBlocked("cost checkpoint does not bind this run and its observed packs")
        expected = self._run_forecast(receipt["facts"])
        if receipt["result"] != expected or not expected["permit"]:
            raise DispatchBlocked("projected completion does not fit the registered resources")
        return expected

    def _observation_facts(self, baseline: Path) -> tuple[list[dict], dict]:
        raw = baseline.read_bytes()
        if digest(raw) != self.config["baseline_sha256"]:
            raise DispatchBlocked("cost inventory requires the registered baseline")
        sample = read(self.root / "initial-sample.json")["ids"]
        if len(sample) != 4 or any(
            not (self._stage(key) / "seal.json").is_file() for key in sample
        ):
            raise DispatchBlocked("first paired production packs have not been sealed")
        samples = []
        for key in sample:
            batch, stage = self._batch(key), self._stage(key)
            journal = JournalTransport(stage.parent, lambda: {}, lambda *_: None)
            whole = journal._restore(stage, batch["role"], batch["wire"].encode())
            usage = read(stage / "usage.bin")
            samples.append({"id": whole.session_id, "delivered_bytes": len(batch["wire"].encode()),
                            "tokens": usage["observed_tokens"], "role": batch["role"],
                            "members": {pin: batch["members"][slot][0]
                                        for slot, pin in batch["request_sha256"].items()}})
        rows = [json.loads(line) for line in raw.splitlines()]
        captures = self._captures(self._keys())
        by_id = {row["case_id"]: row for row in rows}
        for left, right in zip(samples[::2], samples[1::2], strict=True):
            if not (left["role"].endswith("/1") and right["role"] == left["role"][:-1] + "2"
                    and left["members"] == right["members"] and left["id"] != right["id"]):
                raise DispatchBlocked("initial samples are not independent paired packs")
            checker = CHECKS[left["role"].split("/")[1]]
            usable = proposals = 0
            for pin, case_id in left["members"].items():
                replies = [captures.get((sample["role"], pin)) for sample in (left, right)]
                if any(reply is None for reply in replies):
                    continue
                row = by_id[case_id]
                packet = packet_for(row["inputs"], row["response"])
                candidate = CandidateReply.model_validate(row["candidate"])
                wire = checker.request(packet, candidate)
                if wire is None or digest(wire) != pin:
                    raise DispatchBlocked("paired observation does not match its frozen request")
                result = checker.collect(packet, candidate, wire, [reply.response for reply in replies])
                bindings = result.get("bindings")
                if not bindings or set(bindings) - {"keep", "bound"}:
                    continue
                usable += 1
                proposals += "proposed" in result
            left["observed_cases"] = usable
            left["bound_proposals"] = proposals
        return samples, self._proposal_inventory(rows, captures)

    def _meter(self, usage_config: Path, extra_reserve: int = 0, *, require_slot: bool = True) -> dict:
        work = read(usage_config)
        accounting = self.config.get("accounting")
        if accounting is not None:
            if (work["main"] != accounting["coordinator"]
                    or any(row not in work["workers"] for row in accounting["required_workers"])):
                raise DispatchBlocked("cumulative usage windows differ from registration")
        main = NativeWindow(**(work["main"] | {"journal": Path(work["main"]["journal"])}))
        workers = [NativeWindow(**(row | {"journal": Path(row["journal"])})) for row in work["workers"]]
        limits = self.config["budget"]
        experimental = sum(worker.role in {"production", "outcome"} for worker in workers)
        if (type(limits["cap"]) is not int or not 1000000 < limits["cap"] or not 0 < limits["sessions"] <= 160
                or (require_slot and experimental >= limits["sessions"])):
            raise DispatchBlocked("declared dispatch window or session allowance does not permit a launch")
        if not 0 < limits["role_caps"].get(main.role, 0) <= limits["cap"]:
            raise DispatchBlocked("invalid registered coordinator role allocation")
        attempts = self.root / "attempts"
        largest = max((read(p)["observed_tokens"] for p in attempts.glob("*/usage.bin")), default=0)
        if accounting is not None:
            largest = max(largest, accounting["predecessor_session_reserve"])
        reserve = max(limits["reserve"], 1000000, largest) + extra_reserve
        receipt = native_ledger(main, workers, cap=limits["cap"], reservation=reserve,
                                role_caps=limits["role_caps"], session_caps=work["session_caps"])
        if accounting is not None and receipt["budget"]["observed_tokens"] < accounting["observed_floor"]:
            raise DispatchBlocked("native cumulative usage is below the registered carryforward")
        reported = {row["session"]: row["observed_tokens"] for row in receipt["workers"] if row["role"] == "production"}
        if any(reported.get(row["session_id"], -1) < row["observed_tokens"]
               for row in (*self.carried_batches, *self.resumed_batches)):
            raise DispatchBlocked("native usage for a carried proposal is missing")
        journal = JournalTransport(attempts, lambda: receipt, lambda *_: None)
        journal._require_accounted(receipt)
        sessions = [row["session"] for row in (receipt["main"], *receipt["workers"])]
        if len(sessions) != len(set(sessions)):
            raise DispatchBlocked("native ledger repeats a session")
        return receipt

    def _run_forecast(self, payload: dict) -> dict:
        try:
            return forecast_completion(payload)
        except ValueError as error:
            return {"permit": False, "status": "budget_incomplete", "reason": str(error)}

    def forecast(self, baseline: Path, usage_config: Path) -> dict:
        old = self.root / "cost-checkpoint.json"
        if old.is_file():
            existing = read(old)
            if (existing["run_sha256"] != self.fingerprint or existing["sample_pins"] != self._sample_pins()
                    or existing["result"] != self._run_forecast(existing["facts"])):
                raise DispatchBlocked("sealed cost checkpoint no longer reproduces")
            return existing
        samples, inventory = self._observation_facts(baseline)
        receipt = self._meter(usage_config)
        pairs = []
        for x, y in zip(samples[::2], samples[1::2], strict=True):
            pairs.append({"sessions": 2, "delivered_bytes": x["delivered_bytes"] + y["delivered_bytes"],
                          "observed_tokens": x["tokens"] + y["tokens"], "cases": x["observed_cases"],
                          "max_session_tokens": max(x["tokens"], y["tokens"]),
                          "proposals": x["bound_proposals"],
                          "independent_readers": 2})
        count = sum(row["cases"] for row in pairs)
        changes = sum(row["proposals"] for row in pairs)
        if count == 0:
            raise DispatchBlocked("paired observation has no usable case denominator")
        eligible = inventory["positions_eligible"]
        # A one-case pseudocount keeps a nonzero reserve even when no sampled
        # proposal appeared. This is a forecast, not a bound on future outcomes.
        possible_changes = min(eligible, (eligible * (changes + 1) + count) // (count + 1))
        per_batch = min(self.config["limits"]["cases"], *(len(x["members"]) for x in samples[::2]))
        max_bytes = self.config["limits"]["bytes"]

        def reserve(count: int) -> dict:
            sessions = 2 * ((count + per_batch - 1) // per_batch)
            return {"sessions": sessions, "bytes": sessions * max_bytes}

        preflight = read(self.root / "preflight.json")
        changed_outcomes = reserve(possible_changes)
        outcome_reserve = {
            "sessions": preflight["baseline_outcome_sessions"] + changed_outcomes["sessions"],
            "bytes": preflight["baseline_outcome_bytes"] + changed_outcomes["bytes"],
        }
        pending = {"sessions": inventory["proposal_sessions"], "bytes": inventory["proposal_bytes"]}
        measured = sum(row["observed_tokens"] for row in pairs)
        non_sample = receipt["budget"]["observed_tokens"] - measured
        if non_sample < 0:
            raise DispatchBlocked("native ledger is missing observed sample usage")
        limits = self.config["budget"]
        funding = dispatch_stop(limits["cap"]) - non_sample
        experimental = experimental_sessions(receipt["workers"])
        sessions = limits["sessions"] - (experimental - len(samples))
        facts = {
            "schema_version": 1, "samples": pairs, "outstanding": pending,
            "role_outstanding": {"proposal": pending},
            "admission_reserve": reserve(possible_changes),
            "independent_eval_reserve": outcome_reserve,
            "caps": {"total_sessions": sessions, "total_bytes": sessions * max_bytes,
                     "total_tokens": max(0, funding)},
            "role_caps": {"proposal": {"sessions": sessions, "bytes": sessions * max_bytes}},
        }
        result = self._run_forecast(facts)
        checkpoint = {"run_sha256": self.fingerprint, "sample_pins": self._sample_pins(),
                      "facts": facts, "result": result, "inventory": inventory,
                      "usage_snapshot": receipt}
        seal(self.root / "cost-checkpoint.json", checkpoint)
        return checkpoint

    def score(self, baseline: Path, labels: Path, usage_config: Path) -> dict:
        from bench.portfolio_corpus_outcomes import score_assessments

        frontier, key = self._outcome_inputs(baseline, labels)
        captures = self._captures(self._keys())
        assessments = []
        for row in frontier:
            slot = (row["role"], digest(canonical(row["request"])))
            if slot not in captures:
                raise DispatchBlocked("an outcome request remains undispatched")
            capture = captures[slot]
            assessments.append({"case_id": row["case_id"], "judge": int(row["role"][-1]),
                                "assessment": json.loads(capture.response) if capture else None,
                                "session_id": capture.session_id if capture else None})
        receipt_path = self.root / "evaluator" / "final-usage.json"
        if receipt_path.is_file():
            receipt = read(receipt_path)
        else:
            receipt = self._meter(usage_config, require_slot=False)
            seal(receipt_path, receipt)
        seal(self.root / "evaluator" / "assessments.json", assessments)
        spent = {}
        for row in (receipt["main"], *receipt["workers"]):
            spent[row["role"]] = spent.get(row["role"], 0) + row["observed_tokens"]
        limits = self.config["budget"]
        resource_compliant = (
            receipt["budget"]["observed_tokens"] <= limits["cap"]
            and experimental_sessions(receipt["workers"]) <= limits["sessions"]
            and all(spent[role] <= limits["role_caps"].get(role, -1) for role in spent)
            and all(row["observed_tokens"] <= receipt["session_caps"].get(row["session"], -1)
                    for row in (receipt["main"], *receipt["workers"]))
        )
        result = score_assessments(key, assessments, execution_complete=True, cost_compliant=resource_compliant)
        result["resource_compliant"] = resource_compliant
        seal(self.root / "evaluator" / "score.json", result)
        for name in ("published_confusion", "paired_transitions", "changed_pairs"):
            seal(self.root / "evaluator" / (name.replace("_", "-") + ".json"), result[name])
        seal_bytes(self.root / "evaluator" / "assessment-ledger.jsonl",
                   b"".join(canonical({"case_id": case, **row}) + b"\n"
                            for case, row in sorted(result["cases"].items())))
        return result

    def claim(self, key: str, usage_config: Path) -> dict:
        batch, stage = self._batch(key), self._stage(key)
        if (stage / "seal.json").is_file():
            return {"decision": "sealed_exact_request_no_dispatch", "id": key}
        if (stage / "attempt.marker").is_file():
            return {"decision": "unresolved_attempt_no_dispatch", "id": key}
        pending = [item for item in self._keys() if not (self._stage(item) / "seal.json").is_file()]
        if not pending or key != pending[0]:
            raise DispatchBlocked("claim must use the next registered pending batch")
        self._require_first_reply(key)
        checkpoint = self._checkpoint(key)
        limits = self.config["budget"]
        production = checkpoint is not None and not batch["role"].startswith("outcome/")
        receipt = self._meter(usage_config, checkpoint["estimated_outcome_tokens"] if production else 0)
        if checkpoint is None:
            self._require_preflight(receipt)
        experimental = experimental_sessions(receipt["workers"])
        if production and experimental + checkpoint["outcome_reserve_sessions"] >= limits["sessions"]:
            raise DispatchBlocked("independent evaluation session reserve would be breached")
        if receipt["budget"]["observed_tokens"] >= dispatch_stop(limits["cap"]):
            raise DispatchBlocked("observed usage exhausted the experimental dispatch window")
        request = self.root / "wires" / (key + ".json")
        request_bytes = batch["wire"].encode()
        seal_bytes(request, request_bytes)
        delivery = prepare_delivery(request_bytes, self._delivery_manifest(key).parent)
        delivery_sha256 = digest(delivery.read_bytes())
        decision = claim_attempt(stage, request_bytes, receipt, pre_dispatch=receipt | {
            "claimed_at": datetime.now(timezone.utc).isoformat(),
            "delivery_manifest_sha256": delivery_sha256,
            "delivery_mode": self.delivery_mode,
        })
        result = {"decision": decision, "role": batch["role"], "id": key}
        if decision == "dispatch_permitted_once":
            result["delivery_manifest"] = str(delivery)
            result["delivery_mode"] = self.delivery_mode
        return result

    def record(self, key: str, native_journal: Path, session: str, reply: Path) -> dict:
        batch, stage = self._batch(key), self._stage(key)
        request = self.root / "wires" / (key + ".json")
        delivery = self._delivery_manifest(key)
        try:
            held = read(stage / "pre-dispatch-usage.json")
            request_bytes = request.read_bytes()
            delivery_bytes = delivery.read_bytes()
            delivery_sha256 = digest(delivery_bytes)
        except FileNotFoundError as error:
            raise DispatchBlocked("no exact permitted dispatch for this batch") from error
        if request_bytes != batch["wire"].encode():
            raise DispatchBlocked("no exact permitted dispatch for this batch")
        if (held.get("delivery_manifest_sha256") != delivery_sha256
                or held.get("delivery_mode") != self.delivery_mode):
            raise DispatchBlocked("delivery manifest differs from the permitted dispatch")
        reply_bytes = reply.read_bytes()
        receipt = verify_receipt(native_journal.read_bytes(), session, request_bytes, reply_bytes, delivery_bytes,
                                 one_call=self.delivery_mode == "single_call_chunks",
                                 chunks_per_call=2 if self.delivery_mode == "paired_chunks" else 1)
        try:
            started = datetime.fromisoformat(receipt["session_started_at"])
            claimed = datetime.fromisoformat(held["claimed_at"])
            fresh = started >= claimed
        except (TypeError, ValueError):
            fresh = False
        if not fresh:
            raise DispatchBlocked("native session did not start after the permitted claim")
        if session in {row["session"] for row in (held["main"], *held["workers"])}:
            raise DispatchBlocked("native session was already present before this claim")
        for path in stage.parent.glob("*/usage.bin"):
            if path.parent != stage and read(path)["session_id"] == session:
                raise DispatchBlocked("isolated native session already used for another batch")
        status = seal_attempt(stage, request_bytes, reply_bytes, receipt | {"role": batch["role"]})
        items = self._parse(batch, stage)
        result = {"id": key, "status": status, "rows": len(items), "session_id": session}
        if key == self._first_proposal():
            result["first_delivery"] = self._qualify_first_reply(key, batch, items)
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("plan").add_argument("baseline", type=Path)
    preflight = sub.add_parser("preflight")
    preflight.add_argument("baseline", type=Path)
    preflight.add_argument("labels", type=Path)
    forecast = sub.add_parser("forecast")
    forecast.add_argument("baseline", type=Path)
    forecast.add_argument("usage_config", type=Path)
    outcomes = sub.add_parser("plan-outcomes")
    outcomes.add_argument("baseline", type=Path)
    outcomes.add_argument("labels", type=Path)
    assess = sub.add_parser("score")
    assess.add_argument("baseline", type=Path)
    assess.add_argument("labels", type=Path)
    assess.add_argument("usage_config", type=Path)
    claim = sub.add_parser("claim")
    claim.add_argument("batch")
    claim.add_argument("usage_config", type=Path)
    record = sub.add_parser("record")
    record.add_argument("batch")
    record.add_argument("journal", type=Path)
    record.add_argument("session")
    record.add_argument("reply", type=Path)
    args = parser.parse_args()
    run = BatchRun(args.root)
    if args.action == "plan":
        result = run.plan(args.baseline)
    elif args.action == "preflight":
        result = run.preflight(args.baseline, args.labels)
    elif args.action == "forecast":
        result = run.forecast(args.baseline, args.usage_config)
    elif args.action == "plan-outcomes":
        result = run.plan_outcomes(args.baseline, args.labels)
    elif args.action == "score":
        result = run.score(args.baseline, args.labels, args.usage_config)
    elif args.action == "claim":
        result = run.claim(args.batch, args.usage_config)
    else:
        result = run.record(args.batch, args.journal, args.session, args.reply)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
