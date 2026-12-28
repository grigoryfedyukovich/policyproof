"""Fresh synthetic source families and independently executable Cedar references."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Family:
    source: str
    cedar: str
    reviewed: str


FAMILIES = {
    "loan-desk": Family(
        "Deny requests without a grant. A read request qualifies if exactly one of membership "
        "and ownership holds. An edit request qualifies if the requester is a member and has "
        "temporary approval, regardless of ownership.\n\n"
        "A restricted document also requires owner status for reading. A suspended requester "
        "is denied for editing and for any access to a restricted document. Unrestricted "
        "reading is still available during suspension when temporary approval is present and "
        "the ordinary reading requirement is met.",
        """
permit(principal, action == Action::"read", resource)
    when { principal.member != (resource.owner == principal) };
permit(principal, action == Action::"edit", resource)
    when { principal.member && context.approved };
forbid(principal, action == Action::"read", resource)
    when { resource.restricted && resource.owner != principal };
forbid(principal, action, resource)
    when { principal.suspended && (action == Action::"edit" || resource.restricted || !context.approved) };
""",
        "((not edit and ((member and not owner) or (owner and not member))) "
        "or (edit and member and approved)) "
        "and (edit or not restricted or owner) "
        "and (not suspended or (not edit and not restricted and approved))",
    ),
    "incident-recovery": Family(
        "Start with default denial. A document owner may read. An owner may edit an unrestricted "
        "document. A nonowner may read if membership or temporary approval is present.\n\n"
        "For a restricted document, anyone other than the owner must have membership and "
        "temporary approval. Deny all access during suspension except an approved read by the "
        "owner of a restricted document. Neither exception creates a new grant.",
        """
permit(principal, action == Action::"read", resource)
    when { resource.owner == principal || principal.member || context.approved };
permit(principal, action == Action::"edit", resource)
    when { resource.owner == principal && !resource.restricted };
forbid(principal, action, resource)
    when { resource.restricted && resource.owner != principal }
    unless { principal.member && context.approved };
forbid(principal, action, resource)
    when { principal.suspended }
    unless { action == Action::"read" && resource.owner == principal && resource.restricted && context.approved };
""",
        "((not edit and (owner or member or approved)) or (edit and owner and not restricted)) "
        "and (not restricted or owner or (member and approved)) "
        "and (not suspended or (not edit and owner and restricted and approved))",
    ),
    "exhibit-workbench": Family(
        "A member may read an unrestricted document. A nonmember owner may read a restricted "
        "document with temporary approval. A member may edit if they own the document or have "
        "temporary approval. No other grants apply.\n\n"
        "An owner is forbidden to edit a restricted document, even with approval. Suspension "
        "forbids every edit and any read without approval. Approval only removes that "
        "suspension restriction for reading that already qualifies.",
        """
permit(principal, action == Action::"read", resource)
    when { principal.member && !resource.restricted };
permit(principal, action == Action::"read", resource)
    when { !principal.member && resource.owner == principal && resource.restricted && context.approved };
permit(principal, action == Action::"edit", resource)
    when { principal.member && (resource.owner == principal || context.approved) };
forbid(principal, action == Action::"edit", resource)
    when { resource.owner == principal && resource.restricted };
forbid(principal, action, resource)
    when { principal.suspended && (action == Action::"edit" || !context.approved) };
""",
        "((not edit and ((member and not restricted) or "
        "(not member and owner and restricted and approved))) "
        "or (edit and member and (owner or approved))) "
        "and not (edit and owner and restricted) and (not suspended or (not edit and approved))",
    ),
    "release-window": Family(
        "Reading is granted if membership or temporary approval holds. Editing is granted "
        "only to a document owner who is not a member. Requests without a grant are denied.\n\n"
        "On restricted documents the read grant additionally requires ownership or the "
        "combination of membership and approval. The edit grant for a restricted document "
        "additionally requires the absence of approval. Suspension forbids members from "
        "editing or reading unless the member is reading their own document with approval. "
        "Suspension forbids every nonmember edit, including one with approval. Nonmember "
        "reading has no special suspension rule.",
        """
permit(principal, action == Action::"read", resource)
    when { principal.member || context.approved };
permit(principal, action == Action::"edit", resource)
    when { resource.owner == principal && !principal.member };
forbid(principal, action == Action::"read", resource)
    when { resource.restricted && resource.owner != principal }
    unless { principal.member && context.approved };
forbid(principal, action == Action::"edit", resource)
    when { resource.restricted && context.approved };
forbid(principal, action, resource)
    when { principal.suspended && principal.member }
    unless { action == Action::"read" && resource.owner == principal && context.approved };
forbid(principal, action == Action::"edit", resource)
    when { principal.suspended && !principal.member };
""",
        "((not edit and (member or approved) and (not restricted or owner or (member and approved))) "
        "or (edit and owner and not member and not (restricted and approved))) "
        "and (not suspended or (not edit and (not member or (owner and approved))))",
    ),
    "apprentice-bench": Family(
        "Start with default denial. Reading is granted to a requester who is both a member and "
        "an owner, or to a nonmember who has temporary approval. Editing is granted if "
        "exactly one of membership and ownership holds and the requester has temporary approval.\n\n"
        "For a restricted document the equivalent-role cases are denied: both member and owner "
        "or neither member nor owner. The exception for reading by a member who owns the "
        "document requires approval. Suspension blocks all access except reading an unrestricted "
        "document by a nonmember who already qualifies.",
        """
