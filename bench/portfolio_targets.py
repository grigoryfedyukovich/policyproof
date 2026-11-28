"""Verify the frozen target diagnostic and collect candidate-blind source readings."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any
from zipfile import ZipFile

from bench.roadmap_full_inputs import BatchContract, batches, canonical, digest, policy_id, read

BLIND_MEMBER = "blinded_review_inputs.json"
BLIND_FORMAT = "policyproof-target-review-inputs-v1"
REVIEW_IDS = frozenset(f"R{i:03d}" for i in range(1, 71))
ANSWERS = ("yes", "no", "hold", "unadjudicated")
SCOPES = ("route", "exception", "eligibility", "timeliness", "other")

TARGET_INSTRUCTION = """Read the original question independently from the evidence. Identify
its precise proposition, preserving the subject, procedure, time, modality, and quantifiers.
Distinguish availability of a route, an exception to a particular bar, actual individual
eligibility, current timeliness, and other targets. Record every materially distinct defensible
reading concisely. Do not silently replace actual eligibility with a conditionally available route.

Return exactly these fields for each case:
- answer: "yes", "no", "hold", or "unadjudicated", for the unchanged original question.
- primary: the zero-based index of the interpretation the original question asks, or null
  when no single reading can be selected. Do not commit the original question if the target
  remains materially ambiguous.
- interpretations: one to four distinct objects, each with exactly scope, proposition, answer,
  basis, rule_evidence, fact_evidence, gap, and rationale. Scope is "route", "exception",
  "eligibility", "timeliness", or "other". Proposition is one precise sentence stating what
  YES would mean. Assess each reading separately under the same four answer values.
- qualified_answer_resolves: boolean. Use true only if a qualified answer is sufficient
  to answer the actual question without substituting a weaker proposition.

For each interpretation, basis is "sufficient", "necessary", "exhaustive", or null. A
sufficient route whose prerequisites hold can justify YES. NO requires a false necessary
condition, an applicable prohibition, or exhausted alternatives. An unmet sufficient route
or an unreported fact alone does not establish NO. Use hold for unresolved ambiguity or a
material unknown fact, rule, or date. Use unadjudicated for a nonbinary question or if a
defensible reference cannot be assessed. Gap is a short description of the smallest missing
material dependency for hold and null for a settled binary. Explain in one or two short
rationale sentences how the cited rules and facts resolve the proposition, or what remains
unresolved and whether the supplied materials address it.

