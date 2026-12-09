"""Ask once about a pivotal reported fact in a bound portfolio abstention."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from pydantic import ValidationError

from bench.portfolio_runtime import Binding, Packet, evaluate
from bench.roadmap_full_inputs import canonical, digest

FactReply = Literal["yes", "no", "unknown"]


def _complete(packet: Packet, raw: dict, binding: Binding, condition: str, reply: str) -> dict:
    # The caller reports the truth value of this exact proposition. Preserve the
    # original policy, question, and facts, and record the added answer explicitly.
    quote = f"Clarification answer: {reply}."
    scenario = f"{packet.scenario}\n\nClarified statement: {condition}\n{quote}"
    completed = binding.model_dump()
    for ground in completed["grounds"]:
        for fact in ground["facts"].values():
            if fact["status"] == "unknown":
                fact.update(status="true" if reply == "yes" else "false", source="S", quote=quote)
    checked = evaluate(packet.model_copy(update={"scenario": scenario}), [raw | {"binding": completed}],
                       current_contract=True)
    if checked["verification"] != "supported_under_bindings":
        return {"answer": "abstain", "rationale": "The reported clarification leaves the original question unresolved.",
                "status": "unresolved"}
    return {"answer": checked["answer"], "rationale": checked["rationale"], "status": "supported_under_bindings"}


def prepare(packet: Packet, replies: list[dict]) -> dict | None:
    """Offer one exact, case-bound question if its answer can change the checked decision."""
    if len(replies) != 1 or replies[0].get("answer") != "abstain":
        return None
    raw = replies[0]
    try:
        binding = Binding.model_validate(raw.get("binding"))
    except ValidationError:
        return None
    if binding.obligation != "missing_fact":
        return None
    original = evaluate(packet, replies, current_contract=True)
    if original["verification"] != "material_unknown" or any(
        row["status"] not in {"material_unknown", "defeated_ground"} for row in original["trace"]
    ):
        return None
    unknown = {fact.condition for ground in binding.grounds for fact in ground.facts.values()
               if fact.status == "unknown"}
    if len(unknown) != 1:
        return None
    condition, = unknown
    if (not condition.isprintable() or not condition.strip() or condition != condition.strip()
            or len(condition) > 200 or "?" in condition):
        return None
    key = " ".join(condition.casefold().split())
    if any(fact.status != "unknown" and " ".join(fact.condition.casefold().split()) == key
           for ground in binding.grounds for fact in ground.facts.values()):
        return None
    outcomes = {reply: _complete(packet, raw, binding, condition, reply)["answer"] for reply in ("yes", "no")}
    if outcomes["yes"] == outcomes["no"]:
        return None
    return {"status": "clarification_required", "question": f"Is this statement true? “{condition}”",
            "condition": condition, "case_sha256": digest(canonical(packet.model_dump())),
            "reply_sha256": digest(canonical(raw))}


def resolve(packet: Packet, replies: list[dict], clarification: Mapping[str, object], reply: FactReply) -> dict:
    """Apply an explicitly reported yes/no to the exact offered proposition."""
    expected = prepare(packet, replies)
    if expected is None or clarification != expected:
        raise ValueError("clarification does not bind the original case and reply")
    if reply not in ("yes", "no", "unknown"):
        raise ValueError("expected yes, no, or unknown")
    raw = replies[0]
    if reply == "unknown":
        return {"answer": "abstain", "rationale": raw["rationale"], "status": "unresolved"}
    return _complete(packet, raw, Binding.model_validate(raw["binding"]), expected["condition"], reply)
