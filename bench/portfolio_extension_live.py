"""Connect the frozen question-bound contract to verified captures and visible output."""

from collections.abc import Callable

from bench.portfolio_corpus_checks import Capture
from bench.portfolio_extension import ExtensionPacket, collect, generation_request, p0_first
from bench.roadmap_full_inputs import canonical, digest


def collect_capture(packet: ExtensionPacket, wire: bytes, capture: Capture | None) -> dict:
    """Use the runner's documented None value for unavailable transport."""
    if capture is None:
        return {"status": "capture_failed", "surface": None}
    if not capture.session_id or capture.model != "gpt-6-luna" or capture.request_sha256 != digest(wire):
        return {"status": "capture_identity_mismatch", "surface": None}
    return collect(packet, wire, capture.response)


def visible(surface: dict | None) -> dict:
    """Render the selected response with a common shape across historical and live arms."""
    if surface is None:
        return {"answer": "failure", "rationale": "", "citations": [], "qualifications": [], "guidance": []}
    selected = surface.get("selected_response", surface) or {}
    quotes = selected.get("evidence") or []
    citations = [quotes] if isinstance(quotes, dict) else list(quotes)
    guidance = list(surface.get("qualified_or_criteria", []))
    if proposition := selected.get("proposition"):
        guidance.append({"text": proposition})
    for ground in selected.get("decisive_grounds", []):
        guidance.append({"text": ground["claim"], "evidence": ground["evidence"]})
    qualifications = list(selected.get("conditions", []))
    if gap := selected.get("gap"):
        qualifications.append(gap)
    qualifications.extend(fact["description"] for fact in selected.get("missing_facts", []))
    return {"answer": surface["answer"], "rationale": selected.get("rationale", ""),
            "citations": citations, "qualifications": list(dict.fromkeys(qualifications)), "guidance": guidance}


def run(packet: ExtensionPacket, baseline: Callable[[ExtensionPacket], dict],
        transport: Callable[[str, bytes], Capture | None]) -> dict:
    """Select once and expose exactly that answer; preserve other data for inspection."""
    incumbent = baseline(packet)
    capture = {"status": "baseline_committed", "surface": None}
    if incumbent["answer"] == "abstain":
        wire = canonical(generation_request(packet))
        capture = collect_capture(packet, wire, transport("extension", wire))
    choice = p0_first(incumbent, capture["surface"])
    return choice | {"visible": visible(choice["selected"]), "extension": capture}
