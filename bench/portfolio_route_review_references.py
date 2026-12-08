"""Select reviewer evidence by exact packet-local source passages."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import Field

from bench.portfolio_runtime import Strict, Text

_BOUNDARY = re.compile(r"\r\n|[\n\r]|(?<=[.!?])[^\S\r\n]+")
_MAX_QUOTE = 2000

INSTRUCTION = """Copy passage IDs between brackets from the indexed policy and scenario. Copy IDs only.
Use first for a single passage, and first plus last for a contiguous passage range within
the same source. Do not cite scenario IDs as policy rules or policy IDs as reported facts.
Use a null scenario reference if the deciding fact is not reported. Each selected passage
must address the specified rule or fact, rather than merely mentioning the same topic."""


class PassageRef(Strict):
    first: str
    last: str | None = None


class PassageError(ValueError):
    """A reviewer reference does not identify a valid passage in this packet."""


class ReferencedPrerequisite(Strict):
    condition: Text
    policy_evidence: PassageRef
    state: Literal["established", "contradicted", "unreported", "unclear"]
    scenario_quote: PassageRef | None


class ReferencedReview(Strict):
    coherence: Literal["coherent", "contrary", "unclear"]
    scope: Literal["applicable", "different", "unclear"]
    coverage: Literal["complete", "incomplete", "unclear"]
    governing_rule: PassageRef
    prerequisites: Annotated[list[ReferencedPrerequisite], Field(max_length=8)]
    reason: Text


@dataclass(frozen=True)
class Passage:
    source: str
    start: int
    end: int


def _spans(text: str):
    """Yield contiguous fragments, retaining all characters of the supplied text."""
    ends = [match.end() for match in _BOUNDARY.finditer(text)] + [len(text)]
    start = 0
    for end in ends:
        while end - start > _MAX_QUOTE:
            cut = text.rfind(" ", start + 1, start + _MAX_QUOTE) + 1
            stop = cut if cut > start else start + _MAX_QUOTE
            yield start, stop
            start = stop
        if end > start:
            yield start, end
            start = end


class PassageCatalogue:
    def __init__(self, inputs: Mapping[str, Any]):
        self.primary = inputs["policy_id"]
        self.texts = {self.primary: inputs["policy"], "S": inputs["scenario"]} | {
            item["candidate_id"]: item["text"] for item in inputs["evidence"]
        }
        self.passages: dict[str, Passage] = {}
        self.indexed: dict[str, str] = {}
        next_policy = 1
        for source, text in self.texts.items():
            scenario = source == "S"
            chunks = []
            for start, end in _spans(text):
                fragment = text[start:end]
                if not fragment.strip():
                    chunks.append(fragment)
                    continue
                if scenario:
                    key = f"s{len(chunks) + 1:04d}"
                else:
                    key = f"p{next_policy:04d}"
                    next_policy += 1
                self.passages[key] = Passage(source, start, end)
                chunks.append(f"[{key}] {fragment}")
            self.indexed[source] = "".join(chunks)

    def offer(self, inputs: Mapping[str, Any]) -> dict[str, Any]:
        return dict(inputs, policy=self.indexed[self.primary], scenario=self.indexed["S"], evidence=[
            dict(row, text=self.indexed[row["candidate_id"]]) for row in inputs["evidence"]
        ])

    def schema(self) -> dict[str, Any]:
        schema = ReferencedReview.model_json_schema()
        definitions = schema["$defs"]
        definitions.pop("PassageRef")
        for name, scenario in (("PolicyPassage", False), ("ScenarioPassage", True)):
            ids = [key for key, span in self.passages.items() if (span.source == "S") == scenario]
            choices = {"type": "string", "enum": ids} if ids else False
            definitions[name] = {
                "type": "object", "additionalProperties": False, "required": ["first"],
                "properties": {"first": choices, "last": {"anyOf": [choices, {"type": "null"}]}},
            }
        policy = {"$ref": "#/$defs/PolicyPassage"}
        schema["properties"]["governing_rule"] = policy
        fields = definitions["ReferencedPrerequisite"]["properties"]
        fields["policy_evidence"] = policy
        fields["scenario_quote"] = {"anyOf": [{"$ref": "#/$defs/ScenarioPassage"}, {"type": "null"}]}
        return schema

    def resolve(self, ref: PassageRef, *, scenario: bool = False) -> dict[str, str]:
        first = self.passages.get(ref.first)
        last = self.passages.get(ref.first if ref.last is None else ref.last)
        if (first is None or last is None or first.source != last.source
                or (first.source == "S") != scenario or last.start < first.start
                or last.end - first.start > _MAX_QUOTE):
            raise PassageError("invalid route review passage reference")
        return {"source": first.source, "quote": self.texts[first.source][first.start:last.end].strip()}

    def expand(self, review: ReferencedReview) -> dict[str, Any]:
        result = review.model_dump()
        result["governing_rule"] = self.resolve(review.governing_rule)
        for item, prerequisite in zip(result["prerequisites"], review.prerequisites, strict=True):
            item["policy_evidence"] = self.resolve(prerequisite.policy_evidence)
            if prerequisite.scenario_quote is not None:
                item["scenario_quote"] = self.resolve(prerequisite.scenario_quote, scenario=True)["quote"]
        return result
