"""Check chained document qualifiers and effective scope of Cedar barriers."""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, replace
from pathlib import Path

from . import r88_reader_contract as reader
from . import r89_grant_qualifier_guard as prior
from . import r89_scoped_author as author
from .study import read, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r89-scoped-source-guard-v1"
GRANT = re.compile(
    r"(?:(?:independently|separately)[, ]+)?(?:(?:an?|the) )?"
    r"(?:(?P<activity>active|unsuspended|suspended) )?"
    r"(?P<roles>(?:non)?(?:members?|owners?)(?:[- ](?:non)?(?:members?|owners?))?) "
    r"(?:may|can) (?P<action>read or edit|edit or read|read|edit) (?:only )?"
    r"(?:(?:an?|the) )?(?P<document>unrestricted|restricted) (?:documents?|items?|records?|files?)"
    r"(?P<tail>[ ,].*)?",
    re.IGNORECASE,
)
QUALIFIER = re.compile(
    r"(?:,\s*|\s+)(?:and\s+)?(?:"
    r"(?P<any_approval>with or without (?:temporary )?approval|regardless of (?:temporary )?approval)|"
    r"(?P<requires_approval>(?:only )?(?:with|after) (?:temporary )?approval)|"
    r"(?P<excludes_approval>without (?:temporary )?approval|only (?:in the absence of approval|"
    r"when approval is absent|when there is no (?:temporary )?approval))|"
    r"(?P<any_activity>(?:even )?(?:while|when) active or suspended|even (?:while|when) suspended)|"
    r"(?P<requires_activity>(?:while|when) active)|(?P<requires_suspension>(?:while|when) suspended)|"
    r"regardless of (?P<any_role>membership|ownership))\b",
    re.IGNORECASE,
)
DOCUMENT_WORD = re.compile(r"\b(?:unrestricted|restricted)\b", re.IGNORECASE)
DENIAL_WORD = re.compile(
    r"\b(?:deny|denies|denied|forbid\w*|bar(?:s|red)?|block\w*|prohibit\w*|never|"
    r"not\s+(?:allowed|permitted))\b",
    re.IGNORECASE,
)
GLOBAL_RESTRICTION = re.compile(
    r"\b(?:restriction|barrier|block|prohibition)\b.*\b(?:globally|"
    r"(?:all|every)\s+(?:(?:read|edit|reading|editing)\s+)?(?:grants?|routes?|requests?))\b",
    re.IGNORECASE,
)
MODIFIER_TERMS = {
    "any_approval": ("approved", None),
    "requires_approval": ("approved", True),
    "excludes_approval": ("approved", False),
    "any_activity": ("suspended", None),
    "requires_activity": ("suspended", False),
    "requires_suspension": ("suspended", True),
}


@dataclass(frozen=True)
class GrantClause:
    actions: tuple[str, ...]
    terms: dict[str, bool]


def parse_grant(text):
    """Recognize a complete grant clause with a chain of supported qualifiers."""
    match = GRANT.fullmatch(text.strip().removesuffix("."))
    if not match:
        return None
    qualifiers = {}
    for role in re.split(r"[- ]", match["roles"].lower()):
        field = role.removeprefix("non").removesuffix("s")
        value = not role.startswith("non")
        if field in qualifiers and qualifiers[field] != value:
            return None
        qualifiers[field] = value
    if match["activity"]:
        qualifiers["suspended"] = match["activity"].lower() == "suspended"
    tail = match["tail"] or ""
    end = 0
    while end < len(tail):
        entry = QUALIFIER.match(tail, end)
        if not entry:
            return None
        if entry.lastgroup == "any_role":
            field = {"membership": "member", "ownership": "owner"}[entry["any_role"].lower()]
            value = None
        else:
            field, value = MODIFIER_TERMS[entry.lastgroup]
        if field in qualifiers and qualifiers[field] != value:
            return None
        qualifiers[field] = value
        end = entry.end()
    action = match["action"].lower()
    return GrantClause(
        prior.ACTIONS if " or " in action else (action,),
        {"restricted": match["document"].lower() == "restricted"}
        | {field: value for field, value in qualifiers.items() if value is not None},
    )


