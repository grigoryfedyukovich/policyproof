"""Rank supplemental evidence from the frozen ConditionalQA GOV.UK archive.

The index accepts source text and URLs only. Retrieval uses the public question
and scenario verbatim, with more weight on question terms. Inverse document
frequency reduces the influence of generic terms, and one span per source
preserves variety under the shared acquisition budget. All offsets index the
same plain-text snapshot whose UTF-8 bytes are hashed in the manifest.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

SOURCE_LIMIT = 2
DEFAULT_CANDIDATE_LIMIT = 6
MAX_SPAN_CHARS = 700
MAX_SOURCE_URL_CHARS = 512
SPAN_OVERLAP_CHARS = 140

_WORD = re.compile(r"[^\W_]+")
_STOP_WORDS = frozenset(
    "a about after am an and are as at be been before being by can could did do does for from had "
    "has have he her here him his how i if in into is it its may me my of on or our she should so "
    "than that the their them then there these they this those to too us was we were what when "
    "where which who why will with would you your".split()
)


@dataclass(frozen=True, slots=True)
class ArchiveCandidate:
    candidate_id: str
    source_url: str
    source_sha256: str
    start: int
    end: int
    text: str

    def to_dict(self) -> dict[str, str | int]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class _Source:
    url: str
    policy_key: str
    sha256: str
    text: str


@dataclass(frozen=True, slots=True)
class _Span:
    source: _Source
    start: int
    end: int

    def candidate(self) -> ArchiveCandidate:
        identity = f"{self.source.url}\n{self.source.sha256}\n{self.start}\n{self.end}"
        return ArchiveCandidate(
            candidate_id=f"arc-{_sha256(identity)[:24]}",
            source_url=self.source.url,
            source_sha256=self.source.sha256,
            start=self.start,
            end=self.end,
            text=self.source.text[self.start : self.end],
        )


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _policy_key(url: str) -> str:
    if not url or any(char.isspace() or ord(char) < 32 for char in url):
        raise ValueError(f"invalid GOV.UK archive URL: {url!r}")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or parts.netloc.lower() not in {
        "gov.uk",
        "www.gov.uk",
    }:
        raise ValueError(f"expected GOV.UK archive URL: {url!r}")
    return parts.path.rstrip("/") or "/"


def _terms(text: str) -> set[str]:
    return {
        word for word in _WORD.findall(text.casefold()) if len(word) > 1 and word not in _STOP_WORDS
    }


def _span_offsets(text: str) -> Iterator[tuple[int, int]]:
    start = 0
    text_end = len(text.rstrip())
    while start < text_end:
        while text[start].isspace():
            start += 1
        end = min(start + MAX_SPAN_CHARS, text_end)
        if end < text_end and not text[end].isspace():
            boundary = end
            while boundary > end - SPAN_OVERLAP_CHARS and not text[boundary].isspace():
                boundary -= 1
            if text[boundary].isspace():
                end = boundary
        while text[end - 1].isspace():
            end -= 1
        yield start, end
        if end == text_end:
            break
        # Overlap nearby spans while allowing an earlier span to retain a complete final word.
        start = max(start + 1, end - SPAN_OVERLAP_CHARS)
        while start < end and not text[start].isspace():
            start += 1


class ArchiveIndex:
    """A snapshot of ranked, bounded source spans with stable provenance."""

    def __init__(self, sources: Mapping[str, str]) -> None:
        self._spans: list[_Span] = []
        self._postings: dict[str, list[int]] = defaultdict(list)
        self._source_hashes: dict[str, set[str]] = defaultdict(set)
        document_frequency: Counter[str] = Counter()
        manifest = []
        for url, text in sorted(sources.items()):
            if len(url) > MAX_SOURCE_URL_CHARS:
                raise ValueError(f"archive URL exceeds {MAX_SOURCE_URL_CHARS} characters")
            policy_key = _policy_key(url)
            sha256 = _sha256(text)
            self._source_hashes[policy_key].add(sha256)
            manifest.append([url, sha256])
            source = _Source(url, policy_key, sha256, text)
            document_terms: set[str] = set()
            for start, end in _span_offsets(text):
                terms = _terms(text[start:end])
                if not terms:
                    continue
                span_index = len(self._spans)
                self._spans.append(_Span(source, start, end))
                document_terms.update(terms)
                for term in terms:
                    self._postings[term].append(span_index)
            document_frequency.update(document_terms)
        self._weights = {
            term: math.log1p((len(manifest) - count + 0.5) / (count + 0.5))
            for term, count in document_frequency.items()
        }
        self.manifest_sha256 = _sha256(
            json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
        )

    def rank(
        self,
        question: str,
        scenario: str,
        original_url: str,
        *,
        limit: int = DEFAULT_CANDIDATE_LIMIT,
    ) -> tuple[ArchiveCandidate, ...]:
        if type(limit) is not int or not 0 <= limit <= DEFAULT_CANDIDATE_LIMIT:
            raise ValueError(f"candidate limit must be between 0 and {DEFAULT_CANDIDATE_LIMIT}")
        if limit == 0:
            return ()
        question_terms = _terms(question)
        scenario_terms = _terms(scenario)
        scores: dict[int, float] = defaultdict(float)
        for term in sorted(question_terms | scenario_terms):
            if term in self._weights:
                weight = self._weights[term] * (2 if term in question_terms else 1)
                for span_index in self._postings[term]:
                    scores[span_index] += weight

        original_key = _policy_key(original_url)
        policy_keys = {original_key}
        source_hashes = set(self._source_hashes.get(original_key, ()))
        ranked: list[ArchiveCandidate] = []
        # Spans were indexed in lexicographic URL order, then ascending offset order.
        for span_index in sorted(scores, key=lambda index: (-scores[index], index)):
            span = self._spans[span_index]
            if span.source.policy_key in policy_keys or span.source.sha256 in source_hashes:
                continue
            ranked.append(span.candidate())
            if len(ranked) == limit:
                break
            policy_keys.add(span.source.policy_key)
            source_hashes.add(span.source.sha256)
        return tuple(ranked)


def select_candidates(
    ranked: Sequence[ArchiveCandidate],
    candidate_ids: Sequence[str],
    *,
    limit: int = SOURCE_LIMIT,
) -> tuple[ArchiveCandidate, ...]:
    """Resolve exact IDs from this candidate list and preserve its rank order."""
    if type(limit) is not int or not 0 <= limit <= SOURCE_LIMIT:
        raise ValueError(f"acquisition limit must be between 0 and {SOURCE_LIMIT}")
    if not isinstance(candidate_ids, Sequence) or isinstance(candidate_ids, (str, bytes)):
        raise ValueError("acquisition must specify a sequence of candidate IDs")
    if len(candidate_ids) > limit:
        raise ValueError(f"acquisition may select at most {limit} sources")
    if any(not isinstance(candidate_id, str) for candidate_id in candidate_ids):
        raise ValueError("acquisition candidate IDs must be strings")
    selected_ids = set(candidate_ids)
    if len(selected_ids) != len(candidate_ids):
        raise ValueError("acquisition must use distinct candidate IDs")
    selected = tuple(candidate for candidate in ranked if candidate.candidate_id in selected_ids)
    if len(selected) != len(selected_ids):
        raise ValueError("acquisition IDs must exactly match offered candidates")
    return selected
