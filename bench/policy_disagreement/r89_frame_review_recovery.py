"""Keep malformed frame JSON as an invalid slot in existing attested captures."""

from __future__ import annotations

from . import r89_frame_review as capture
from .study import digest


def decode(raw):
    operation = None
    try:
        rewritten, delimiters = capture.recover_reply(raw)
        if delimiters is None:
            rewritten, operation = capture.recover_json(rewritten)
        else:
            operation = "surplus_closing_delimiters"
        reply = capture.REPLY.validate_python(capture.parse_json(rewritten))
    except (ValueError, RecursionError) as error:
        return {"status": "invalid", "error": str(error), "recovery": operation}, None
    frame = reply.frame if isinstance(reply, capture.Reviewed) else None
    return {"status": reply.status, "recovery": operation}, frame


def reviews(root, source):
    """Retain the original binding, schema, and recovery limits for every reply."""
    record = capture.registered(root)
    if digest(source.encode()) != record["source_sha256"]:
        raise ValueError("frame capture belongs to a different source")
    seal, replies = capture.captured(root, record)
    capture.keep(root / "sealed.json", seal, save=False)
    outcomes, frames = {}, {}
    for slot in capture.REVIEWERS:
        if slot not in replies:
            outcomes[slot] = {
                "status": "missing",
                "transport": seal["native"]["slots"][slot]["status"],
            }
            continue
        outcome, frame = decode(replies[slot])
        outcomes[slot] = outcome | {"binding": seal["bindings"][slot]}
        if frame is not None:
            frames[slot] = frame
    return seal, outcomes, frames