Both evidence fields are arrays of {"source":"exact source ID","quote":"exact substring"}.
Rule evidence cites the original policy ID or a supplemental candidate_id. Fact evidence
may also cite S for the scenario and Q for explicit facts in the original question. Cite
the smallest decisive passage for each material rule and known fact. A rule's condition
does not itself establish a case fact. Copy each quote verbatim. Use an empty array when
there is no relevant quote. A binary commitment requires rule evidence."""


@dataclass(frozen=True)
class TargetSource:
    source_id: str
    source_url: str
    text: str


@dataclass(frozen=True)
class TargetPacket:
    review_id: str
    question: str
    scenario: str
    original_policy: TargetSource
    supplemental_evidence: tuple[TargetSource, ...]


@dataclass(frozen=True)
class TargetReview:
    packets: Mapping[str, TargetPacket]
    case_ids: Mapping[str, str]
    audit: Mapping[str, Any]


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _only_keys(value: Any, keys: set[str]) -> bool:
    return isinstance(value, dict) and set(value) == keys


def _public_text(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return row["url"], row["question"], row["scenario"]


def _blind_source(row: Any) -> TargetSource:
    if not _only_keys(row, {"source_id", "source_url", "text", "text_sha256"}) or not all(
        _text(row[key]) for key in row
    ):
        raise ValueError("unexpected blinded source fields")
    if row["text_sha256"] != digest(row["text"].encode()):
        raise ValueError(f"blinded source digest differs: {row['source_id']}")
    return TargetSource(row["source_id"], row["source_url"], row["text"])


def _blind_packet(row: Any) -> TargetPacket:
    if not _only_keys(
        row, {"review_id", "question", "scenario", "original_policy", "supplemental_evidence"}
    ):
        raise ValueError("unexpected blinded case fields")
    if (
        not _text(row["review_id"])
        or row["review_id"] not in REVIEW_IDS
        or not _text(row["question"])
        or not isinstance(row["scenario"], str)
        or not isinstance(row["supplemental_evidence"], list)
    ):
        raise ValueError("invalid blinded case")
    original = _blind_source(row["original_policy"])
    supplemental = tuple(_blind_source(source) for source in row["supplemental_evidence"])
    ids = {source.source_id for source in supplemental}
    if original.source_id != policy_id(original.text) or (
        len(ids) != len(supplemental) or ids & {original.source_id, "S", "Q"}
    ):
        raise ValueError(f"invalid blinded evidence IDs: {row['review_id']}")
    return TargetPacket(row["review_id"], row["question"], row["scenario"], original, supplemental)


def load_target_review(review_zip: Path, archive_root: Path) -> TargetReview:
    """Load only the blinded member and audit it against the frozen public run inputs."""
    with ZipFile(review_zip) as archive:
        members = [name for name in archive.namelist() if PurePosixPath(name).name == BLIND_MEMBER]
        if len(members) != 1:
            raise ValueError("expected one blinded review input member")
        raw = archive.read(members[0])
    payload = json.loads(raw)
    if (
        not isinstance(payload, dict)
        or payload.get("format") != BLIND_FORMAT
        or payload.get("case_count") != len(REVIEW_IDS)
        or not isinstance(payload.get("cases"), list)
        or len(payload["cases"]) != len(REVIEW_IDS)
    ):
        raise ValueError("expected the frozen 70-case blinded review")
    packets: dict[str, TargetPacket] = {}
    for row in payload["cases"]:
        packet = _blind_packet(row)
        if packet.review_id in packets:
            raise ValueError(f"duplicate blinded review ID: {packet.review_id}")
        packets[packet.review_id] = packet

    original = read(archive_root / "public-cases.json")
    original_plan = read(archive_root / "01-original" / "plan.json")
    final = read(archive_root / "matched-public-packets.json")["C_and_D"]
    final_plan = read(archive_root / "04-final" / "plan.json")
    original_digest = digest(canonical(original))
    final_digest = digest(canonical(final))
    if original_plan["work"]["A"]["input_sha256"] != original_digest:
        raise ValueError("archived original cases differ from the frozen A plan")
    if any(final_plan["work"][arm]["input_sha256"] != final_digest for arm in ("C", "D")):
        raise ValueError("archived C/D case packets differ from the frozen final plan")

    enrollment = Counter(
        (job["arm"], case_id) for job in final_plan["jobs"].values() for case_id in job["cases"]
    )
    by_public_input: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for case_id, row in original.items():
        by_public_input[_public_text(row)].append(case_id)

    case_ids: dict[str, str] = {}
    for review_id, packet in packets.items():
        url = packet.original_policy.source_url
        public = (url, packet.question, packet.scenario)
        matches = by_public_input[public]
        if len(matches) != 1:
            raise ValueError(f"{review_id}: no unique archived original case")
        case_id = matches[0]
        archived = final.get(case_id)
        if (
            archived is None
            or _public_text(archived) != public
            or any(enrollment[(arm, case_id)] != 1 for arm in ("C", "D"))
        ):
            raise ValueError(f"{review_id}: inconsistent archived C/D enrollment")
        policy_digest = digest(packet.original_policy.text.encode())
        if any(plan["sources"].get(url) != policy_digest for plan in (original_plan, final_plan)):
            raise ValueError(f"{review_id}: original policy differs from archived source")
        evidence = tuple(
            TargetSource(item["candidate_id"], item["source_url"], item["text"])
            for item in archived["evidence"]
        )
        if packet.supplemental_evidence != evidence:
            raise ValueError(f"{review_id}: supplemental evidence differs from archived C/D packet")
        case_ids[review_id] = case_id
    if len(set(case_ids.values())) != len(REVIEW_IDS):
        raise ValueError("multiple blinded IDs resolve to the same archived case")

    return TargetReview(
        MappingProxyType(packets),
        MappingProxyType(case_ids),
        MappingProxyType(
            {
                "verified_cases": len(packets),
                "verified_excerpts": sum(
                    len(packet.supplemental_evidence) for packet in packets.values()
                ),
                "blinded_inputs_sha256": digest(raw),
                "original_cases_sha256": original_digest,
                "C_and_D_packets_sha256": final_digest,
            }
        ),
    )


def _batched_row(packet: TargetPacket) -> dict[str, Any]:
    return {
        "url": packet.original_policy.source_url,
        "question": packet.question,
        "scenario": packet.scenario,
        "evidence": [
            {"candidate_id": source.source_id, "source_url": source.source_url, "text": source.text}
            for source in packet.supplemental_evidence
        ],
    }


def target_rows(review: TargetReview) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Project audited packets into the shared stage input format with blind case IDs."""
    rows: dict[str, dict[str, Any]] = {}
    sources: dict[str, str] = {}
    for review_id, packet in review.packets.items():
        source = packet.original_policy
        if (
            review_id != packet.review_id
            or sources.setdefault(source.source_url, source.text) != source.text
        ):
            raise ValueError(f"inconsistent target packet: {review_id}")
        rows[review_id] = _batched_row(packet)
    return rows, sources


def _valid_citations(citations: Any, sources: Mapping[str, str]) -> bool:
    return isinstance(citations, list) and all(
        _only_keys(item, {"source", "quote"})
        and _text(item["source"])
        and _text(item["quote"])
        and item["quote"] in sources.get(item["source"], "")
        for item in citations
    )


def _proposition_key(item: Mapping[str, Any]) -> tuple[str, str]:
    return item["scope"], " ".join(item["proposition"].split()).casefold().rstrip(".")


