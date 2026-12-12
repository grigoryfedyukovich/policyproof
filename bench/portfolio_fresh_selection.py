"""Collect and select direct and compact first replies for paired replay."""

import json
from collections.abc import Mapping

from bench.portfolio_aggregate import Candidate, choose
from bench.portfolio_case_records import (
    INSTRUCTION,
    PACKED_INSTRUCTION,
    parse_records,
    replay_legacy_records,
)
from bench.portfolio_compact import parse_reply
from bench.portfolio_direct_contract import bind_route_finding, unpack
from bench.portfolio_finding_structure import STAGE_TRANSITION
from bench.roadmap_full_inputs import canonical, validate

ORDERS = {
    "direct_only": ("direct",),
    "compact_only": ("compact",),
    "direct_failure_only": ("direct", "compact"),
    "compact_failure_only": ("compact", "direct"),
    "direct_then_compact": ("direct", "compact"),
    "compact_then_direct": ("compact", "direct"),
}
PROTECTED = frozenset({"direct_failure_only", "compact_failure_only"})


def select(surfaces: Mapping[str, dict | None]) -> dict:
    choices = {
        lane: Candidate("completed", surface["answer"], surface) if surface else Candidate("failed", "failure")
        for lane, surface in surfaces.items()
    }
    arms = {}
    for arm, order in ORDERS.items():
        answer, lane = choose(choices, order, failure_only=arm in PROTECTED)
        arms[arm] = {"answer": answer, "lane": lane, "surface": surfaces.get(lane)}
    return arms


def _unwrap_compact(identity: str, response: dict) -> dict | None:
    """Accept one literal inner response only when both IDs agree."""
    rows = response.get("rows")
    if set(response) == {"rows"} and isinstance(rows, list) and len(rows) == 1:
        row = rows[0]
        if (isinstance(row, dict) and set(row) == {"id", "response"}
                and row["id"] == identity and isinstance(row["response"], dict)):
            return row["response"]
    return None


def collect_batch(lane: str, members: list[str] | dict, request: bytes,
                  reply: bytes | None, *, legacy: bool = False, rebind_citations: bool = True,
                  rebind_primary_id: bool = False, allow_inline_reply_footer: bool = False) -> dict:
    """Validate independent frames through the original lane contracts."""
    if lane not in {"direct", "compact"}:
        raise ValueError(f"unsupported first-reply lane {lane!r}")
    direct = lane == "direct"
    packed_direct = unpack(request) if direct and not legacy else None
    if packed_direct is not None and (not isinstance(members, dict) or packed_direct.keys() != members.keys()):
        raise ValueError("packed direct memberships must cover the exact request IDs")
    packets = json.loads(request.split(b"\n\nINPUT:\n", 1)[1]) if direct and packed_direct is None else None
    recover_wrapper = (not direct and not legacy and request.startswith(INSTRUCTION)
                       and json.loads(request.removeprefix(INSTRUCTION))["instruction"] == PACKED_INSTRUCTION)
    if reply is None:
        parsed = {"cases": [{"id": cid, "status": "capture_failed", "row": None} for cid in members],
                  "quarantined": []}
    elif legacy:
        parsed = replay_legacy_records(members, reply, direct=direct)
    else:
        parsed = parse_records(members, reply, allow_inline_reply_footer=allow_inline_reply_footer)
    cases = {}
    for item in parsed["cases"]:
        identity, status = item["id"], item["status"]
        raw = item["row"]["response"] if status == "present" else None
        wrapped = False
        route_status = None
        if direct:
            if packed_direct is None:
                case_ids = (identity,)
                packet = packets["cases"][identity]
                source = packets["documents"][packet["policy"]]
            else:
                case_ids = members[identity]
                packet = packed_direct[identity]
                source = packet["policy"]
            with_route_status = raw is not None and packet.get("with_route_status", False)
            route = None
            if with_route_status:
                finding = raw.get("route_finding")
                if "route_finding" not in raw:
                    route_status = "omitted"
                elif finding is None:
                    route_status = "empty"
                else:
                    structured = packet.get("with_structured_findings", False)
                    route = bind_route_finding(
                        packet, finding, subject_required=packet.get("with_rule_applicability", False),
                        structured_allowed=bool(structured), transition_required=structured == STAGE_TRANSITION,
                    )
                    route_status = "bound" if route is not None else "invalid"
                raw = {key: value for key, value in raw.items() if key != "route_finding"}
            surface = validate("direct", packet, raw, source, rebind_citations=rebind_citations and not legacy,
                               rebind_primary_id=rebind_primary_id and not legacy)
            if surface is not None:
                surface.pop("grounded", None)
                if with_route_status:
                    surface["route_finding"] = route
        else:
            case_ids = members[identity]
            if recover_wrapper and raw is not None and (inner := _unwrap_compact(identity, raw)) is not None:
                raw, wrapped = inner, True
            candidate = parse_reply(canonical(raw)) if raw is not None else None
            surface = candidate.model_dump() if candidate else None
        result = {"surface": surface, "status": ("valid" if surface else "schema_invalid")
                  if status == "present" else status}
        if direct and surface is not None and surface["evidence"] != raw["evidence"]:
            if surface["evidence"]["source"] != raw["evidence"]["source"]:
                result["citation_rebind"] = {"method": "unique_primary_source", "submitted_source": raw["evidence"]["source"]}
            else:
                result["citation_rebind"] = {"method": "whitespace_only", "submitted_quote": raw["evidence"]["quote"]}
        if surface is not None and item["row"].get("framing_repair"):
            result["framing_repair"] = item["row"]["framing_repair"]
        if wrapped and surface is not None:
            result["encoding"] = "redundant_envelope"
        if route_status is not None:
            result["route_finding_status"] = route_status
        for cid in case_ids:
            cases[cid] = result.copy()
    return {"cases": cases, "quarantined": parsed["quarantined"]}
