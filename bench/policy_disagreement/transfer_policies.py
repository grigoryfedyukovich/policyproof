"""Fresh, reserved Cedar families for the R7.7 transfer comparison."""

from dataclasses import dataclass

from app.verifier.cedar import CedarRevision, compare_cedar_revisions

from bench.policy_authoring_feedback.logic import formula

from .fresh_trial import CEDAR, profile, selected_cases, split_rows
from .mutations import expr_data
from .witness import cedar_domain


@dataclass(frozen=True)
class Family:
    source: str
    cedar: str
    reviewed: str
    scope_sentence: str
    withdrawal_scope: str


FAMILIES = {
    "atlas-vault": Family(
        "An approved requester or the owner can read. An owner who is also a member can edit. "
        "Deny a request without a grant.\n\n"
        "A restricted document also requires member status for reading. "
        "During suspension, only an approved read of an unrestricted document can retain a grant.",
        """
permit(principal, action == Action::"read", resource)
    when { context.approved || resource.owner == principal };
permit(principal, action == Action::"edit", resource)
    when { resource.owner == principal && principal.member };
forbid(principal, action == Action::"read", resource)
    when { resource.restricted && !principal.member };
forbid(principal, action, resource)
    when { principal.suspended }
    unless { action == Action::"read" && context.approved && !resource.restricted };
""",
        "((not edit and (approved or owner)) or (edit and owner and member)) "
        "and (edit or not restricted or member) "
        "and (not suspended or (not edit and approved and not restricted))",
        "A restricted document also requires member status for reading.",
        "not edit and restricted and not member",
    ),
    "braid-index": Family(
        "A member can read, and a nonmember can read with temporary approval. A nonmember "
        "owner can edit with temporary approval. All other requests are denied.\n\n"
        "The edit grant for a restricted document additionally requires the absence of approval. "
        "A suspended requester can retain an existing grant for reading only if they own the document.",
        """
permit(principal, action == Action::"read", resource)
    when { principal.member || context.approved };
permit(principal, action == Action::"edit", resource)
    when { !principal.member && resource.owner == principal && context.approved };
forbid(principal, action == Action::"edit", resource)
    when { resource.restricted && context.approved };
forbid(principal, action, resource)
    when { principal.suspended }
    unless { action == Action::"read" && resource.owner == principal };
""",
        "((not edit and (member or approved)) "
        "or (edit and not member and owner and approved and not restricted)) "
        "and (not suspended or (not edit and owner))",
        "The edit grant for a restricted document additionally requires the absence of approval.",
        "edit and restricted and approved",
    ),
    "caliper-register": Family(
        "A nonmember may read an unrestricted document, and a member may read their own "
        "document of either category. A requester can edit if they have temporary approval "
        "and are a member or own the document. Deny by default.\n\n"
        "Members editing restricted documents also need ownership. "
        "Suspended requesters cannot edit and can retain their reading grant only with approval.",
        """
permit(principal, action == Action::"read", resource)
    when { (!principal.member && !resource.restricted) ||
           (principal.member && resource.owner == principal) };
permit(principal, action == Action::"edit", resource)
    when { context.approved && (principal.member || resource.owner == principal) };
forbid(principal, action == Action::"edit", resource)
    when { resource.restricted && principal.member && resource.owner != principal };
forbid(principal, action, resource)
    when { principal.suspended && (action == Action::"edit" || !context.approved) };
""",
        "((not edit and ((not member and not restricted) or (member and owner))) "
        "or (edit and approved and (member or owner) and (not restricted or not member or owner))) "
        "and (not suspended or (not edit and approved))",
        "Members editing restricted documents also need ownership.",
        "member and edit and restricted and not owner",
    ),
    "drift-ledger": Family(
        "An owner can read unless suspended, and an approved member can read regardless of "
        "suspension. A member can edit their own unrestricted document, and an active requester "
        "can edit a restricted document with approval. Other requests have no grant.\n\n"
        "On restricted documents the read grant additionally requires ownership or the combination "
        "of membership and approval. Suspension cancels every editing grant.",
        """
permit(principal, action == Action::"read", resource)
    when { (resource.owner == principal && !principal.suspended) ||
           (principal.member && context.approved) };
permit(principal, action == Action::"edit", resource)
    when { (principal.member && resource.owner == principal && !resource.restricted) ||
           (!principal.suspended && resource.restricted && context.approved) };
forbid(principal, action == Action::"read", resource)
    when { resource.restricted && resource.owner != principal }
    unless { principal.member && context.approved };
forbid(principal, action == Action::"edit", resource)
    when { principal.suspended };
""",
        "(not edit and ((owner and not suspended) or (member and approved)) "
        "and (not restricted or owner or (member and approved))) "
        "or (edit and not suspended and ((member and owner and not restricted) or (restricted and approved)))",
        "Suspension cancels every editing grant.",
        "edit and suspended",
    ),
    "ember-gallery": Family(
        "Read access is granted to anyone who has temporary approval, or to an owner of "
        "an unrestricted document. Editing requires membership and either ownership or approval. "
        "No grant applies by default.\n\n"
        "Ownership is mandatory for edits to restricted documents. A suspended owner with "
        "approval can still read a document if the reading grant applies. Suspension cancels "
        "all other access.",
        """
permit(principal, action == Action::"read", resource)
    when { context.approved || (resource.owner == principal && !resource.restricted) };
permit(principal, action == Action::"edit", resource)
    when { principal.member && (resource.owner == principal || context.approved) };
forbid(principal, action == Action::"edit", resource)
    when { resource.restricted && resource.owner != principal };
forbid(principal, action, resource)
    when { principal.suspended }
    unless { action == Action::"read" && resource.owner == principal && context.approved };
""",
        "((not edit and (approved or (owner and not restricted))) "
        "or (edit and member and (owner or approved) and (not restricted or owner))) "
        "and (not suspended or (not edit and owner and approved))",
        "Ownership is mandatory for edits to restricted documents.",
        "edit and restricted and not owner",
    ),
    "folio-exchange": Family(
        "On any document, an owner can read and an approved member can edit. A nonowner can "
        "read when the document is unrestricted and they are a member. Deny without a grant.\n\n"
        "A restricted document also requires owner status for editing. Only an approved "
        "unrestricted read by a member can retain permission during suspension.",
        """
permit(principal, action == Action::"read", resource)
    when { resource.owner == principal || (principal.member && !resource.restricted) };
permit(principal, action == Action::"edit", resource)
    when { principal.member && context.approved };
forbid(principal, action == Action::"edit", resource)
    when { resource.restricted && resource.owner != principal };
forbid(principal, action, resource)
    when { principal.suspended }
    unless { action == Action::"read" && context.approved && principal.member && !resource.restricted };
""",
        "((not edit and (owner or (member and not restricted))) "
        "or (edit and member and approved and (not restricted or owner))) "
        "and (not suspended or (not edit and approved and member and not restricted))",
        "A restricted document also requires owner status for editing.",
        "edit and restricted and not owner",
    ),
    "glass-archive": Family(
        "Membership grants reading on unrestricted documents and ownership grants reading on "
        "restricted documents. Nonmembers may edit with approval. Members may edit their own "
        "documents without approval. No other edit grant applies.\n\n"
        "A restricted file may be edited only with approval, even by its owner. "
        "Suspension rules out editing. Reading by a suspended requester requires an existing "
        "grant and either ownership or approval.",
        """
permit(principal, action == Action::"read", resource)
    when { (principal.member && !resource.restricted) ||
           (resource.owner == principal && resource.restricted) };
permit(principal, action == Action::"edit", resource)
    when { (!principal.member && context.approved) ||
           (principal.member && resource.owner == principal) };
forbid(principal, action == Action::"edit", resource)
    when { principal.suspended || (resource.restricted && !context.approved) };
forbid(principal, action == Action::"read", resource)
    when { principal.suspended && !context.approved && resource.owner != principal };
""",
        "(not edit and ((member and not restricted) or (owner and restricted)) "
        "and (not suspended or owner or approved)) "
        "or (edit and ((not member and approved) or (member and owner)) "
        "and not suspended and (not restricted or approved))",
        "A restricted file may be edited only with approval, even by its owner.",
        "edit and restricted and not approved",
    ),
    "hearth-catalog": Family(
        "An unrestricted read is granted to a member or an approved nonmember. A restricted "
        "read is granted to a member or the owner. An edit is granted when ownership and "
        "temporary approval both hold. Deny other requests.\n\n"
        "Suspension forbids members from editing or reading unless the member is reading "
        "their own document with approval. Suspension also cancels edits by nonmembers.",
        """
permit(principal, action == Action::"read", resource)
    when { principal.member || (!resource.restricted && context.approved) ||
           (resource.restricted && resource.owner == principal) };
permit(principal, action == Action::"edit", resource)
    when { resource.owner == principal && context.approved };
forbid(principal, action, resource)
    when { principal.suspended && principal.member }
    unless { action == Action::"read" && resource.owner == principal && context.approved };
forbid(principal, action == Action::"edit", resource)
    when { principal.suspended && !principal.member };
""",
        "((not edit and (member or (not restricted and approved) or (restricted and owner))) "
        "or (edit and owner and approved)) "
        "and (not suspended or (not edit and (not member or (owner and approved))))",
        "Suspension forbids members from editing or reading unless the member is "
        "reading their own document with approval.",
        "suspended and member and not (not edit and owner and approved)",
    ),
}


