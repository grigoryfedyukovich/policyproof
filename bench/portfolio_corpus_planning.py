"""Deterministic corpus packing and conservative cost forecasting."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from bench.portfolio_case_records import INSTRUCTION as CASE_INSTRUCTION, PACKED_INSTRUCTION
from bench.roadmap_full_inputs import canonical, digest

_INSTRUCTION = 'Resolve each request\'s $ref values from dictionaries before evaluation. Return exactly {"rows":[{"id":<row id>,"response":<object>}, ...]}; preserve each supplied row id.'
_U64 = (1 << 64) - 1


def _ref(key: str) -> dict[str, str]:
    return {"$ref": key}


def _wire(role: str, rows: list[dict[str, Any]], *, case_records: bool) -> str:
    instructions: dict[str, Any] = {}
    schemas: dict[str, Any] = {}
    policies: dict[str, Any] = {}
    wire_rows = []
    for row in rows:
        request = dict(row["request"])
        for field, dictionary, prefix in (("instruction", instructions, "i"), ("schema", schemas, "s")):
            value = request[field]
            key = prefix + digest(canonical(value))
            dictionary.setdefault(key, value)
            request[field] = _ref(key)
        inputs = request.get("inputs")
        if isinstance(inputs, dict) and isinstance(inputs.get("policy"), str):
            policy = inputs["policy"]
            key = "p" + digest(policy.encode("utf-8"))
            policies.setdefault(key, policy)
            inputs = dict(inputs)
            inputs["policy"] = _ref(key)
            request["inputs"] = inputs
        wire_rows.append({"id": row["id"], "request": request})
    body = canonical({"instruction": PACKED_INSTRUCTION if case_records else _INSTRUCTION,
                      "role": role, "instructions": instructions, "schemas": schemas,
                      "policies": policies, "rows": wire_rows})
    return ((CASE_INSTRUCTION + body) if case_records else body).decode("utf-8")


def pack(cases: Any, max_cases: int, max_bytes: int, *, case_records: bool = False) -> dict:
    """Pack unique canonical requests with a preference for policy reuse."""
    if not isinstance(max_cases, int) or isinstance(max_cases, bool) or max_cases <= 0:
        raise ValueError("max-cases and max-utf8-bytes must be positive")
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes <= 0:
        raise ValueError("max-cases and max-utf8-bytes must be positive")
    if not isinstance(cases, list):
        raise ValueError("cases must be an array")
    grouped: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"role", "case_id", "request"}:
            raise ValueError("case must contain exactly role, case_id, and request")
        role, case_id, request = case["role"], case["case_id"], case["request"]
        if not isinstance(role, str) or not role or not isinstance(case_id, str) or not case_id:
            raise ValueError("role and case_id must be non-empty")
        if not isinstance(request, dict):
            raise ValueError("request must be a JSON object")
        if "instruction" not in request or "schema" not in request:
            missing = "instruction" if "instruction" not in request else "schema"
            raise ValueError(f"request missing {missing}")
        normalized = canonical(request)
        request = json.loads(normalized)
        sha = digest(normalized)
        row = grouped[role].get(sha)
        if row:
            if canonical(row["request"]) != normalized:
                raise ValueError("request SHA-256 collision")
            if case_id not in row["cases"]:
                row["cases"].append(case_id)
                row["cases"].sort()
        else:
            grouped[role][sha] = {"id": sha, "cases": [case_id], "hash": sha, "request": request}
    batches, oversized = [], []
    for role in sorted(grouped):
        rows = [grouped[role][key] for key in sorted(grouped[role])]
        fitting = []
        for row in rows:
            if len(_wire(role, [row], case_records=case_records).encode("utf-8")) <= max_bytes:
                fitting.append(row)
            else:
                oversized.append({"role": role, "case_ids": row["cases"]})
        grouped_order = sorted(fitting, key=_policy_order)
        by_hash = _sequential_batches(role, fitting, max_cases, max_bytes, case_records=case_records)
        by_policy = _sequential_batches(role, grouped_order, max_cases, max_bytes, case_records=case_records)
        batches.extend(min((by_policy, by_hash), key=lambda items: (
            len(items), sum(len(item["wire"].encode("utf-8")) for item in items),
        )))
    return {"batches": batches, "oversized": oversized}


def _policy_order(row: dict) -> tuple[str, str]:
    inputs = row["request"].get("inputs")
    policy = inputs.get("policy") if isinstance(inputs, dict) else None
    return (digest(policy.encode("utf-8")) if isinstance(policy, str) else "", row["id"])


def _sequential_batches(role: str, rows: list[dict], max_cases: int, max_bytes: int,
                        *, case_records: bool) -> list[dict]:
    batches = []
    current = []
    for row in rows:
        candidate = current + [row]
        if len(candidate) <= max_cases and len(_wire(role, candidate, case_records=case_records).encode("utf-8")) <= max_bytes:
            current = candidate
        else:
            batches.append(_emit(role, current, case_records=case_records))
            current = [row]
    if current:
        batches.append(_emit(role, current, case_records=case_records))
    return batches


def _emit(role: str, rows: list[dict[str, Any]], *, case_records: bool) -> dict:
    members = {row["id"]: row["cases"] for row in rows}
    hashes = {row["id"]: row["hash"] for row in rows}
    return {"role": role, "case_ids": sorted(case for row in rows for case in row["cases"]),
            "wire": _wire(role, rows, case_records=case_records), "members": members, "request_sha256": hashes}


def _uint(value: Any, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= _U64:
        raise ValueError(f"{label} must be a non-negative u64")
    return value


def _shape(value: Any, fields: set[str], label: str) -> dict:
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError(f"{label} is invalid or incomplete")
    return value


def _add(a: int, b: int, label: str) -> int:
    if a + b > _U64:
        raise ValueError(f"{label} overflow")
    return a + b


def _ceil_mul_div(a: int, b: int, divisor: int, label: str) -> int:
    if divisor == 0:
        raise ValueError(f"{label} cannot be estimated with a zero denominator")
    product = a * b
    if product > _U64:
        raise ValueError(f"{label} overflow")
    return product // divisor + int(product % divisor != 0)


def forecast(payload: Any) -> dict:
    """Validate a two-sample cost forecast and return its fail-closed permit."""
    fields = {"schema_version", "samples", "outstanding", "role_outstanding", "admission_reserve",
              "independent_eval_reserve", "caps", "role_caps"}
    p = _shape(payload, fields, "forecast input")
    if _uint(p["schema_version"], "schema_version") != 1:
        raise ValueError("schema_version must be 1")
    samples = p["samples"]
    if not isinstance(samples, list) or len(samples) != 2:
        raise ValueError("exactly two paired observation samples are required")
    def work(obj: Any, label: str) -> dict:
        obj = _shape(obj, {"sessions", "bytes"}, label)
        return {k: _uint(obj[k], f"{label}.{k}") for k in ("sessions", "bytes")}
    outstanding = work(p["outstanding"], "outstanding")
    admission = work(p["admission_reserve"], "admission_reserve")
    eval_reserve = work(p["independent_eval_reserve"], "independent_eval_reserve")
    if not isinstance(p["role_caps"], dict) or not p["role_caps"] or not isinstance(p["role_outstanding"], dict):
        raise ValueError("role_caps must include at least one role")
    role_caps, role_work = {}, {}
    for role, cap in p["role_caps"].items():
        c = _shape(cap, {"sessions", "bytes"}, "role cap")
        role_caps[role] = {k: _uint(c[k], f"role cap {k}") for k in ("sessions", "bytes")}
    for role, alloc in p["role_outstanding"].items():
        if role not in role_caps:
            raise ValueError("role_outstanding contains a role without a role cap")
        role_work[role] = work(alloc, "role_outstanding")
    for role in role_caps:
        if role not in role_work:
            raise ValueError(f"unknown role allocation for {role}")
    names = ("sessions", "delivered_bytes", "observed_tokens", "max_session_tokens", "proposals", "cases", "independent_readers")
    normalized_samples = []
    for index, sample in enumerate(samples):
        s = _shape(sample, set(names), "sample")
        s = {k: _uint(s[k], f"sample {k}") for k in names}
        if s["independent_readers"] != 2:
            raise ValueError(f"sample {index + 1} must include both independent readers")
        if s["sessions"] != 2 or s["proposals"] > s["cases"]:
            raise ValueError(f"sample {index + 1} must have two sessions and valid bound proposal counts")
        if s["observed_tokens"] == 0 or s["delivered_bytes"] == 0:
            raise ValueError(f"sample {index + 1} has an insufficient meter")
        avg = _ceil_mul_div(s["observed_tokens"], 1, s["sessions"], "sample token rate")
        if s["max_session_tokens"] < avg or s["max_session_tokens"] > s["observed_tokens"]:
            raise ValueError(f"sample {index + 1} has an invalid maximum session meter")
        normalized_samples.append(s)
    sums = {k: 0 for k in ("sessions", "delivered_bytes", "observed_tokens", "proposals", "cases")}
    worst_per_session = 0
    for s in normalized_samples:
        for k in sums:
            sums[k] = _add(sums[k], s[k], f"observed {k}")
        worst_per_session = max(worst_per_session, s["max_session_tokens"])
    if sums["cases"] == 0:
        raise ValueError("paired observations contain no usable cases")
    rs = _add(_add(outstanding["sessions"], admission["sessions"], "reserved sessions"), eval_reserve["sessions"], "reserved sessions")
    rb = _add(_add(outstanding["bytes"], admission["bytes"], "reserved bytes"), eval_reserve["bytes"], "reserved bytes")
    by_bytes = max(_ceil_mul_div(s["observed_tokens"], rb, s["delivered_bytes"], "sample byte-density forecast") for s in normalized_samples)
    by_session = worst_per_session * rs
    if by_session > _U64: raise ValueError("projected tokens overflow")
    outcome_bytes = max(_ceil_mul_div(s["observed_tokens"], eval_reserve["bytes"], s["delivered_bytes"], "outcome byte-density forecast") for s in normalized_samples)
    outcome_sessions = worst_per_session * eval_reserve["sessions"]
    if outcome_sessions > _U64: raise ValueError("outcome reserve overflow")
    projected = {"sessions": _add(sums["sessions"], rs, "projected sessions"), "bytes": _add(sums["delivered_bytes"], rb, "projected bytes"),
                 "tokens": _add(sums["observed_tokens"], max(by_session, by_bytes), "projected tokens")}
    caps = _shape(p["caps"], {"total_sessions", "total_bytes", "total_tokens"}, "caps")
    caps = {k: _uint(caps[k], f"caps.{k}") for k in caps}
    for key, label in (("sessions", "sessions"), ("bytes", "bytes"), ("tokens", "tokens")):
        cap_key = "total_" + key
        if projected[key] > caps[cap_key]:
            raise ValueError(f"projected {label} {projected[key]} exceed total cap {caps[cap_key]}")
    if sum(w["sessions"] for w in role_work.values()) != outstanding["sessions"] or sum(w["bytes"] for w in role_work.values()) != outstanding["bytes"]:
        raise ValueError("role_outstanding must sum exactly to outstanding")
    projected_by_role = {}
    for role, cap in role_caps.items():
        alloc = role_work[role]
        result = {"sessions": _add(alloc["sessions"], rs - outstanding["sessions"], "role projected sessions"),
                  "bytes": _add(alloc["bytes"], rb - outstanding["bytes"], "role projected bytes")}
        if result["sessions"] > cap["sessions"] or result["bytes"] > cap["bytes"]:
            raise ValueError(f"projected work exceeds role cap for {role}")
        projected_by_role[role] = result
    return {"schema_version": 1, "status": "within_caps", "permit": True, "observation_samples": 2,
            "observed_sessions": sums["sessions"], "observed_bytes": sums["delivered_bytes"], "observed_tokens": sums["observed_tokens"],
            "observed_proposals": sums["proposals"], "observed_cases": sums["cases"], "proposal_rate_per_case": f'{sums["proposals"]}/{sums["cases"]}',
            "mandatory_outstanding": outstanding, "admission_reserve": admission, "independent_eval_reserve": eval_reserve,
            "production_reserve_sessions": admission["sessions"], "outcome_reserve_sessions": eval_reserve["sessions"],
            "estimated_outcome_tokens": max(outcome_bytes, outcome_sessions), "projected_completion": projected,
            "projected_by_role": projected_by_role, "caps": caps, "role_caps": role_caps}
