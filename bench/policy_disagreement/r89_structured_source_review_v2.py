"""Replay source review with bounded recovery of surplus closing delimiters."""

from __future__ import annotations

import argparse
from json import JSONDecodeError
from pathlib import Path

from . import r89_structured_source_review as prior
from .authoring import DECODER, MAX_REPLY_BYTES, parse_json
from .study import digest, read, write

PROTOCOL = "policyproof-r89-structured-source-review-v2"
JSON_WHITESPACE = " \t\n\r"


def recover_reply(raw):
    """Keep the first complete object only when at most two extra closers follow it."""
    if len(raw) > MAX_REPLY_BYTES:
        return raw, None
    try:
        parse_json(raw)
        return raw, None
    except JSONDecodeError:
        pass
    except (ValueError, RecursionError):
        return raw, None

    try:
        text = raw.decode("utf-8")
        started = len(text) - len(text.lstrip(JSON_WHITESPACE))
        obj, end = DECODER.raw_decode(text, started)
    except (ValueError, RecursionError):
        return raw, None
    suffix = "".join(char for char in text[end:] if char not in JSON_WHITESPACE)
    if not isinstance(obj, dict) or not 1 <= len(suffix) <= 2:
        return raw, None
    # The prior gate already records recovery for a single extra object close.
    if suffix == "}" or any(char not in "]}" for char in suffix):
        return raw, None
    return text[:end].encode("utf-8"), suffix


def admit(raw, author_packet, reviewer_replies):
    """Record recovered payloads separately and leave the original reply digests intact."""
    if reviewer_replies.keys() - set(prior.REVIEWERS):
        raise ValueError("unknown source reviewer slot")
    prepared = {}
    recovery = {}
    for slot, reply in reviewer_replies.items():
        if reply is None:
            continue
        candidate, suffix = recover_reply(reply)
        prepared[slot] = candidate
        if suffix is not None:
            recovery[slot] = {
                "operation": "surplus_closing_delimiters",
                "removed_delimiters": suffix,
                "recovered_sha256": digest(candidate),
                "original_sha256": digest(reply),
            }
    receipt = prior.admit(raw, author_packet, prepared)
    receipt["protocol"] = PROTOCOL
    for slot, details in recovery.items():
        evidence = receipt["reader_evidence"][slot]
        evidence["reply_sha256"] = details["original_sha256"]
        evidence["json_recovery"] = details["operation"]
        evidence["syntax_recovery"] = details
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("author_packet", type=Path)
    parser.add_argument("author_reply", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--capture", type=Path)
    for slot in prior.REVIEWERS:
        parser.add_argument(f"--{slot}", type=Path)
    args = parser.parse_args()
    packet = read(args.author_packet)
    paths = {slot: getattr(args, slot.replace("-", "_")) for slot in prior.REVIEWERS}
    if args.capture is not None:
        if any(paths.values()):
            parser.error("Choose a sealed capture or individual reviewer replies")
        from . import r89_source_review_capture as capture

        replies = capture.sealed_replies(args.capture, packet["source"])
    else:
        replies = {slot: path.read_bytes() for slot, path in paths.items() if path is not None}
    write(args.output, admit(args.author_reply.read_bytes(), packet, replies))


if __name__ == "__main__":
    main()
