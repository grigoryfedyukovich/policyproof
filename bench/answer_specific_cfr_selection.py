"""Select bounded policy supplements from a pinned GovInfo annual CFR part."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from typing import Any, Literal
from xml.etree import ElementTree

from pydantic import Field

from bench import answer_specific_cfr_table as tables
from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_record_answer as dated
from bench.answer_specific_review import Record
from bench.answer_specific_source_audit import PublicCase, SourceReviewCapture

MAX_SUPPLEMENT_SECTIONS = 3
MAX_REVIEW_SECTIONS = 6
CfrFallbackRetrieval = Literal["question", "question_and_gap", "question_gap_and_heading"]
_RULE_MODES = {"permission", "obligation", "eligibility", "available_route", "guidance"}
CLAUSE_REVIEW_PROTOCOL = "policy-qa-cfr-clause-review-v1"
CLAUSE_REVIEW_PROMPT = """Review the original question and scenario against the baseline
policy and the candidate sections. Select at most three candidate sections that
supply rules directly material to the question. For each selection, copy one
complete operative paragraph verbatim from that section. Choose a paragraph
that establishes an applicable rule, exception or missing prerequisite. Mere
topic overlap is insufficient. Return an empty selections array if the
candidates do not help. Do not answer the question or use tools. Return the
schema-root JSON object only."""
_WORD = re.compile(r"[a-z]{3,}")
_TOKEN = re.compile(r"[a-z]+")
_FUNCTION_WORDS = frozenset({"the", "for", "may", "can", "and", "are", "does", "has", "have", "must"})
_INLINE_TEXT = {"P", "E", "PRTPAGE"}
_SECTION_TEXT = {"SECTNO", "SUBJECT", "P"}
_SECTION_METADATA = {"CITA", "PRTPAGE", "SECAUTH", "PARAUTH"}


@dataclass(frozen=True)
class CfrSection:
    locator: str
    text: str


@dataclass(frozen=True)
class CfrPart:
    title: int
    part: int
    edition_on: date
    archive_sha256: str
    sections: tuple[CfrSection, ...]

    def baseline_policy(self, locators: tuple[str, ...]) -> str:
        """Render the supplied sections from this edition, in caller order."""
        if not locators or len(set(locators)) != len(locators):
            raise ValueError("baseline section locators must be nonempty and unique")
        sections = {section.locator: section.text for section in self.sections}
        try:
            excerpts = [sections[locator] for locator in locators]
        except KeyError as error:
            raise ValueError("baseline section is unavailable in this edition") from error
        heading = f"{self.title} CFR part {self.part}, annual edition {self.edition_on}."
        return "\n\n".join([heading, *excerpts])


@dataclass(frozen=True)
class SelectedPolicy:
    public: dict[str, str]
    source_snapshot_sha256: str
    added_sections: tuple[str, ...]
    added_body_spans: tuple[tuple[int, int], ...]


def _clean_text(node: ElementTree.Element) -> str:
    return " ".join("".join(node.itertext()).split())


def read_cfr_part(
    raw: bytes,
    *,
    archive_sha256: str,
    title: int,
    volume: int,
    part: int,
    edition_on: date,
    include_simple_tables: bool = False,
    include_flush_paragraphs: bool = False,
) -> CfrPart:
    """Read prose sections from a caller-qualified, exact annual part snapshot.

    A section with multiple renditions or unsupported structure stays
    unavailable. The opt-in table path requires every table in a section to
    render, so a partial section cannot drop an operative qualification.
    """
    if io._digest(raw) != archive_sha256:
        raise ValueError("CFR archive does not match its SHA-256 pin")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as error:
        raise ValueError("invalid CFR XML") from error
    parts = root.findall("PART")
    if (
        type(edition_on) is not date
        or root.tag != "CFRGRANULE"
        or root.findtext("FDSYS/CFRTITLE") != str(title)
        or root.findtext("FDSYS/VOL") != str(volume)
        or root.findtext("FDSYS/DATE") != edition_on.isoformat()
        or len(parts) != 1
        or not re.match(rf"^PART\s+{part}(?:\s|[—–-]|$)", parts[0].findtext("HD", "").strip())
    ):
        raise ValueError("CFR archive does not match the registered part edition")
    nodes = []
    occurrences: Counter[str] = Counter()
    for node in parts[0].iter("SECTION"):
        if node.find("RESERVED") is not None:
            continue
        locator = re.fullmatch(rf"§\s*({part}\.\d+[a-z]?)", node.findtext("SECTNO", "").strip())
        if locator is None:
            raise ValueError("invalid CFR section locator")
        nodes.append((locator[1], node))
        occurrences[locator[1]] += 1
    sections = []
    text_tags = _SECTION_TEXT | {"FP"} if include_flush_paragraphs else _SECTION_TEXT
    allowed = text_tags | _SECTION_METADATA
    if include_simple_tables:
        allowed = allowed | {"GPOTABLE"}
    for section_id, node in nodes:
        if occurrences[section_id] != 1 or any(
            child.tag not in allowed for child in node
        ):
            continue
        content_tags = [child.tag for child in node if child.tag not in _SECTION_METADATA]
        if content_tags[:2] != ["SECTNO", "SUBJECT"] or any(
            tag in ("SECTNO", "SUBJECT") for tag in content_tags[2:]
        ):
            continue
        paragraphs = [child for child in node if child.tag in text_tags - {"SECTNO", "SUBJECT"}]
        if not paragraphs or any(
            child.tag not in _INLINE_TEXT for para in paragraphs for child in para.iter()
            if child is not para
        ):
            continue
        lines = []
        for child in node:
            if child.tag in text_tags:
                lines.append(_clean_text(child))
            elif child.tag == "GPOTABLE":
                rendered = tables.render_table(child)
                if rendered is None:
                    break
                lines.extend(rendered)
        else:
            sections.append(CfrSection(section_id, "\n".join(lines)))
    if not sections:
        raise ValueError("CFR archive has no supported prose sections")
    return CfrPart(title, part, edition_on, archive_sha256, tuple(sections))


def _rank_sections(
    query: str, edition: CfrPart, base_sections: tuple[str, ...], *,
    limit: int = MAX_SUPPLEMENT_SECTIONS,
) -> tuple[CfrSection, ...]:
    terms = set(_WORD.findall(query.lower()))
    counts = {section: Counter(_WORD.findall(section.text.lower())) for section in edition.sections}
    frequency = Counter(term for doc in counts.values() for term in terms & doc.keys())
    average_length = sum(doc.total() for doc in counts.values()) / len(counts)
    weights = {
        term: math.log1p((len(counts) - count + 0.5) / (count + 0.5))
        for term, count in frequency.items()
    }
    scores = []
    for section, doc in counts.items():
        if section.locator in base_sections:
            continue
        length = 1.2 * (0.25 + 0.75 * doc.total() / average_length)
        score = sum(weights[term] * doc[term] * 2.2 / (doc[term] + length)
                    for term in sorted(terms & doc.keys()))
        if score > 0:
            scores.append((score, section))
    scores.sort(key=lambda item: (-item[0], item[1].locator))
    return tuple(section for _, section in scores[:limit])


def _phrase_pairs(text: str) -> set[tuple[str, str]]:
    words = _TOKEN.findall(text.lower())
    return {
        (left, right) for left, right in pairwise(words)
        if len(left) >= 3 and len(right) >= 3
        and left not in _FUNCTION_WORDS and right not in _FUNCTION_WORDS
    }


def _heading_candidate(
    question: str, gap: str, edition: CfrPart, excluded: set[str]
) -> tuple[CfrSection, ...]:
    """Reserve one shortlist place for a new heading with two literal phrase matches."""
    phrases = _phrase_pairs(question) | _phrase_pairs(gap)
    matches = [
        (len(phrases & _phrase_pairs(section.text.split("\n", 2)[1])), section)
        for section in edition.sections if section.locator not in excluded
    ]
    strong = sorted(
        ((count, section) for count, section in matches if count >= 2),
        key=lambda item: (-item[0], item[1].locator),
    )
    return (strong[0][1],) if strong else ()


def select_cfr_supplement(
    public: PublicCase,
    edition: CfrPart,
    *,
    base_sections: tuple[str, ...],
    operative_on: date,
) -> SelectedPolicy:
    """Select exact prose from the registered edition for the unchanged question.

    This stage trusts the caller to register the right authority. An annual
    snapshot establishes the text on its edition date. Lexical rank selects
    which sections to supply. The downstream answer still needs cited support.
    """
    _check_baseline(public, edition, base_sections, operative_on)
    selected = _rank_sections(f"{public.question}\n{public.scenario}", edition, base_sections)
    return _render_supplement(public, edition, base_sections, operative_on, selected)


def _check_baseline(
    public: PublicCase, edition: CfrPart, base_sections: tuple[str, ...], operative_on: date
) -> None:
    if type(operative_on) is not date or operative_on != edition.edition_on:
        raise ValueError("CFR selection requires the registered edition date")
    if public.policy_text != edition.baseline_policy(base_sections):
        raise ValueError("baseline policy does not match the registered sections")


def _render_supplement(
    public: PublicCase,
    edition: CfrPart,
    base_sections: tuple[str, ...],
    operative_on: date,
    selected: tuple[CfrSection, ...],
) -> SelectedPolicy:
    locators = tuple(section.locator for section in selected)
    case = public.model_dump()
    spans: tuple[tuple[int, int], ...] = ()
    source_view_pin = io._digest(io._canonical(case))
    if selected:
        rules = []
        for section in selected:
            raw = section.text.encode("utf-8")
            source = dated.DatedSourceText(
                f"{edition.title} CFR {section.locator}",
                edition.edition_on, raw, io._digest(raw), ((0, len(section.text)),),
            )
            rules.append(dated.DatedPolicyText(source, edition.edition_on))
        case, source_view_pin, spans = dated._dated_policy_view(
            case, operative_on=operative_on, rules=tuple(rules)
        )
    snapshot = io._digest(io._canonical({
        "protocol": "cfr-supplement-selection-v1",
        "archive_sha256": edition.archive_sha256,
        "base_sections": base_sections,
        "added_sections": locators,
        "source_view_sha256": source_view_pin,
    }))
    return SelectedPolicy(case, snapshot, locators, spans)


class _ReviewSection(Record):
    locator: str = Field(pattern=r"^[0-9]+\.[0-9]+[a-z]?$")
    text: str = Field(min_length=1)


class _ClauseSelection(Record):
    locator: str
    paragraph: str = Field(min_length=1)


class _ClauseReview(Record):
    selections: tuple[_ClauseSelection, ...] = Field(max_length=MAX_SUPPLEMENT_SECTIONS)


def _clause_request(
    public: PublicCase, archive_sha256: str, sections: tuple[_ReviewSection, ...]
) -> dict[str, Any]:
    locators = [item.locator for item in sections]
    if not 0 < len(locators) <= MAX_REVIEW_SECTIONS or len(set(locators)) != len(locators):
        raise ValueError("clause review requires a bounded, unique, nonempty shortlist")
    if not re.fullmatch(r"[a-f0-9]{64}", archive_sha256):
        raise ValueError("clause review requires a pinned archive")
    schema = _ClauseReview.model_json_schema()
    schema["$defs"]["_ClauseSelection"]["properties"]["locator"]["enum"] = locators
    prompt = CLAUSE_REVIEW_PROMPT
    if any(f"\n{tables.TABLE_ROW_PREFIX}" in section.text for section in sections):
        prompt += "\nA complete labelled table row can serve as an operative paragraph. Copy the entire row."
    request = qa.legacy._seal({
        "protocol": CLAUSE_REVIEW_PROTOCOL,
        "stage": "cfr-clause-review",
        "public": public.model_dump(),
        "archive_sha256": archive_sha256,
        "candidates": [item.model_dump() for item in sections],
        "prompt": prompt,
        "response_schema": qa.presentation.present_schema(schema),
    })
    io.check_model_request(request)
    return request


def prepare_cfr_clause_review(
    public: PublicCase,
    edition: CfrPart,
    *,
    base_sections: tuple[str, ...],
    operative_on: date,
) -> dict[str, Any] | None:
    """Prepare a source-only review of six question-ranked sections at most."""
    _check_baseline(public, edition, base_sections, operative_on)
    sections = _rank_sections(public.question, edition, base_sections, limit=MAX_REVIEW_SECTIONS)
    if not sections:
        return None
    return _clause_request(public, edition.archive_sha256, tuple(
        _ReviewSection(locator=section.locator, text=section.text) for section in sections
    ))


def verify_clause_request(request: dict[str, Any]) -> None:
    public = PublicCase.model_validate(request["public"])
    sections = tuple(_ReviewSection.model_validate(item) for item in request["candidates"])
    if request != _clause_request(public, request["archive_sha256"], sections):
        raise ValueError("CFR clause review request changed")


def validate_clause_reply(request: dict[str, Any], raw: bytes) -> tuple[str, ...]:
    """Accept unique locators supported by literal body paragraphs."""
    verify_clause_request(request)
    review = _ClauseReview.model_validate(qa._strict(raw))
    paragraphs = {
        item["locator"]: [line for line in item["text"].split("\n")[2:]
                          if not line.startswith(tables.TABLE_TITLE_PREFIX)]
        for item in request["candidates"]
    }
    selected = set()
    for item in review.selections:
        if item.locator in selected or item.paragraph not in paragraphs.get(item.locator, ()):
            raise ValueError("selection must cite a unique candidate's exact operative paragraph")
        selected.add(item.locator)
    return tuple(locator for locator in paragraphs if locator in selected)


def apply_cfr_clause_review(
    public: PublicCase,
    edition: CfrPart,
    *,
    base_sections: tuple[str, ...],
    operative_on: date,
    request_bytes: bytes,
    reply_bytes: bytes,
    receipt: dict[str, Any],
) -> SelectedPolicy:
    """Admit qualified sections with their surrounding provisions intact."""
    request = prepare_cfr_clause_review(
        public, edition, base_sections=base_sections, operative_on=operative_on
    )
    return _admit_clause_review(public, edition, base_sections, operative_on, request,
                                SourceReviewCapture(request_bytes, reply_bytes, receipt))


def _admit_clause_review(
    public: PublicCase,
    edition: CfrPart,
    base_sections: tuple[str, ...],
    operative_on: date,
    request: dict[str, Any] | None,
    capture: SourceReviewCapture,
) -> SelectedPolicy:
    request_bytes, reply_bytes, receipt = (
        capture.request_bytes, capture.raw_reply, capture.trusted_receipt
    )
    if request is None or request_bytes != io._canonical(request):
        raise ValueError("clause review belongs to a different case or archive")
    io.verify_capture_receipt(receipt, request_bytes=request_bytes, reply_bytes=reply_bytes)
    locators = validate_clause_reply(request, reply_bytes)
    inventory = {item.locator: item for item in edition.sections}
    return _render_supplement(
        public, edition, base_sections, operative_on, tuple(inventory[locator] for locator in locators)
    )


def prepare_compact_supplement_prediction(supplement: SelectedPolicy) -> dict[str, Any]:
    return qa.prepare_prediction(
        supplement.public, source_snapshot_identity=supplement.source_snapshot_sha256,
        protocol=qa.PREDICTION_PROTOCOL, compact_citations=True,
    )


@dataclass(frozen=True)
class CfrFallbackRoute:
    answer: str
    reason: str
    request: dict[str, Any] | None = None


def _captured_prediction(
    capture: SourceReviewCapture, expected: dict[str, Any]
) -> dict[str, Any]:
    packet = io._canonical(expected)
    if capture.request_bytes != packet:
        raise ValueError("prediction belongs to a different CFR packet")
    io.verify_capture_receipt(
        capture.trusted_receipt, request_bytes=packet, reply_bytes=capture.raw_reply
    )
    result = qa.validate_prediction(expected, capture.raw_reply)
    if result["status"] != "valid":
        raise ValueError("CFR fallback requires an admitted prediction")
    proposal: dict[str, Any] = result["proposal"]
    return proposal


def route_cfr_fallback(
    public: PublicCase,
    edition: CfrPart,
    first: SourceReviewCapture | None,
    *,
    base_sections: tuple[str, ...],
    operative_on: date,
    retrieval: CfrFallbackRetrieval = "question_and_gap",
) -> CfrFallbackRoute:
    """Route only an exact top-three rule-gap abstention with new candidates."""
    if first is None:
        return CfrFallbackRoute("failure", "first_prediction_failed")
    lexical = select_cfr_supplement(public, edition, base_sections=base_sections, operative_on=operative_on)
    first_request = qa._strict(first.request_bytes)
    expected = qa.prepare_prediction(
        lexical.public, source_snapshot_identity=lexical.source_snapshot_sha256,
        protocol=qa.PREDICTION_PROTOCOL, compact_citations=first_request.get("compact_citations", False),
    )
    proposal = _captured_prediction(first, expected)
    if proposal["answer"] in ("yes", "no"):
        return CfrFallbackRoute(proposal["answer"], "first_binary")
    gaps = {item["kind"] for item in proposal["uncertainties"]}
    if "missing_fact" in gaps:
        return CfrFallbackRoute("abstain", "missing_case_fact")
    if proposal["interpretation"]["mode"] not in _RULE_MODES:
        return CfrFallbackRoute("abstain", "outside_rule_lookup")
    if gaps != {"missing_source"}:
        return CfrFallbackRoute("abstain", "rule_gap_unqualified")
    if retrieval == "question":
        review = prepare_cfr_clause_review(public, edition, base_sections=base_sections, operative_on=operative_on)
    elif retrieval in ("question_and_gap", "question_gap_and_heading"):
        gap = "\n".join(item["description"] for item in proposal["uncertainties"])
        ranked = [
            _rank_sections(query, edition, base_sections, limit=MAX_REVIEW_SECTIONS)
            for query in (public.question, gap)
        ]
        # Interleave rankings so a long gap description cannot displace the question.
        sections = tuple(dict.fromkeys(
            ranking[index] for index in range(MAX_REVIEW_SECTIONS)
            for ranking in ranked if index < len(ranking)
        ))
        if retrieval == "question_gap_and_heading":
            visible = set((*base_sections, *lexical.added_sections,
                           *(item.locator for item in sections[:MAX_REVIEW_SECTIONS])))
            heading = _heading_candidate(public.question, gap, edition, visible)
            if heading:
                sections = (*sections[: MAX_REVIEW_SECTIONS - 1], *heading)
        sections = sections[:MAX_REVIEW_SECTIONS]
        review = _clause_request(public, edition.archive_sha256, tuple(
            _ReviewSection(locator=section.locator, text=section.text) for section in sections
        )) if sections else None
    else:
        raise ValueError("unsupported CFR fallback retrieval")
    if review is None or all(item["locator"] in lexical.added_sections for item in review["candidates"]):
        return CfrFallbackRoute("abstain", "no_additional_candidates")
    return CfrFallbackRoute("abstain", "missing_rule_with_candidates", review)


def prepare_routed_cfr_prediction(
    public: PublicCase,
    edition: CfrPart,
    first: SourceReviewCapture,
    review: SourceReviewCapture,
    *,
    base_sections: tuple[str, ...],
    operative_on: date,
    retrieval: CfrFallbackRetrieval = "question_and_gap",
) -> SelectedPolicy | None:
    """Require an eligible parent and an admitted rule absent from top three."""
    route = route_cfr_fallback(
        public, edition, first, base_sections=base_sections, operative_on=operative_on, retrieval=retrieval
    )
    if route.request is None or review.request_bytes != io._canonical(route.request):
        raise ValueError("clause review does not match an eligible CFR fallback")
    selected = _admit_clause_review(public, edition, base_sections, operative_on, route.request, review)
    lexical = select_cfr_supplement(public, edition, base_sections=base_sections, operative_on=operative_on)
    return selected if set(selected.added_sections).difference(lexical.added_sections) else None


def resolve_routed_cfr_prediction(
    public: PublicCase,
    edition: CfrPart,
    first: SourceReviewCapture,
    review: SourceReviewCapture,
    prediction: SourceReviewCapture | None,
    *,
    base_sections: tuple[str, ...],
    operative_on: date,
    retrieval: CfrFallbackRetrieval = "question_and_gap",
) -> CfrFallbackRoute:
    """Release a binary only when a decisive source ground cites a new section."""
    selected = prepare_routed_cfr_prediction(
        public, edition, first, review, base_sections=base_sections, operative_on=operative_on, retrieval=retrieval
    )
    if selected is None:
        if prediction is not None:
            raise ValueError("CFR fallback prediction has no new section")
        return CfrFallbackRoute("abstain", "review_admitted_no_new_section")
    if prediction is None:
        return CfrFallbackRoute("abstain", "fallback_prediction_failed")
    request = prepare_compact_supplement_prediction(selected)
    proposal = _captured_prediction(prediction, request)
    if proposal["answer"] == "abstain":
        return CfrFallbackRoute("abstain", "fallback_abstained")
    lexical = select_cfr_supplement(public, edition, base_sections=base_sections, operative_on=operative_on)
    spans = [span for locator, span in zip(selected.added_sections, selected.added_body_spans, strict=True)
             if locator not in lexical.added_sections]
    catalog = qa.legacy._citation_map(request)
    for index in proposal["decisive_ground_indices"]:
        ground = proposal["grounds"][index]
        if ground["kind"] != "source_rule":
            continue
        for citation_id in ground["evidence_ids"]:
            quote = catalog[citation_id]
            if quote["source"] == "policy_text" and any(
                _cites_section_rule(selected.public["policy_text"], span, (quote["start"], quote["end"]))
                for span in spans
            ):
                return CfrFallbackRoute(proposal["answer"], "new_rule_cited")
    return CfrFallbackRoute("abstain", "new_rule_support_unverified")


def _cites_section_rule(
    policy: str, section_span: tuple[int, int], citation_span: tuple[int, int]
) -> bool:
    start, end = section_span
    citation_start, citation_end = citation_span
    # The section number and subject are the first two lines in the rendering.
    _, _, paragraphs = policy[start:end].split("\n", 2)
    body_start = end - len(paragraphs)
    if not body_start <= citation_start < citation_end <= end:
        return False
    if not any(line.startswith(tables.TABLE_TITLE_PREFIX) for line in paragraphs.split("\n")):
        return True
    for line in paragraphs.splitlines(keepends=True):
        line_end = body_start + len(line.rstrip("\n"))
        if body_start < line_end and not line.startswith(tables.TABLE_TITLE_PREFIX) and (
            body_start <= citation_start < citation_end <= line_end
            or citation_start <= body_start < line_end <= citation_end
        ):
            return True
        body_start += len(line)
    return False
