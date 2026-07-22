from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.skill_verification.models import SkillEvent, SkillTraceCase

GENESIS_HASH = "0" * 64


class SkillTraceIntegrityError(ValueError):
    """Raised when a synthetic or captured trace fails hash-chain validation."""


def _json_default(value: object) -> Any:
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    raise TypeError(f"unsupported canonical value: {type(value)!r}")


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        default=_json_default,
    )


def event_payload(event: SkillEvent | dict[str, Any]) -> dict[str, Any]:
    if isinstance(event, SkillEvent):
        payload = event.model_dump(mode="json")
    else:
        payload = dict(event)
    payload.pop("event_hash", None)
    return payload


def compute_event_hash(event: SkillEvent | dict[str, Any]) -> str:
    payload = event_payload(event)
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def trace_payload(trace: SkillTraceCase | dict[str, Any]) -> dict[str, Any]:
    if isinstance(trace, SkillTraceCase):
        payload = trace.model_dump(mode="json")
    else:
        payload = dict(trace)
    payload.pop("trace_content_sha256", None)
    return payload


def compute_trace_hash(trace: SkillTraceCase | dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(trace_payload(trace)).encode("utf-8")).hexdigest()


def verify_trace_integrity(trace: SkillTraceCase) -> None:
    previous = GENESIS_HASH
    for expected_sequence, event in enumerate(trace.events, start=1):
        if event.sequence != expected_sequence:
            raise SkillTraceIntegrityError("event sequence is not contiguous")
        if event.previous_event_hash != previous:
            raise SkillTraceIntegrityError("event previous hash mismatch")
        computed = compute_event_hash(event)
        if event.event_hash != computed:
            raise SkillTraceIntegrityError("event hash mismatch")
        previous = event.event_hash
    computed_trace = compute_trace_hash(trace)
    if trace.trace_content_sha256 != computed_trace:
        raise SkillTraceIntegrityError("trace content hash mismatch")