def qualified_panel(binary=CEDAR):
    domain = cedar_domain()
    sources, guards, held_out, cases, manual = {}, {}, {}, {}, {}
    for key, family in FAMILIES.items():
        guard, reserved = split_rows(domain.rows, f"r7.7/{key}")
        reviewed = formula(family.reviewed, domain.fields)
        revision = CedarRevision(family.cedar.encode(), reviewed)
        receipt = compare_cedar_revisions(revision, revision, cedar=binary)
        if receipt.decisions_checked != 128 or receipt.classification != "equivalent":
            raise ValueError(f"independent Cedar qualification failed for {key}")
        permits = set(receipt.before_allowed)
        truth = [profile(row, domain) in permits for row in domain.rows]
        sources[key] = {"source": family.source, "guard": guard, "reserved": reserved}
        guards[key] = {str(i): truth[i] for i in guard}
        held_out[key] = {
            "rows": {str(i): truth[i] for i in reserved},
            "reviewed": expr_data(reviewed),
            "cedar_sha256": receipt.sha256,
        }
        cases.update(selected_cases(key, domain.rows, reserved))
        manual[key] = {
            "citation": {"clause_id": "source:p0002", "excerpt": family.scope_sentence},
            "expression": expr_data(formula(family.withdrawal_scope, domain.fields)),
        }
    return {
        "sources.json": sources,
        "guard.json": guards,
        "hidden-reference.json": held_out,
        "case-custody.json": cases,
        "manual-scopes.json": manual,
    }
