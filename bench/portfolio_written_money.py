"""Parse original monetary literals and their explicit comparison bounds."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from bench.portfolio_numeric_review import MONEY
from bench.portfolio_runtime import OPS, Op, _bound_outcomes

SMALL = {word: i for i, word in enumerate((
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
))}
TENS = {word: i * 10 for i, word in enumerate((
    "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
), 2)}
SCALES = {"billion": 10**9, "million": 10**6, "thousand": 1000}
CURRENCIES = {"pound": "£", "pounds": "£", "dollar": "$", "dollars": "$", "euro": "€", "euros": "€"}
FIRST = "|".join((*SMALL, *TENS, "a"))
REST = "|".join((*SMALL, *TENS, *SCALES, "hundred", "and", "a"))
WRITTEN = re.compile(rf"\b(?P<words>(?:{FIRST})(?:[ \t-]+(?:{REST}))*?)\s+"
                     rf"(?P<currency>{'|'.join(CURRENCIES)})\b(?:\s+sterling\b)?", re.I)
INCOMPLETE_PREFIX = re.compile(r"(?:\b(?:minus|negative|point|half|quarter)(?:\s+of)?|"
                               rf"\b(?:{REST}|\d[\d,]*)\s+to|[−–-])\s*$", re.I)
COMPARE = {
    "le": r"no more than|not more than|no greater than|not over|at most|up to",
    "ge": r"no less than|not less than|not under|at least",
    "lt": r"less than|fewer than|under|below",
    "gt": r"more than|greater than|over|above|exceeds?",
    "eq": r"exactly|equal to",
}
LEFT = re.compile(r"\b(?:" + "|".join(f"(?P<{op}>{text})" for op, text in COMPARE.items()) + r")\s*$", re.I)
RIGHT = {"le": re.compile(r"\s+or (?:less|fewer)\b", re.I), "ge": re.compile(r"\s+or more\b", re.I)}
AMBIGUOUS = re.compile(r"\b(?:about|around|roughly|approximately|nearly|almost|between|from|estimated at|"
                       r"(?:not|never|no)(?: (?:quite|necessarily|yet|always|really|much|even))?|"
                       r"don['’]t have|doesn['’]t have|do not have|"
                       r"(?:isn|aren|wasn|weren|shouldn|mustn|hasn|haven)['’]t)\s*$|[<>≤≥~]\s*$", re.I)
RANGE_SUFFIX = re.compile(r"\s*(?:\+|(?:to\s+|[-–—]\s*)(?:[£$€]\s*)?(?:\d|(?:" + FIRST + r")\b))", re.I)
VAGUE_SUFFIX = re.compile(r"\s*(?:or so\b|approximately\b|-ish\b)", re.I)
MINOR_SUFFIX = re.compile(rf"\s+(?:and\s+)?(?:\d+|(?:{FIRST})(?:[ \t-]+(?:{REST}))*)\s+(?:pence|cents?)\b", re.I)

Bound = Literal["exact", "lt", "le", "gt", "ge", "indeterminate"]


@dataclass(frozen=True)
class Amount:
    literal: str
    unit: str
    value: Decimal
    start: int
    end: int
    bound: Bound
    qualifier: str | None
    operator: Op | None
    written: bool

    def record(self, line: str) -> dict:
        number = format(self.value, "f")
        if "." in number:
            number = number.rstrip("0").rstrip(".")
        return {"line": line, "literal": self.literal, "unit": self.unit, "number": number,
                "start": self.start, "end": self.end, "bound": self.bound, "qualifier": self.qualifier,
                "operator": self.operator, "written": self.written}


def _group(words: list[str]) -> int | None:
    hundreds = 0
    if len(words) >= 2 and words[1] == "hundred":
        digit = 1 if words[0] == "a" else SMALL.get(words[0], 0)
        if not 0 < digit < 10:
            return None
        hundreds = 100 * digit
        words = words[2:]
        if not words:
            return hundreds
        if words[0] == "and":
            words = words[1:]
    if len(words) == 1:
        value = SMALL.get(words[0], TENS.get(words[0]))
    elif len(words) == 2 and words[0] in TENS and 0 < SMALL.get(words[1], 0) < 10:
        value = TENS[words[0]] + SMALL[words[1]]
    else:
        return None
    if value is None or (hundreds and value == 0):
        return None
    return hundreds + value


def _cardinal(text: str) -> int | None:
    words = re.split(r"[ \t-]+", text.casefold())
    start, total, previous = 0, 0, 10**12
    for index, word in enumerate(words):
        if word not in SCALES:
            continue
        scale = SCALES[word]
        group = words[start:index]
        value = 1 if group == ["a"] else _group(group)
        if value is None or value == 0 or scale >= previous:
            return None
        total += value * scale
        start, previous = index + 1, scale
    tail = words[start:]
    if not tail:
        return total or None
    if total and tail[0] == "and":
        tail = tail[1:]
    value = _group(tail)
    return total + value if value is not None else None


def _amount(line: str, start: int, end: int, unit: str, value: Decimal, *, written: bool) -> Amount:
    before, after = line[:start], line[end:]
    left = LEFT.search(before)
    suffix = next(((op, match) for op, pattern in RIGHT.items() if (match := pattern.match(after))), None)
    operator = left.lastgroup if left else suffix[0] if suffix else None
    qualifier = left.group().strip() if left else suffix[1].group().strip() if suffix else None
    context = before[:left.start()] if left else before
    vague = AMBIGUOUS.search(context)
    trailing_range = RANGE_SUFFIX.match(after) or VAGUE_SUFFIX.match(after) or MINOR_SUFFIX.match(after)
    if vague or trailing_range or (left and suffix and operator != suffix[0]):
        qualifier = vague.group().strip() if vague else trailing_range.group().strip() if trailing_range else qualifier
        return Amount(line[start:end], unit, value, start, end, "indeterminate", qualifier, None, written)
    if left and operator in {"lt", "gt"} and (modifier := re.search(r"\b(?:just|slightly|well)\s+$", context, re.I)):
        qualifier = before[modifier.start():].strip()
    bound = operator if operator in {"lt", "le", "gt", "ge"} else "exact"
    return Amount(line[start:end], unit, value, start, end, bound, qualifier, operator, written)


def scan(line: str) -> list[Amount]:
    """Return only amounts with an explicit currency and a well-formed literal."""
    digits = [_amount(line, match.start(), match.end(), match["unit"], Decimal(match["number"].replace(",", "")),
                      written=False) for match in MONEY.finditer(line)]
    words = []
    for match in WRITTEN.finditer(line):
        value = _cardinal(match["words"])
        if value is None or INCOMPLETE_PREFIX.search(line[:match.start()]):
            continue
        words.append(_amount(line, match.start(), match.end(), CURRENCIES[match["currency"].casefold()],
                             Decimal(value), written=True))
    return sorted(digits + words, key=lambda amount: amount.start)


def compare_amounts(observed: dict, threshold: dict, operator: Op) -> dict:
    if threshold["operator"] != operator:
        return {"status": "unbound_comparison"}
    if observed["bound"] == "indeterminate":
        return {"status": "indeterminate_amount"}
    amount = Fraction(Decimal(observed["number"]))
    cutoff = Fraction(Decimal(threshold["number"]))
    bound = observed["bound"]
    results = _bound_outcomes(amount, bound, cutoff, operator) if bound != "exact" else {OPS[operator](amount, cutoff)}
    outcome = "unknown" if len(results) > 1 else "true" if True in results else "false"
    return {"status": "computed", "result": outcome}
