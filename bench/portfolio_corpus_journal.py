"""Immutable local batch claims and exact native Luna receipts."""

from __future__ import annotations

import fcntl
import json
import os
import re
from collections import Counter
from pathlib import Path

from bench.roadmap_full_inputs import canonical, digest, read, seal_bytes


class DispatchBlocked(RuntimeError):
    """A required request was blocked by budget, access or integrity."""


CHUNK_BYTES = 8192
DELIVERY_SCHEMA = "policyproof-exact-chunks-v1"
REPLY_FOOTER = "\n\n**Next step** test."
_FRAME = re.compile(r"Script completed\nWall time [0-9]+(?:\.[0-9]+)? seconds\nOutput:\n")
_TRUNCATION_HEADER = re.compile(rb"Warning: truncated output \(original token count: [0-9]+\)\nTotal output lines: [0-9]+\n\n")
_TRUNCATION_MARKER = re.compile(rb"\xe2\x80\xa6[0-9]+ tokens truncated\xe2\x80\xa6")
_SUMMARY_ACK = b'{"content":[{"type":"text","text":"Running summary updated."}],"isError":false}'
# Exact descriptor returned by the desktop running-summary tool discovery.
_SUMMARY_DESCRIPTOR_SHA256 = "64e85fe65ee254bb1b1789b88ea95014de4dca13aa9b0784f2780d17ad8dd449"


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _persist(path: Path, value: bytes) -> None:
    seal_bytes(path, value)
    with path.open("rb") as file:
        os.fsync(file.fileno())
    _sync_directory(path.parent)


def prepare_delivery(request: bytes, directory: Path) -> Path:
    if not directory.is_absolute() or not request:
        raise DispatchBlocked("delivery needs an absolute directory and a nonempty request")
    request.decode("utf-8")
    chunks = []
    for chunk in delivery_chunks(request):
        path = directory / f"{len(chunks):03}.txt"
        _persist(path, chunk)
        chunks.append({"path": str(path), "bytes": len(chunk), "sha256": digest(chunk)})
    path = directory / "manifest.json"
    manifest = {"schema": DELIVERY_SCHEMA, "request_sha256": digest(request),
                "request_bytes": len(request), "chunks": chunks}
    _persist(path, json.dumps(manifest, ensure_ascii=False, indent=2).encode())
    return path


def delivery_chunks(request: bytes):
    start = 0
    while start < len(request):
        end = min(start + CHUNK_BYTES, len(request))
        while end < len(request) and request[end] & 0xC0 == 0x80:
            end -= 1
        yield request[start:end]
        start = end


def _chunks(request: bytes, encoded: bytes) -> list[dict]:
    try:
        manifest = json.loads(encoded)
    except (UnicodeError, ValueError) as error:
        raise DispatchBlocked("invalid delivery manifest") from error
    if (not isinstance(manifest, dict) or set(manifest) != {"schema", "request_sha256", "request_bytes", "chunks"}
            or manifest["schema"] != DELIVERY_SCHEMA or manifest["request_sha256"] != digest(request)
            or type(manifest["request_bytes"]) is not int or manifest["request_bytes"] != len(request)
            or not isinstance(manifest["chunks"], list) or not manifest["chunks"]):
        raise DispatchBlocked("delivery manifest does not match pinned request")
    chunks = manifest["chunks"]
    for chunk in chunks:
        if (not isinstance(chunk, dict) or set(chunk) != {"path", "bytes", "sha256"}
                or not isinstance(chunk["path"], str) or not Path(chunk["path"]).is_absolute()
                or type(chunk["bytes"]) is not int or not 0 < chunk["bytes"] <= CHUNK_BYTES
                or not isinstance(chunk["sha256"], str) or not re.fullmatch("[0-9a-f]{64}", chunk["sha256"])):
            raise DispatchBlocked("delivery manifest contains invalid chunk metadata")
    if sum(chunk["bytes"] for chunk in chunks) != len(request):
        raise DispatchBlocked("delivery manifest chunk lengths do not cover request")
    return chunks


