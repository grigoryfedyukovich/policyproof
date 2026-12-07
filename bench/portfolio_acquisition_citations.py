"""Record and audit opt-in citation references for archive acquisition."""

import argparse
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from bench.answer_specific_policy_qa_v1 import _strict
from bench.portfolio_citation_check import capture_citations, check_citations
from bench.roadmap_full_inputs import canonical, digest, load_corpus, seal

SCHEMA = "policyproof.acquisition-citation-receipts.v1"
AUDIT_SCHEMA = "policyproof.acquisition-citation-audit.v1"


def _citation_inputs(packet, sources):
    return {"question": packet["question"], "scenario": packet["scenario"],
            "policy": sources[packet["url"]], "supplemental_evidence": packet["evidence"]}


def _selection(candidate):
    return {"source": candidate["candidate_id"], "source_start": candidate["start"],
            "source_end": candidate["end"]}


def _source_issue(candidate, sources, source_pins):
    start, end = candidate.get("start"), candidate.get("end")
    if start is None or end is None:
        return "source_offsets_unavailable"
    url = candidate["source_url"]
    document = sources.get(url)
    if document is not None and url not in source_pins:
        source_pins[url] = digest(document.encode())
    if (document is None or source_pins[url] != candidate["source_sha256"]
            or type(start) is not int or type(end) is not int
            or not 0 <= start < end <= len(document)
            or document[start:end] != candidate["text"]):
        return "source_excerpt_mismatch"
    return None


def write_acquisition_citations(path: Path, sources: Mapping[str, str], views) -> dict:
    """Seal one citation outcome per selected excerpt, keyed to its exact packet."""
    source_pins = {}
    arms = {}
    for arm, packets in views.items():
        arms[arm] = {}
        for cid, packet in packets.items():
            inputs = _citation_inputs(packet, sources)
            selections, pending, rows = [], [], []
            for index, candidate in enumerate(packet["evidence"]):
                reason = _source_issue(candidate, sources, source_pins)
                if reason is None:
                    selections.append(_selection(candidate))
                    pending.append(index)
                rows.append({"candidate_id": candidate["candidate_id"], "status": "rejected", "reason": reason})
            if selections:
                captured = capture_citations(inputs, selections)["results"]
                for index, receipt in zip(pending, captured, strict=True):
                    row = rows[index]
                    row["status"] = receipt["status"]
                    if receipt["status"] == "captured":
                        row.pop("reason")
                        row["reference"] = receipt["reference"]
                    else:
                        row["reason"] = receipt["reason"]
            arms[arm][cid] = {"packet_sha256": digest(canonical(packet)),
                              "citation_input_sha256": digest(canonical(inputs)), "citations": rows}
    result = {"schema": SCHEMA, "arms": arms}
    seal(path, result)
    return result


def _audit_packet(receipt, packet, sources, source_pins, identity):
    inputs = _citation_inputs(packet, sources)
    if (not isinstance(receipt, dict)
            or set(receipt) != {"packet_sha256", "citation_input_sha256", "citations"}
            or receipt["packet_sha256"] != digest(canonical(packet))
            or receipt["citation_input_sha256"] != digest(canonical(inputs))):
        raise ValueError(f"{identity}: receipt does not match its pinned packet")
    citations, candidates = receipt["citations"], inputs["supplemental_evidence"]
    if not isinstance(citations, list) or len(citations) != len(candidates):
        raise ValueError(f"{identity}: citation and excerpt enrollment differs")

    accepted, references, counts = [], [], Counter(excerpts=len(candidates))
    for candidate, row in zip(candidates, citations, strict=True):
        cid_source = candidate["candidate_id"]
        label = f"{identity}/{cid_source}"
        if not isinstance(row, dict) or row.get("candidate_id") != cid_source:
            raise ValueError(f"{label}: receipt is out of order or names a different candidate")
        issue = _source_issue(candidate, sources, source_pins)
        if row.get("status") == "rejected":
            if issue is None:
                reproduced, = capture_citations(inputs, [_selection(candidate)])["results"]
                issue = reproduced.get("reason")
            if issue is None or row != {"candidate_id": cid_source, "status": "rejected", "reason": issue}:
                raise ValueError(f"{label}: rejection does not reproduce")
            counts["recorded_rejections"] += 1
            counts["rejected/" + issue] += 1
            continue
        if issue is not None:
            raise ValueError(f"{label}: captured citation has an invalid source excerpt")
        reference = row.get("reference")
        if (set(row) != {"candidate_id", "status", "reference"} or row["status"] != "captured"
                or not isinstance(reference, dict) or set(reference) != {"source", "quote", "occurrence"}
                or reference["source"] != cid_source or reference["quote"] != candidate["text"]
                or not reference["occurrence"]):
            raise ValueError(f"{label}: receipt does not contain the complete occurrence reference")
        accepted.append(candidate)
        references.append(reference)

    if references:
        checked = check_citations(inputs, references)["results"]
        for candidate, result in zip(accepted, checked, strict=True):
            location = result.get("location", {})
            if (result["status"] != "bound" or (location["source_start"], location["source_end"])
                    != (candidate["start"], candidate["end"])):
                raise ValueError(f"{identity}/{candidate['candidate_id']}: saved occurrence does not bind")
        counts["verified_citations"] += len(references)
    return counts


def audit_acquisition_citations(path: Path, sources: Mapping[str, str], views) -> dict:
    """Check a saved receipt and its source pins before using its citation references."""
    raw = path.read_bytes()
    receipts = _strict(raw)
    if (set(receipts) != {"schema", "arms"} or receipts["schema"] != SCHEMA
            or not isinstance(receipts["arms"], dict) or receipts["arms"].keys() != views.keys()):
        raise ValueError("unexpected acquisition receipt schema or arm enrollment")

    source_pins, summaries = {}, {}
    for arm, packets in views.items():
        recorded = receipts["arms"][arm]
        if not isinstance(recorded, dict) or recorded.keys() != packets.keys():
            raise ValueError(f"{arm}: packet enrollment differs")
        counts = Counter(packets=len(packets))
        for cid, packet in packets.items():
            counts.update(_audit_packet(recorded[cid], packet, sources, source_pins, f"{arm}/{cid}"))
        summaries[arm] = dict(counts)
    return {"schema": AUDIT_SCHEMA, "receipts_sha256": digest(raw), "arms": summaries}


def main():
    parser = argparse.ArgumentParser(description="Audit saved acquisition citation receipts.")
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--packets", required=True, type=Path, help="original matched-public-packets.json")
    parser.add_argument("--receipts", required=True, type=Path)
    parser.add_argument("--out", type=Path, help="seal the audit summary")
    args = parser.parse_args()
    try:
        _, sources, _, corpus_pins = load_corpus(args.corpus)
        raw_packets = args.packets.read_bytes()
        matched = _strict(raw_packets)
        result = audit_acquisition_citations(args.receipts, sources, {"B": matched["B"], "C": matched["C_and_D"]})
        result |= {"corpus_sha256": corpus_pins, "packets_sha256": digest(raw_packets)}
        if args.out:
            seal(args.out, result)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(canonical(result).decode())


if __name__ == "__main__":
    main()
