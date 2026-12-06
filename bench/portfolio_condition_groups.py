"""Reconstruct explicitly marked source-unit groups without inferring policy logic."""

import html
import re
from itertools import groupby

_UNIT_ID = re.compile(r"u[0-9]+\Z")
_TAG = re.compile(r"^\s*<(h[1-6]|li|p)\b", re.IGNORECASE)
_TAGS = re.compile(r"<[^>]*>")
_EXCEPTION = re.compile(r"\b(?:except|unless)\b", re.IGNORECASE)
_ADJACENT = re.compile(r"^(?:if|unless|except|where)\b", re.IGNORECASE)
_CUES = {
    "examples": re.compile(r"\b(?:for example|such as|examples? include)\b", re.IGNORECASE),
    "all": re.compile(r"\b(?:all|both)\b", re.IGNORECASE),
    "any": re.compile(r"\b(?:either|one or more|at least (?:1|one)|(?:1|one) of (?:the following|these))\b",
                      re.IGNORECASE),
}


def _visible(raw):
    return " ".join(html.unescape(_TAGS.sub("", raw)).split())


def _tag(raw):
    match = _TAG.match(raw)
    return match[1].lower() if match else None


def _cue(text):
    observed = {name for name, pattern in _CUES.items() if pattern.search(text)}
    if "examples" in observed:
        return "examples"
    return next(iter(observed)) if len(observed) == 1 else "unspecified"


def groups(policy):
    """Index list lead-ins, section lineage and explicit exception wording.

    A lead-in does not cross a section or paragraph. A following conditional
    paragraph is marked only as adjacent; no connection is asserted.
    """
    if any(not isinstance(key, str) or not _UNIT_ID.fullmatch(key) for key in policy):
        raise ValueError("grouping needs original numbered policy-unit IDs")
    units = [(key, _tag(policy[key]), _visible(policy[key]))
             for key in sorted(policy, key=lambda item: int(item[1:]))]
    if len({int(key[1:]) for key in policy}) != len(units):
        raise ValueError("duplicate numeric source-unit position")
    headings, output, previous = [], [], None
    cursor = 0
    for is_list, raw_group in groupby(units, key=lambda unit: unit[1] == "li"):
        items = list(raw_group)
        cursor += len(items)
        if is_list:
            lead = previous if previous and previous[1] == "p" and previous[2].endswith(":") else None
            following = units[cursor] if cursor < len(units) else None
            group = {"heading_ids": [key for _, key in headings],
                     "member_ids": [key for key, _, _ in items],
                     "list_cue": _cue(lead[2]) if lead else "unspecified"}
            if lead:
                group["lead_in_id"] = lead[0]
            exceptions = [key for key, _, text in ([lead] if lead else []) + items if _EXCEPTION.search(text)]
            if exceptions:
                group["exception_wording_ids"] = exceptions
            if following and following[1] == "p" and _ADJACENT.search(following[2]):
                group["adjacent_conditional_id"] = following[0]
            output.append(group)
        else:
            for key, tag, text in items:
                if tag and tag.startswith("h"):
                    level = int(tag[1])
                    while headings and headings[-1][0] >= level:
                        headings.pop()
                    headings.append((level, key))
                elif tag == "p" and _EXCEPTION.search(text) and not text.endswith(":"):
                    output.append({"heading_ids": [heading for _, heading in headings],
                                   "member_ids": [key], "exception_wording_ids": [key]})
        previous = items[-1]
    return output