def _journal_rows(journal: bytes):
    for index, line in enumerate(journal.removesuffix(b"\n").split(b"\n"), 1):
        try:
            row = json.loads(line)
        except (ValueError, UnicodeError) as error:
            raise DispatchBlocked(f"invalid native journal row {index}") from error
        if not isinstance(row, dict) or not isinstance(row.get("payload"), dict):
            raise DispatchBlocked(f"invalid native journal row {index}")
        yield row


def _tool_bodies(parts: object) -> list[bytes]:
    if (not isinstance(parts, list) or not parts
            or any(not isinstance(part, dict) or part.get("type") != "input_text"
                   or not isinstance(part.get("text"), str) for part in parts)):
        raise DispatchBlocked("delivery must have one model-visible body per expected chunk")
    if not _FRAME.fullmatch(parts[0]["text"]):
        raise DispatchBlocked("unrecognized tool output frame")
    return [part["text"].encode() for part in parts[1:]]


def _summary_preamble(bodies: list[bytes]) -> str | None:
    if len(bodies) != 1:
        return None
    (body,) = bodies
    if body == _SUMMARY_ACK:
        return "acknowledgment"
    try:
        descriptor = json.loads(body)
    except (ValueError, UnicodeError):
        return None
    if isinstance(descriptor, list) and len(descriptor) == 1:
        (descriptor,) = descriptor
    if isinstance(descriptor, dict) and set(descriptor) == {"name", "description"} and all(
        isinstance(value, str) for value in descriptor.values()
    ) and digest(canonical(descriptor)) == _SUMMARY_DESCRIPTOR_SHA256:
        return "descriptor"
    return None


def _visible_chunks(bodies: list[bytes], lengths: list[int], *, allow_joined: bool, first: bool) -> list[bytes]:
    if not allow_joined:
        if len(bodies) != len(lengths):
            raise DispatchBlocked("delivery must have one model-visible body per expected chunk")
        return bodies
    if first and bodies[:1] == [_SUMMARY_ACK]:
        bodies = bodies[1:]
    joined = b"".join(bodies)
    if len(joined) != sum(lengths):
        if _TRUNCATION_HEADER.match(joined) and _TRUNCATION_MARKER.search(joined):
            raise DispatchBlocked("model-visible output was truncated by the tool output limit")
        raise DispatchBlocked("model-visible output length does not match the delivery group")
    chunks, start = [], 0
    for length in lengths:
        chunks.append(joined[start:start + length])
        start += length
    return chunks