permit(principal, action == Action::"read", resource)
    when { (principal.member && resource.owner == principal) || (!principal.member && context.approved) };
permit(principal, action == Action::"edit", resource)
    when { principal.member != (resource.owner == principal) && context.approved };
forbid(principal, action, resource)
    when { resource.restricted && principal.member == (resource.owner == principal) }
    unless { action == Action::"read" && principal.member && resource.owner == principal && context.approved };
forbid(principal, action, resource)
    when { principal.suspended }
    unless { action == Action::"read" && !resource.restricted && !principal.member };
""",
        "((not edit and ((member and owner) or (not member and approved))) "
        "or (edit and ((member and not owner) or (owner and not member)) and approved)) "
        "and (not restricted or (member and not owner) or (owner and not member) "
        "or (not edit and member and owner and approved)) "
        "and (not suspended or (not edit and not restricted and not member))",
    ),
    "handoff-office": Family(
        "Members may read. A nonmember may read if they own the document and have approval. "
        "Members may edit their own documents. An approved nonowner may edit regardless of "
        "membership. No other grants apply.\n\n"
        "On a restricted document, deny nonowner reads unless the requester has both membership "
        "and approval, and deny every edit without approval. Owners editing restricted "
        "documents also need membership. Suspension denies all reads, and it denies edits "
        "unless the document is unrestricted and the requester has approval.",
        """
permit(principal, action == Action::"read", resource)
    when { principal.member || (resource.owner == principal && context.approved) };
permit(principal, action == Action::"edit", resource)
    when { (principal.member && resource.owner == principal) || (context.approved && resource.owner != principal) };
forbid(principal, action == Action::"read", resource)
    when { resource.restricted && resource.owner != principal }
    unless { principal.member && context.approved };
forbid(principal, action == Action::"edit", resource)
    when { resource.restricted && (!context.approved || (resource.owner == principal && !principal.member)) };
forbid(principal, action, resource)
    when { principal.suspended }
    unless { action == Action::"edit" && !resource.restricted && context.approved };
""",
        "((not edit and (member or (owner and approved)) "
        "and (not restricted or owner or (member and approved))) "
        "or (edit and ((member and owner) or (approved and not owner)) "
        "and (not restricted or (approved and (not owner or member))))) "
        "and (not suspended or (edit and not restricted and approved))",
    ),
    "quarantine-release": Family(
        "Temporary approval selects a different set of grants. Without approval, members may "
        "read and owners may edit. With approval, nonowners may read and members may edit if "
        "they do not own the document. Use only the grants for the actual approval state.\n\n"
        "Restricted documents deny editing and allow reading only for an approved member. "
        "Suspension denies all requests except an approved read on an unrestricted document. "
        "These exceptions never create a grant. Default deny applies.",
        """
permit(principal, action == Action::"read", resource)
    when { (!context.approved && principal.member) || (context.approved && resource.owner != principal) };
permit(principal, action == Action::"edit", resource)
    when { (!context.approved && resource.owner == principal) ||
           (context.approved && principal.member && resource.owner != principal) };
forbid(principal, action, resource)
    when { resource.restricted }
    unless { action == Action::"read" && context.approved && principal.member };
forbid(principal, action, resource)
    when { principal.suspended }
    unless { action == Action::"read" && context.approved && !resource.restricted };
""",
        "((not edit and ((not approved and member) or (approved and not owner))) "
        "or (edit and ((not approved and owner) or (approved and member and not owner)))) "
        "and (not restricted or (not edit and approved and member)) "
        "and (not suspended or (not edit and approved and not restricted))",
    ),
    "workroom-rotation": Family(
        "A member may read their own document. An approved requester may read a document they "
        "do not own. Editing is granted to an owner who is a member or an approved nonmember. "
        "A nonowner never has an edit grant.\n\n"
        "Restricted documents are denied unless the requester is a member or both owns the "
        "document and has approval. A suspended requester may use a qualifying read grant "
        "only on a restricted document they own and have approval for. All other requests "
        "during suspension are denied. Default deny applies.",
        """
permit(principal, action == Action::"read", resource)
    when { (principal.member && resource.owner == principal) || (context.approved && resource.owner != principal) };
permit(principal, action == Action::"edit", resource)
    when { resource.owner == principal && (principal.member || context.approved) };
forbid(principal, action, resource)
    when { resource.restricted }
    unless { principal.member || (resource.owner == principal && context.approved) };
forbid(principal, action, resource)
    when { principal.suspended }
    unless { action == Action::"read" && resource.restricted && resource.owner == principal && context.approved };
""",
        "((not edit and ((member and owner) or (approved and not owner))) "
        "or (edit and owner and (member or approved))) "
        "and (not restricted or member or (owner and approved)) "
        "and (not suspended or (not edit and restricted and owner and approved))",
    ),
}
