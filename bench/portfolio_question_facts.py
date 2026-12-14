"""Offer exact, conservatively scoped premises from an original question."""

import re

from bench.portfolio_route_question_polarity import question_contract

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_REPORT = re.compile(
    r"(?:I|we) (?:am|are|was|were|have|had|received|filed|submitted|paid|signed|live|work)\b[^?!.]*\.",
    re.IGNORECASE,
)
_HEDGE = re.compile(
    r"\b(?:if|unless|whether|maybe|perhaps|suppose|imagine|think|wonder|might|may|could|would|possibly|unsure|or)\b"
    r"|\b(?:not|n't|never)\s+sure\b",
    re.IGNORECASE,
)
_ITEM = re.compile(
    r"(?:do|does) (?P<item>(?:my|our|your|the) (?:[\w-]+ ){0,4}[\w-]+(?:['’]s|s['’])"
    r" (?:[\w-]+ ){0,5}[\w-]+) (?:count as|qualify as|fall under|constitute) [^?]+\?",
    re.IGNORECASE,
)
_TEMPORAL_SCOPE = re.compile(
    r"""[\w -]+\b(?:for|during) the period (?:when )?(?P<condition>(?:I was|we were) [a-z]+(?:-[a-z]+)*)""",
    re.IGNORECASE,
)


def question_facts(question: str, *, include_temporal_scope: bool = False) -> dict[str, dict[str, str]]:
    """Select leading reports and the described item of a classification question."""
    sentences = _SENTENCE_END.split(question.strip())
    if not sentences[-1].endswith("?"):
        return {}
    reports = []
    for sentence in sentences[:-1]:
        if len(sentence) > 2000 or not _REPORT.fullmatch(sentence) or _HEDGE.search(sentence):
            break
        reports.append({"quote": sentence, "condition": sentence, "scope": "reported"})
    item = _ITEM.fullmatch(sentences[-1])
    if item is not None and not _HEDGE.search(item["item"]):
        reports.append({"quote": item["item"], "scope": "item_as_described",
                        "condition": f"The item being classified is described as {item['item']}."})
    if include_temporal_scope:
        action = question_contract(sentences[-1]).get("action_as_asked", "")
        temporal = _TEMPORAL_SCOPE.fullmatch(action)
        if temporal is not None and not _HEDGE.search(action):
            reports.append({"quote": temporal["condition"], "scope": "period_as_described",
                            "condition": temporal["condition"]})
    return {f"q{index:04}": fact for index, fact in enumerate(reports, 1)}
