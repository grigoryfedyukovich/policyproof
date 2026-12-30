"""Distinguish either-category grants, local limits and overriding prohibitions."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from . import r88_reader_contract as reader
from . import r89_grant_qualifier_guard as qualifier
from . import r89_scoped_source_guard as prior
from .study import read, write
from .witness import cedar_domain

PROTOCOL = "policyproof-r89-scoped-source-guard-v2"
ANY_DOCUMENT = re.compile(
    r"\b(?:any |either (?:category|kind|type) of |(?:restricted or unrestricted|"
    r"unrestricted or restricted|both restricted and unrestricted) )"
    r"(?P<noun>documents?|records?|items?|files?)\b",
    re.IGNORECASE,
)
SEPARATE_GRANT = re.compile(
    r"\s+(?:through|under|via)\s+(?:a separate|an independent)\s+(?:grant|route|lane)$",
    re.IGNORECASE,
)
NEUTRAL_QUALIFIER = re.compile(
    r",\s+regardless of (?:approval|which grant applies|the document or approval)$",
    re.IGNORECASE,
)
SUSPENSION_DENIAL = re.compile(
    r"Suspension (?:denies|prohibits) (?:(?:all|every) (?:access|requests?)|access on (?:all|every) routes?)",
    re.IGNORECASE,
)
OVERRIDDEN_DOCUMENT = re.compile(
    r"(?:Every grant is|All grants are) overridden on an? "
    r"(?P<document>restricted|unrestricted) request when the requester is suspended",
    re.IGNORECASE,
)
OVERRIDDEN_ACTION = re.compile(
    r"(?:Every grant is|All grants are) overridden when a suspended requester tries to "
    r"(?P<action>read|edit)",
    re.IGNORECASE,
)
DENIED_SUSPENDED_ROLE = re.compile(
    r"Every request by a suspended (?P<role>member|nonmember|owner|nonowner) is denied",
    re.IGNORECASE,
)
CONDITIONED_DOCUMENT_DENIALS = (
    re.compile(
        r"All (?P<approval>approved|unapproved) requests to (?P<document>restricted|unrestricted) "
        r"documents? are (?:denied|forbidden|prohibited) (?:while|when|whenever) the requester is suspended",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:Across|Under) (?:all|every) grants?, an? (?P<document>restricted|unrestricted) request "
        r"(?P<approval>with|without) approval is (?:denied|forbidden|prohibited) "
        r"(?:while|when|whenever) the requester is suspended",
        re.IGNORECASE,
    ),
)


def either_category_grant(text):
    """Reuse the complete grant grammar without adding a document prerequisite."""
    clause = SEPARATE_GRANT.sub("", text.strip().removesuffix("."))
    normalized, count = ANY_DOCUMENT.subn(r"unrestricted \g<noun>", clause)
    grant = prior.parse_grant(normalized) if count == 1 else None
    if grant is None:
        return None
    return prior.GrantClause(
        grant.actions, {key: value for key, value in grant.terms.items() if key != "restricted"}
    )


def global_prohibition(text):
    """Recognize complete overriding denial clauses with explicit Boolean conditions."""
    clause = NEUTRAL_QUALIFIER.sub("", text.strip().removesuffix("."))
    if SUSPENSION_DENIAL.fullmatch(clause):
        return {"suspended": True}
    if match := OVERRIDDEN_DOCUMENT.fullmatch(clause):
        return {"restricted": match["document"].lower() == "restricted", "suspended": True}
    if match := OVERRIDDEN_ACTION.fullmatch(clause):
        return {"edit": match["action"].lower() == "edit", "suspended": True}
    if match := DENIED_SUSPENDED_ROLE.fullmatch(clause):
        role = match["role"].lower()
        return {"suspended": True, role.removeprefix("non"): not role.startswith("non")}
    for pattern in CONDITIONED_DOCUMENT_DENIALS:
        if match := pattern.fullmatch(clause):
            return {
                "restricted": match["document"].lower() == "restricted",
                "approved": match["approval"].lower() in {"approved", "with"},
                "suspended": True,
            }
    return None


def surviving_scope_findings(findings, prohibitions, domain):
    """Keep only counterfactual permits outside the source's overriding prohibitions."""
    for finding in findings:
        indices = [
            index
            for index in finding["profile_indices"]
            if not any(
                all(domain.rows[index][key] == value for key, value in terms.items())
                for terms in prohibitions.values()
            )
        ]
        if indices:
            yield finding | {"profile_indices": indices, "witness": domain.rows[indices[0]]}


def inspect(reading, inventory):
    qualified, exceptions, unresolved = prior.source_clauses(inventory)
    either = {}
    prohibitions = {}
    for key, row in inventory.items():
        if grant := either_category_grant(row["text"]):
            either[key] = grant
        if prohibition := global_prohibition(row["text"]):
            prohibitions[key] = prohibition
    exceptions = [item for item in exceptions if item["sentence"] not in prohibitions]
    unresolved = [key for key in unresolved if key not in prohibitions]

    labels = "\n".join(map(reader.anchor, inventory))
    compiled = reader.compile_reading(reading, reading.name, inventory, labels)
    domain = cedar_domain()
    routes = []
    findings = []
    for declared, grant in zip(reading.grants, compiled.grants, strict=True):
        label = declared.when.sentence_ids[0]
        if clause := qualified.get(label):
            effective = domain.table(qualifier.effective_route(compiled, grant))
            findings.extend(
                prior.document_findings(effective, domain, label, grant, clause, exceptions)
            )
            routes.append((label, grant, clause))
        elif clause := either.get(label):
            # These category-specific rows are witness hypotheses only. The
            # submitted grant stays intact and has no fixed document qualifier.
            routes.extend(
                (
                    label,
                    grant,
                    prior.GrantClause(clause.actions, clause.terms | {"restricted": category}),
                )
                for category in (False, True)
            )
    if not unresolved:
        scope = prior.scope_findings(reading, compiled, routes, qualified, domain)
        findings.extend(surviving_scope_findings(scope, prohibitions, domain))
    return {
        "protocol": PROTOCOL,
        "either_category_grant_sentences": sorted(either),
        "overriding_prohibitions": prohibitions,
        "possible_waivers": exceptions,
        "unresolved_document_prohibitions": unresolved,
        "findings": findings,
    }


def admit(raw, packet):
    """Add source-scope findings while retaining the original compiled candidate."""
    base = prior.admit(raw, packet)
    if base["status"] == "abstain":
        return base | {"scoped_source_guard_v2": {"protocol": PROTOCOL, "status": "no_candidate"}}
    reading = reader.Reading.model_validate(base["reply"]["reading"])
    report = inspect(reading, base["source_spans"])
    additions = [item for item in report["findings"] if item not in base["findings"]]
    result = base | {"scoped_source_guard_v2": report}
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
