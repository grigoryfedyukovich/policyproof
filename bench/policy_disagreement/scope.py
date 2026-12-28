"""Extract conservative Cedar scopes from recognized, cited source clauses."""

from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

from app.dsl.ast import Expr, SourceRef

from bench.policy_authoring_feedback.logic import formula

from .authoring import Citation, clauses_for, resolve

type Direction = Literal["withdrawals", "additions", "both"]
RESTRICTED_EQUAL = (
    "For a restricted document the equivalent-role cases are denied: "
    "both member and owner or neither member nor owner."
)
OWNER_READ_EXCEPTION = (
    "The exception for reading by a member who owns the document requires approval."
)
DOCUMENT = {"restricted": "restricted", "unrestricted": "not restricted"}
ACTION = {"read": "not edit", "reading": "not edit", "edit": "edit", "editing": "edit"}
ROLE = {"ownership": "owner", "membership": "member", "owner": "owner", "member": "member"}

REQUIRES_ROLE = re.compile(
    r"A (restricted|unrestricted) document also requires (owner|member) status for (reading|editing)\."
)
REQUIRES_COMBINATION = re.compile(
    r"On (restricted|unrestricted) documents the (read|edit) grant additionally requires "
    r"(ownership|membership) or the combination of (ownership|membership) and approval\."
)
REQUIRES_APPROVAL_STATE = re.compile(
    r"The (edit|read) grant for a (restricted|unrestricted) document additionally requires "
    r"the (absence|presence) of approval\."
)
ROLE_NEEDS_ROLE = re.compile(
    r"(Owners|Members) (editing|reading) (restricted|unrestricted) documents also need "
    r"(membership|ownership)\."
)
SUSPENSION_EXCEPTION = re.compile(
    r"Suspension blocks all access except (reading|editing) an? (restricted|unrestricted) "
    r"document by a (nonmember|member) who already qualifies\."
)
EXCLUSIVE_EDITOR = re.compile(
    r"(Editing|Reading) is granted only to a document owner who is (not )?a member\."
)
SUSPENSION_MEMBERS = (
    "Suspension forbids members from editing or reading unless the member is "
    "reading their own document with approval."
)


@dataclass(frozen=True)
class Scope:
    expression: Expr
    direction: Direction
    extraction: str
    rule: str
    source_sha256: str
    citation: Citation
    provenance: tuple[SourceRef, ...]


def _match(excerpt, clause):
    """Return scope from the cited sentence and required adjacent source alone."""
    if excerpt == RESTRICTED_EQUAL:
        if clause.count(OWNER_READ_EXCEPTION) != 1:
            return None
        return (
            "restricted and member == owner and not (not edit and member and owner and approved)",
            "restricted_equal_roles",
            OWNER_READ_EXCEPTION,
        )
    if match := REQUIRES_ROLE.fullmatch(excerpt):
        document, role, action = match.groups()
        return (
            f"({DOCUMENT[document]}) and ({ACTION[action]}) and not {ROLE[role]}",
            "role_requirement",
            None,
        )
    if match := REQUIRES_COMBINATION.fullmatch(excerpt):
        document, action, direct, alternative = match.groups()
        return (
            f"({DOCUMENT[document]}) and ({ACTION[action]}) "
            f"and not ({ROLE[direct]} or ({ROLE[alternative]} and approved))",
            "combined_role_requirement",
            None,
        )
    if match := REQUIRES_APPROVAL_STATE.fullmatch(excerpt):
        action, document, state = match.groups()
        disallowed = "approved" if state == "absence" else "not approved"
        return (
            f"({ACTION[action]}) and ({DOCUMENT[document]}) and ({disallowed})",
            "approval_requirement",
            None,
        )
    if match := ROLE_NEEDS_ROLE.fullmatch(excerpt):
        subject, action, document, requirement = match.groups()
        role = "owner" if subject == "Owners" else "member"
        return (
            f"{role} and ({ACTION[action]}) and ({DOCUMENT[document]}) and not {ROLE[requirement]}",
            "additional_role_requirement",
            None,
        )
    if match := SUSPENSION_EXCEPTION.fullmatch(excerpt):
        action, document, role = match.groups()
        condition = "member" if role == "member" else "not member"
        return (
            f"suspended and not (({ACTION[action]}) and ({DOCUMENT[document]}) and ({condition}))",
            "suspension_with_access_exception",
            None,
        )
    if match := EXCLUSIVE_EDITOR.fullmatch(excerpt):
        action, negative = match.groups()
        required = "not member" if negative else "member"
        return (
            f"({ACTION[action.lower()]}) and not (owner and ({required}))",
            "necessary_edit_roles",
            None,
        )
    if excerpt == SUSPENSION_MEMBERS:
        return (
            "suspended and member and not (not edit and owner and approved)",
            "member_suspension_override",
            None,
        )
    return None


def extract_scope(source: str, raw_citation: dict, fields: dict[str, type]) -> Scope | None:
    """Admit only a closed, pattern-supported withdrawal scope."""
    citation = Citation.model_validate(raw_citation)
    documents = {"source": source}
    clauses = clauses_for(documents)
    span = resolve(citation, clauses, documents)
    parsed = _match(citation.excerpt, clauses[citation.clause_id].text)
    if parsed is None:
        return None
    condition, rule, companion = parsed
    support = (span,)
    if companion is not None:
        support += (
            resolve(Citation(clause_id=citation.clause_id, excerpt=companion), clauses, documents),
        )
    return Scope(
        formula(condition, fields),
        "withdrawals",
        "clause_pattern",
        rule,
        sha256(source.encode()).hexdigest(),
        citation,
        support,
    )


def apprentice_read_control(pattern: Scope, fields: dict[str, type]) -> Scope | None:
    """A manually specified, narrower regression control for the exposed R6 family."""
    if pattern.rule != "restricted_equal_roles":
        return None
    return Scope(
        formula("restricted and not edit and not member and not owner", fields),
        "withdrawals",
        "manual_control",
        "apprentice_restricted_nonmember_read",
        pattern.source_sha256,
        pattern.citation,
        pattern.provenance,
    )