def source_clauses(inventory):
    grants, exceptions, uncertain_denials = {}, [], []
    previous = None
    for key, item in inventory.items():
        text = item["text"]
        grant = parse_grant(text)
        earlier_grant, exception = prior.source_clause(key, text, previous)
        if earlier_grant and exception and exception["grant_sentence"] == key:
            inline = prior.APPROVAL_CLEARANCE.search(text)
            grant = parse_grant(prior.INLINE_LINK.sub("", text[: inline.start()]))
        if grant:
            grants[key] = grant
        elif GLOBAL_RESTRICTION.search(text) or (
            DOCUMENT_WORD.search(text) and DENIAL_WORD.search(text)
        ):
            uncertain_denials.append(key)
        if exception:
            exceptions.append(exception)
        previous = (key, {"actions": grant.actions}) if grant else None
    return grants, exceptions, uncertain_denials


def document_findings(allowed, domain, sentence, grant, clause, exceptions):
    required = clause.terms["restricted"]
    for action in clause.actions:
        if any(
            action in item["actions"] and item["grant_sentence"] in (None, sentence)
            for item in exceptions
        ):
            continue
        indices = [
            i
            for i, (permits, facts) in enumerate(zip(allowed, domain.rows, strict=True))
            if permits and facts["edit"] == (action == "edit") and facts["restricted"] != required
        ]
        if indices:
            yield {
                "code": "grant_bypasses_document_qualifier",
                "grant": grant.key,
                "sentence": sentence,
                "action": action,
                "required": {"restricted": required},
                "profile_indices": indices,
                "witness": domain.rows[indices[0]],
            }


def scope_findings(reading, compiled, routes, clauses, domain):
    original = domain.table(author.compose(compiled))
    for declared, barrier in zip(reading.barriers, compiled.barriers, strict=True):
        if barrier.scope is not None or set(declared.when.terms) != {"restricted"}:
            continue
        anchors = set(declared.when.sentence_ids) | set(declared.scope.sentence_ids)
        if len(anchors) != 1:
            continue
        (origin,) = anchors
        restriction = declared.when.terms["restricted"]
        clause = clauses.get(origin)
        if clause is None or clause.terms["restricted"] == restriction:
            continue
        without = replace(
            compiled, barriers=tuple(item for item in compiled.barriers if item.key != barrier.key)
        )
        for label, grant, other in routes:
            if label == origin or other.terms["restricted"] != restriction:
                continue
            admitted = domain.table(prior.effective_route(without, grant))
            indices = [
                i
                for i, (old, new, facts) in enumerate(
                    zip(original, admitted, domain.rows, strict=True)
                )
                if new
                and not old
                and ("edit" if facts["edit"] else "read") in other.actions
                and all(facts[field] == value for field, value in other.terms.items())
            ]
            if indices:
                yield {
                    "code": "local_document_barrier_applied_globally",
                    "barrier": barrier.key,
                    "sentence": origin,
                    "grant": grant.key,
                    "independent_sentence": label,
                    "profile_indices": indices,
                    "witness": domain.rows[indices[0]],
                }


def inspect(reading, inventory):
    clauses, exceptions, uncertain_denials = source_clauses(inventory)
    labels = "\n".join(map(reader.anchor, inventory))
    compiled = reader.compile_reading(reading, reading.name, inventory, labels)
    domain = cedar_domain()
    routes = []
    for declared, grant in zip(reading.grants, compiled.grants, strict=True):
        label = declared.when.sentence_ids[0]
        if label in clauses:
            routes.append((label, grant, clauses[label]))
    findings = []
    for label, grant, clause in routes:
        effective = domain.table(prior.effective_route(compiled, grant))
        findings.extend(document_findings(effective, domain, label, grant, clause, exceptions))
    if not uncertain_denials:
        findings.extend(scope_findings(reading, compiled, routes, clauses, domain))
    return {
        "protocol": PROTOCOL,
        "parsed_grant_sentences": sorted(clauses),
        "matched_routes": [grant.key for _, grant, _ in routes],
        "possible_exceptions": exceptions,
        "unresolved_document_prohibitions": uncertain_denials,
        "findings": findings,
    }


def admit(raw, packet):
    """Preserve prior admission, adding any source-grounded scope findings."""
    base = prior.admit(raw, packet)
    if base["status"] == "abstain":
        return base | {"scoped_source_guard": {"protocol": PROTOCOL, "status": "no_candidate"}}
    reading = reader.Reading.model_validate(base["reply"]["reading"])
    report = inspect(reading, base["source_spans"])
    additions = [item for item in report["findings"] if item not in base["findings"]]
    result = base | {"scoped_source_guard": report}
    if not additions:
        return result
    if base["status"] == "accepted":
        result["unchecked"] = {"status": "accepted", "formula": result.pop("formula")}
    return result | {"status": "flagged", "findings": [*base["findings"], *additions]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("reply", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, admit(args.reply.read_bytes(), read(args.packet)))


if __name__ == "__main__":
    main()