def verify_receipt(journal: bytes, session: str, request: bytes, reply: bytes, manifest: bytes,
                   *, one_call: bool = False, chunks_per_call: int = 1, allow_joined: bool = False) -> dict:
    if type(chunks_per_call) is not int or not 1 <= chunks_per_call <= 4:
        raise DispatchBlocked("invalid registered delivery group size")
    expected = _chunks(request, manifest)
    rows = list(_journal_rows(journal))
    meta = [row for row in rows if row.get("type") == "session_meta"]
    if len(meta) != 1 or meta[0]["payload"].get("id") != session:
        raise DispatchBlocked("native session identity mismatch")
    contexts = [row["payload"].get("model") for row in rows if row.get("type") == "turn_context"]
    if contexts != ["gpt-6-luna"]:
        raise DispatchBlocked("journal must identify exactly one gpt-6-luna turn")
    pending = final = meter = None
    delivered = []
    seen_calls = set()
    preambles = set()
    complete = False
    for row in rows:
        payload = row["payload"]
        kind = payload.get("type")
        if row.get("type") == "response_item":
            if kind in ("custom_tool_call", "function_call"):
                call = payload.get("call_id")
                if (kind != "custom_tool_call" or payload.get("name") != "exec" or pending is not None
                        or final is not None or complete or not isinstance(call, str) or not call or call in seen_calls):
                    raise DispatchBlocked("manifest delivery requires sequential native exec calls with unique IDs")
                pending = call
                seen_calls.add(call)
            elif kind in ("custom_tool_call_output", "function_call_output"):
                if kind != "custom_tool_call_output" or pending is None or payload.get("call_id") != pending:
                    raise DispatchBlocked("native tool output does not match preceding call")
                if len(delivered) >= len(expected):
                    raise DispatchBlocked("delivery call count does not match manifest chunks")
                bodies = _tool_bodies(payload.get("output"))
                if allow_joined and not delivered and (preamble := _summary_preamble(bodies)):
                    if preamble in preambles:
                        raise DispatchBlocked("duplicate delivery preamble")
                    preambles.add(preamble)
                    pending = None
                    continue
                count = len(expected) if one_call else min(chunks_per_call, len(expected) - len(delivered))
                group = expected[len(delivered):len(delivered) + count]
                for chunk in _visible_chunks(bodies, [entry["bytes"] for entry in group], allow_joined=allow_joined,
                                             first=not delivered and "acknowledgment" not in preambles):
                    entry = expected[len(delivered)]
                    if len(chunk) != entry["bytes"] or digest(chunk) != entry["sha256"]:
                        raise DispatchBlocked("model-visible chunk does not match delivery manifest")
                    delivered.append(chunk)
                pending = None
            elif payload.get("role") == "assistant" and payload.get("phase") == "final_answer":
                parts = payload.get("content")
                if (final is not None or complete or pending is not None or len(delivered) != len(expected)
                        or not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict)
                        or not isinstance(parts[0].get("text"), str)):
                    raise DispatchBlocked("final reply is incomplete, ambiguous, or precedes delivery")
                final = parts[0]["text"].removesuffix(REPLY_FOOTER)
        elif row.get("type") == "event_msg":
            if kind == "task_complete":
                complete = True
            elif kind == "token_count" and final is not None and not complete:
                usage = ((payload.get("info") or {}).get("total_token_usage") or {})
                count = usage.get("total_tokens")
                if type(count) is int and count > 0:
                    meter = count
    if b"".join(delivered) != request:
        raise DispatchBlocked("delivered prompt bytes do not match the pinned request")
    if final is None or not complete or meter is None:
        raise DispatchBlocked("native first reply, completion or post-reply token meter is missing")
    if final.encode() != reply:
        raise DispatchBlocked("raw reply file does not match the first final-answer bytes")
    return {"schema": "portfolio-native-receipt-v1", "session_id": session,
            "session_started_at": meta[0].get("timestamp"), "model": contexts[0],
            "request_sha256": digest(request), "delivered_sha256": digest(request),
            "delivered_bytes": len(request), "first_reply_utf8": final, "reply_sha256": digest(reply),
            "reply_bytes": len(reply), "observed_tokens": meter, "delivery_manifest_sha256": digest(manifest)}


def validate_ledger(ledger: dict) -> None:
    if ledger.get("validated") is not True or ledger.get("status") != "active":
        raise DispatchBlocked("ledger must be validated and active")
    workers = ledger["workers"]
    if Counter(w["name"] for w in workers) != Counter(ledger["registered_workers"]):
        raise DispatchBlocked("ledger must cover every registered worker exactly once")
    names, sessions, roles = set(), set(), Counter()
    for w in (ledger["main"], *workers):
        tokens = w["observed_tokens"]
        if (not w["name"] or not w["role"] or not w["session"] or w["status"] != "observed"
                or w["name"] in names or w["session"] in sessions or type(tokens) is not int or tokens < 0):
            raise DispatchBlocked("every main/worker must have unique identity and observed usage")
        names.add(w["name"])
        sessions.add(w["session"])
        roles[w["role"]] += tokens
        if tokens > ledger["session_caps"].get(w["session"], -1):
            raise DispatchBlocked(f"session cap missing or exceeded: {w['session']}")
    for role, tokens in roles.items():
        if tokens > ledger["role_caps"].get(role, -1):
            raise DispatchBlocked(f"role cap missing or exceeded: {role}")
    budget = ledger["budget"]
    if sum(roles.values()) != budget["observed_tokens"]:
        raise DispatchBlocked("ledger aggregate does not match main plus workers")
    if budget["next_dispatch_tokens"] <= 0 or budget["observed_tokens"] + budget["next_dispatch_tokens"] > budget["cap_tokens"]:
        raise DispatchBlocked("insufficient remaining budget for declared dispatch reservation")


