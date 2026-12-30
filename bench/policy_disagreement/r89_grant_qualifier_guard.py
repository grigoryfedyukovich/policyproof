"""Check source-stated document qualifiers on effective scoped Cedar grants."""

from __future__ import annotations

import argparse
import re
from dataclasses import replace
from pathlib import Path

from . import r88_reader_contract as reader
from . import r89_scoped_author as author
from .study import read, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r89-grant-qualifier-guard-v1"
ACTIONS = ("read", "edit")
DOCUMENT_GRANT = re.compile(
    r"(?:(?:independently|separately)[, ]+)?(?:(?:an?|the) )?"
    r"(?:(?:active|unsuspended|suspended) )?"
    r"(?:non)?(?:members?|owners?)(?:[- ](?:non)?(?:members?|owners?))? "
    r"(?:may|can) (?P<action>read or edit|edit or read|read|edit) (?:only )?"
    r"(?:(?:an?|the) )?(?P<document>unrestricted|restricted) (?:documents?|items?|records?|files?)"
    r"(?:(?:,? )(?:with or without (?:temporary )?approval|(?:with|without|after) (?:temporary )?approval|"
    r"regardless of (?:membership|ownership|approval|temporary approval)|"
    r"(?:even )?(?:while|when) suspended|only (?:with (?:temporary )?approval|in the absence of approval)))?\.?",
    re.IGNORECASE,
)
APPROVAL_CLEARANCE = re.compile(
    r"(?<!\w)(?:temporary )?approval\s+(?:(?:can|may)\s+)?"
    r"(?:clears?|lifts?|removes?|waives?)\s+(?P<scope>.+)",
    re.IGNORECASE,
)
EXCEPTION_WORDING = re.compile(
    r"\b(?:unless|except|exceptions?|clear(?:s|ed|ance)?|lift(?:s|ed)?|remov(?:e|es|ed)|"
    r"waiv(?:e|es|ed)|overrid(?:e|es|den))\b",
    re.IGNORECASE,
)
ACTION_WORDS = {
    "read": re.compile(r"\bread(?:s|ing)?\b", re.IGNORECASE),
    "edit": re.compile(r"\bedit(?:s|ing)?\b", re.IGNORECASE),
}
INLINE_LINK = re.compile(r"[,;]\s+(?:and\s+)?$", re.IGNORECASE)
THIS_RESTRICTION = re.compile(
    r"(?:only\s+)?(?:this|that)\s+(?:(?:read(?:ing)?|edit(?:ing)?|document)\s+)?"
    r"(?:restriction|barrier|block)\b",
    re.IGNORECASE,
)
THAT_ROUTE = re.compile(
    r"\b(?:on|for|under)\s+(?:this|that)\s+(?:(?:reading|editing|read|edit)\s+)?"
    r"(?:grant|route|lane)\b",
    re.IGNORECASE,
)


def document_grant(text):
    match = DOCUMENT_GRANT.fullmatch(text.strip())
    if not match:
        return None
    actions = match["action"].lower()
    return {
        "actions": list(ACTIONS if " or " in actions else (actions,)),
        "restricted": match["document"].lower() == "restricted",
    }


def source_clause(key, text, previous):
    """Read the narrow grant grammar and a possible source exception in one sentence."""
    grant = document_grant(text)
    match = APPROVAL_CLEARANCE.search(text)
    if match is None:
        if EXCEPTION_WORDING.search(text):
            return grant, {"sentence": key, "actions": list(ACTIONS), "grant_sentence": None}
        return grant, None

    clause = match["scope"]
    actions = [action for action, pattern in ACTION_WORDS.items() if pattern.search(clause)]
    prefix = text[: match.start()]
    inline = INLINE_LINK.search(prefix)
    if inline and THIS_RESTRICTION.match(clause):
        grant = document_grant(prefix[: inline.start()])
    anchor = (key, grant) if grant is not None else None
    if (
        not prefix.strip()
        and previous
        and (THIS_RESTRICTION.match(clause) or THAT_ROUTE.search(clause))
    ):
        anchor = previous
    if anchor and actions and not set(actions).issubset(anchor[1]["actions"]):
        anchor = None
    return grant, {
        "sentence": key,
        "actions": actions or (anchor[1]["actions"] if anchor else list(ACTIONS)),
        "grant_sentence": anchor[0] if anchor else None,
    }


def obligations(inventory):
    grants, exceptions = {}, []
    previous = None
    for key, row in inventory.items():
        option, possible = source_clause(key, row["text"], previous)
        if possible is not None:
            exceptions.append(possible)
        if option is not None:
            grants[key] = option
        previous = (key, option) if option is not None else None

    enforced, deferred = {}, {}
    for key, grant in grants.items():
        for action in grant["actions"]:
            exceptions_for_grant = [
                item["sentence"]
                for item in exceptions
                if action in item["actions"] and item["grant_sentence"] in (None, key)
            ]
            if exceptions_for_grant:
                deferred.setdefault(key, {})[action] = exceptions_for_grant
            else:
                enforced.setdefault(key, {})[action] = grant["restricted"]
    return enforced, deferred


def effective_route(reading, grant):
    barriers = tuple(
        barrier if barrier.scope is None else replace(barrier, scope=(grant.key,))
        for barrier in reading.barriers
        if barrier.scope is None or grant.key in barrier.scope
    )
    return author.compose(replace(reading, grants=(grant,), barriers=barriers))


def check(reading, inventory):
    enforced, deferred = obligations(inventory)
    result = {
        "protocol": PROTOCOL,
        "enforced": enforced,
        "deferred": deferred,
        "checked_routes": [],
        "findings": [],
    }
    if not enforced:
        return result

    labels = "\n".join(map(reader.anchor, inventory))
    compiled = reader.compile_reading(reading, reading.name, inventory, labels)
    domain = cedar_domain()
    for cited, grant in zip(reading.grants, compiled.grants, strict=True):
        sentence = cited.when.sentence_ids[0]
        qualifiers = enforced.get(sentence)
        if not qualifiers:
            continue
        result["checked_routes"].append(grant.key)
        allowed = domain.table(effective_route(compiled, grant))
        for action, restricted in qualifiers.items():
            violating = [
                index
                for index, (permits, facts) in enumerate(zip(allowed, domain.rows, strict=True))
                if permits
                and facts["edit"] == (action == "edit")
                and facts["restricted"] != restricted
            ]
            if violating:
                result["findings"].append(
                    {
                        "code": "grant_bypasses_document_qualifier",
                        "grant": grant.key,
                        "sentence": sentence,
                        "action": action,
                        "required": {"restricted": restricted},
                        "profile_indices": violating,
                        "witness": domain.rows[violating[0]],
                    }
                )
    return result


def admit(raw, packet):
    """Apply the qualifier check to a normal scoped author submission."""
    base = author.admit(raw, packet)
    result = base | {"qualifier_guard": {"protocol": PROTOCOL, "status": "no_candidate"}}
    if base["status"] == "abstain":
        return result

    reading = reader.Reading.model_validate(base["reply"]["reading"])
    guard = check(reading, base["source_spans"])
    result["qualifier_guard"] = guard | {"status": "flagged" if guard["findings"] else "checked"}
    if not guard["findings"]:
        return result

    if base["status"] == "accepted":
        result["unchecked"] = {"status": "accepted", "formula": result.pop("formula")}
    return result | {"status": "flagged", "findings": [*base["findings"], *guard["findings"]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("reply", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, admit(args.reply.read_bytes(), read(args.packet)))


if __name__ == "__main__":
    main()