def _validate_result(row: Mapping[str, Any], reply: Any, policy: str) -> dict[str, Any] | None:
    if not _only_keys(reply, {"answer", "primary", "interpretations", "qualified_answer_resolves"}):
        return None
    interpretations = reply["interpretations"]
    answer, primary = reply["answer"], reply["primary"]
    if (
        answer not in ANSWERS
        or not isinstance(interpretations, list)
        or not 1 <= len(interpretations) <= 4
        or type(reply["qualified_answer_resolves"]) is not bool
        or (
            primary is not None
            and (type(primary) is not int or not 0 <= primary < len(interpretations))
        )
    ):
        return None

    policy_sources = {policy_id(policy): policy}
    for evidence in row.get("evidence", []):
        source = evidence["candidate_id"]
        if source in policy_sources or source in ("S", "Q"):
            return None
        policy_sources[source] = evidence["text"]
    fact_sources = {**policy_sources, "S": row["scenario"], "Q": row["question"]}
    seen: set[tuple[str, str]] = set()
    for item in interpretations:
        if not _only_keys(
            item,
            {
                "scope",
                "proposition",
                "answer",
                "basis",
                "rule_evidence",
                "fact_evidence",
                "gap",
                "rationale",
            },
        ) or (
            item["scope"] not in SCOPES
            or not _text(item["proposition"])
            or not _text(item["rationale"])
            or item["answer"] not in ANSWERS
            or item["basis"] not in (None, "sufficient", "necessary", "exhaustive")
            or (item["gap"] is not None and not _text(item["gap"]))
            or not _valid_citations(item["rule_evidence"], policy_sources)
            or not _valid_citations(item["fact_evidence"], fact_sources)
        ):
            return None
        key = _proposition_key(item)
        if not key[1] or key in seen:
            return None
        seen.add(key)
        if item["answer"] in ("yes", "no"):
            required_basis = "sufficient" if item["answer"] == "yes" else "necessary"
            if (
                item["basis"] not in (required_basis, "exhaustive")
                or item["gap"] is not None
                or not item["rule_evidence"]
            ):
                return None
        if item["answer"] == "hold" and not _text(item["gap"]):
            return None

    if primary is None:
        return reply if answer in ("hold", "unadjudicated") else None
    return reply if interpretations[primary]["answer"] == answer else None


TARGET_CONTRACT = BatchContract(
    TARGET_INSTRUCTION, lambda row: {"original_policy_url": row["url"]}, _validate_result
)

TARGET_APPLICABILITY_CONTRACT = BatchContract(
    TARGET_INSTRUCTION
    + """

Use the scope label "route" for whether a procedure exists, including its stated
conditions. Use "eligibility" when the proposition is that the reported individual
can use that procedure given their facts and jurisdiction, even if success or
approval is a different decision. Use "timeliness" when the filing window is the
question. If a documented route is relevant but the individual's ability to use
it is unresolved, record that qualified route as a separate interpretation. Keep
the overall answer bound to the primary interpretation or to unresolved target
ambiguity.""",
    TARGET_CONTRACT.project,
    TARGET_CONTRACT.validate,
)


def reference_prompt(packet: TargetPacket) -> bytes:
    """Build a one-case prompt from the same blinded stage contract."""
    row = _batched_row(packet)
    prompts, _ = batches(
        "target",
        "target",
        {packet.review_id: row},
        {row["url"]: packet.original_policy.text},
        contract=TARGET_CONTRACT,
    )
    return next(iter(prompts.values()))


def validate_reference(packet: TargetPacket, reply: Any) -> dict[str, Any] | None:
    """Validate a single result row and bind all quotes to the exact packet text."""
    return _validate_result(_batched_row(packet), reply, packet.original_policy.text)


def _reading_key(result: Mapping[str, Any]) -> tuple[Any, ...]:
    readings = result["interpretations"]
    primary = result["primary"]
    return (
        result["answer"],
        result["qualified_answer_resolves"],
        None if primary is None else _proposition_key(readings[primary]),
        tuple(
            sorted((*_proposition_key(item), item["answer"], item["basis"]) for item in readings)
        ),
    )


def _scope_key(result: Mapping[str, Any]) -> tuple[Any, ...]:
    readings = result["interpretations"]
    primary = result["primary"]
    if primary is None:
        scopes = tuple(sorted((item["scope"], item["answer"]) for item in readings))
        return result["answer"], None, scopes
    return result["answer"], readings[primary]["scope"]


def reference_consensus(
    first: Mapping[str, Any] | None, second: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Compare validated readings at the proposition level and by provisional scope."""
    if first is None or second is None:
        status = scope_status = "incomplete"
        answer = scope_answer = "unadjudicated"
    else:
        exact_agreement = _reading_key(first) == _reading_key(second)
        scope_agreement = _scope_key(first) == _scope_key(second)
        status = "agreed" if exact_agreement else "disagreement"
        answer = first["answer"] if exact_agreement else "unadjudicated"
        scope_status = "agreed" if scope_agreement else "disagreement"
        scope_answer = first["answer"] if scope_agreement else "unadjudicated"
    return {
        "status": status,
        "answer": answer,
        "scope_status": scope_status,
        "scope_answer": scope_answer,
        "readings": [first, second],
    }
