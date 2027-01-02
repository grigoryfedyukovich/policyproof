"""Propose source-bound Cedar grant activity declarations for operator review."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from . import r88_reader_contract as reader
from .r821_activity_review import checked_declarations
from .study import digest, stable

_ROLE = r"(?:non[- ]?)?(?:members?|owners?|requesters?|actors?|users?|staff|employees?|agents?)"
_STATUS = r"(?:not\s+suspended|non[- ]suspended|unsuspended|suspended|active)"
_COPULA = r"(?:is|are|remains?)"

_ACTOR = re.compile(
    rf"(?:(?:independently|separately)[, ]+)?(?:(?:a|an|the)\s+)?"
    rf"(?:(?P<leading>{_STATUS})\s+)?"
    rf"{_ROLE}(?:[- ]{_ROLE})?"
    rf"(?:\s+(?:(?:who|that)\s+{_COPULA}|whose\s+accounts?\s+{_COPULA})"
    rf"\s+(?P<relative>{_STATUS}))?"
    rf"(?:\s+with\s+(?:(?:prior|temporary)\s+)?approval)?",
    re.IGNORECASE,
)
_MODAL = re.compile(r"\b(?:may|can)\b", re.IGNORECASE)
_ACTIONS = re.compile(
    r"(?:only\s+)?(?P<actions>read\s+(?:and|or)\s+edit|edit\s+(?:and|or)\s+read|read|edit)\b",
    re.IGNORECASE,
)
_TERMINAL = re.compile(
    rf"(?:,?\s+)(?:only\s+)?(?:when|while|if)\s+"
    rf"(?:(?:(?P<requester>(?:the\s+)?(?:requester|actor)(?:['’]s\s+accounts?)?)"
    rf"|(?:they|their\s+(?:own\s+)?accounts?))\s+{_COPULA}\s+)?"
    rf"(?P<state>{_STATUS})$",
    re.IGNORECASE,
)
_APPROVAL_TAIL = re.compile(
    r"\s+(?:only\s+)?(?:when|if)\s+(?:(?:prior|temporary)\s+)?approval"
    r"\s+(?:is present|is granted|has been granted)$",
    re.IGNORECASE,
)

# An omitted subject or possessive pronoun is resolved only in a resource
# clause that supplies no competing person. The explicit requester can occur
# with a broader object because it already names the policy decision's actor.
_RESOURCE_BODY = re.compile(
    r"(?P<resource>(?:[\w-]+\s+)*"
    r"(?:records?|files?|documents?|reports?|notes?|bundles?|entries|dossiers?|plans?|logs?|"
    r"cards?|forms?|manifests?|notebooks?|attachments?|schedules?|packets?|datasets?|data|"
    r"indexes|indices|ledgers?|maps?|lists?|summaries|messages?|manuals?))"
    r"(?:\s+(?:through|under)\s+(?P<route>(?:[\w-]+\s+)*(?:grant|route|lane)))?"
    r"(?:\s+(?:only\s+)?(?:with|after)\s+(?:(?:prior|temporary)\s+)?approval)?",
    re.IGNORECASE,
)
_RELATIONAL_REFERENCE = (
    r"they|he|she|their|his|her|of|about|for|from|by|to|whose|which|that|and|or|but"
)
_COMPETING_REFERENT = re.compile(
    rf"\b(?:{_ROLE}|people|persons?|individuals?|subjects?|patients?|customers?|colleagues?|"
    rf"authors?|reviewers?|supervisors?|managers?|holders?|administrators?|operators?|"
    rf"{_RELATIONAL_REFERENCE})\b",
    re.IGNORECASE,
)
_ROUTE_REFERENCE = re.compile(rf"\b(?:{_RELATIONAL_REFERENCE})\b", re.IGNORECASE)
_UNSUPPORTED_CLAUSE = re.compile(
    r"\b(?:either|all|every|everyone|even|regardless|whether|unless|except|never|"
    r"deny\w*|forbid\w*|prohibit\w*|bars?|barred|blocks?|blocked)\b",
    re.IGNORECASE,
)
_UNPARSED_BODY = re.compile(
    r"[,;]|\b(?:may|can|must|shall|will|not|and|nor|but|then|when|while|if|"
    r"active|inactive|activity|suspend\w*|unsuspend\w*)\b"
    r"|\b(?:and|or)\s+(?:only\s+)?(?:read|edit)\b",
    re.IGNORECASE,
)
_OR = re.compile(r"\bor\b", re.IGNORECASE)


def _suspended(state: str) -> bool:
    return state.lower() == "suspended"


def _simple_resource(body: str) -> bool:
    resource = _RESOURCE_BODY.fullmatch(body)
    return (
        resource is not None
        and not _COMPETING_REFERENT.search(resource["resource"])
        and not _ROUTE_REFERENCE.search(resource["route"] or "")
    )


def _activity(source_sentence: str) -> tuple[str, bool] | None:
    sentence = source_sentence.strip().removesuffix(".")
    modals = list(_MODAL.finditer(sentence))
    if len(modals) != 1 or ";" in sentence or _UNSUPPORTED_CLAUSE.search(sentence):
        return None

    (modal,) = modals
    actor = _ACTOR.fullmatch(sentence[: modal.start()].strip())
    remainder = sentence[modal.end() :].strip()
    action = _ACTIONS.match(remainder)
    if actor is None or action is None:
        return None

    actions = action["actions"].lower().split()
    if len(_OR.findall(sentence)) != int("or" in actions):
        return None
    body = remainder[action.end() :].strip()
    states = {_suspended(state) for state in (actor["leading"], actor["relative"]) if state}
    if terminal := _TERMINAL.search(body):
        body = body[: terminal.start()].strip()
        if terminal["requester"] is None and not _simple_resource(body):
            return None
        states.add(_suspended(terminal["state"]))
    else:
        body = _APPROVAL_TAIL.sub("", body)

    if not body or _UNPARSED_BODY.search(body) or len(states) != 1:
        return None
    (required,) = states
    return ("any" if len(actions) > 1 else actions[0], required)


def extract(source: str) -> dict:
    """Return proposed activity declarations with exact source and sentence binding."""
    grants = []
    for sentence_id, span in reader.sentence_inventory(source).items():
        phrase = span["text"]
        if activity := _activity(phrase):
            action, suspended = activity
            grants.append(
                {
                    "sentence_id": sentence_id,
                    "phrase": phrase,
                    "action": action,
                    "suspended": suspended,
                }
            )
    return checked_declarations(
        source, {"source_sha256": digest(source.encode()), "grants": grants}
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.read_bytes().decode("utf-8")
    print(stable(extract(source)).decode(), end="")


if __name__ == "__main__":
    main()