def claim_attempt(stage: Path, request: bytes, ledger: dict, *, pre_dispatch: dict | None = None) -> str:
    stage = stage.resolve()
    claim_path, marker = stage / "claim.json", stage / "attempt.marker"
    pin = {"request_sha256": digest(request)}
    if claim_path.exists():
        if read(claim_path) != pin:
            raise DispatchBlocked("stage already claimed for a different request")
        if (stage / "seal.json").exists():
            return "sealed_exact_request_no_dispatch"
        if marker.exists():
            return "unresolved_attempt_no_dispatch"
        raise DispatchBlocked("claim record exists without attempt marker")
    validate_ledger(ledger)
    stage.mkdir(parents=True, exist_ok=True)
    lock = stage.parent / ".active-dispatch.lock"
    try:
        with lock.open("xb") as file:
            file.write(os.fsencode(stage))
            file.flush()
            os.fsync(file.fileno())
    except FileExistsError as error:
        raise DispatchBlocked("another unresolved dispatch holds the run lock") from error
    _sync_directory(stage.parent)
    _persist(claim_path, canonical(pin))
    if pre_dispatch is not None:
        _persist(stage / "pre-dispatch-usage.json", canonical(pre_dispatch))
    _persist(marker, b"attempt claimed\n")
    return "dispatch_permitted_once"


def seal_attempt(stage: Path, request: bytes, reply: bytes, usage: dict) -> str:
    stage = stage.resolve()
    usage_bytes = canonical(usage)
    pin = {"request_sha256": digest(request), "reply_sha256": digest(reply), "usage_sha256": digest(usage_bytes)}
    path = stage / "seal.json"
    try:
        marker = (stage / "attempt.marker").open("rb")
    except FileNotFoundError as error:
        raise DispatchBlocked("no attempt marker") from error
    with marker:
        fcntl.flock(marker, fcntl.LOCK_EX)
        if read(stage / "claim.json") != {"request_sha256": pin["request_sha256"]}:
            raise DispatchBlocked("request does not match claim")
        status = "exact_seal_resume" if path.exists() else "sealed"
        if path.exists() and read(path) != pin:
            raise DispatchBlocked("conflicting seal already exists")
        for name, data in (("request.bin", request), ("reply.bin", reply), ("usage.bin", usage_bytes)):
            _persist(stage / name, data)
        _persist(path, canonical(pin))
        lock = stage.parent / ".active-dispatch.lock"
        if lock.exists() and lock.read_bytes() == os.fsencode(stage):
            lock.unlink()
            _sync_directory(stage.parent)
    return status


def parse_batch(expected: list[str], envelope: object) -> dict:
    if not isinstance(envelope, dict) or set(envelope) != {"rows"} or not isinstance(envelope["rows"], list):
        return {"cases": [{"id": key, "status": "invalid_batch"} for key in expected], "quarantined": []}
    by_id = {}
    malformed = []
    for row in envelope["rows"]:
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            by_id.setdefault(row["id"], []).append(row)
        else:
            malformed.append(row)
    cases = []
    for key in expected:
        rows = by_id.pop(key, [])
        status = {0: "missing", 1: "present"}.get(len(rows), "ambiguous_duplicate")
        cases.append({"id": key, "status": status, "row": rows[0] if len(rows) == 1 else None,
                      "rows": rows if len(rows) > 1 else []})
    quarantine = [{"id": key, "status": "unknown_id", "rows": rows} for key, rows in sorted(by_id.items())]
    if malformed:
        quarantine.append({"id": None, "status": "malformed_row", "rows": malformed})
    return {"cases": cases, "quarantined": quarantine}
