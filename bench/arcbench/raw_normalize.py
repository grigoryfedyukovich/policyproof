"""Normalisation of raw model envelopes and symbol collection."""

from __future__ import annotations

from typing import Any

from . import phase2_coerce

# Allowed top-level fields on formalize IR objects (ast.Rule / decls / fragments).
# Models often add description/notes/comment; extra="forbid" rejects them.
_RULE_FIELDS = frozenset({
    "rule_id", "name", "guard", "exceptions", "assertion",
    "provenance", "review_status", "author",
})
_SYMBOL_DECL_FIELDS = frozenset({
    "kind", "symbol_id", "name", "sort", "description", "bounds",
    "aliases", "provenance", "status",
})
_ENUM_DECL_FIELDS = frozenset({
    "kind", "enum_id", "name", "members", "provenance",
})
_GROUP_DECL_FIELDS = frozenset({
    "kind", "group_id", "name", "attributes", "description", "provenance", "status",
})
_UNSUPPORTED_FIELDS = frozenset({"text", "reason", "provenance"})
_AMBIGUITY_FIELDS = frozenset({
    "ambiguity_id", "message", "blocking", "provenance",
})


def _strip_unknown(obj: dict[str, Any], allowed: frozenset[str]) -> None:
    for key in list(obj.keys()):
        if key not in allowed:
            obj.pop(key)


def _bare_unsupported_fragment_shape(raw_dict: dict[str, Any]) -> dict[str, str] | None:
    """Detect a response that's just {"text"/"fragment": ..., "reason": ...}
    at the top level instead of a full envelope.

    When the scenario compiler can't map
    anything in the text to the policy vocabulary, it sometimes reports why
    in exactly the shape Phase 1's own unsupported_fragments entries use
    (this is already tolerated *inside* unsupported_fragments via the
    "fragment"->"text" patch in _normalize_raw -- this is the same model
    quirk surfacing at the top level instead of nested).

    IMPORTANT: this is diagnostic-only. It exists to turn a confusing wall
    of 7 unrelated "field required" Pydantic errors into one clear message
    -- it must NOT be used to synthesize a placeholder envelope that
    proceeds to verification. _BenchPremiseEnvelope has no "matched"/
    abstain flag; premise_envelope.premise is taken as-is straight into
    the Z3 entailment check with no guard. A placeholder bool_value=False
    premise would make "Rules ∧ FALSE ⊨ Conclusion" vacuously entailed for
    *any* conclusion -- a new, systematic false-positive class, which is
    exactly what this whole round of fixes has been about closing. The
    caller still aborts the item exactly as before; only the error message
    changes.

    Returns {"text": ..., "reason": ...} when the shape matches, else None.
    """
    text = raw_dict.get("text") or raw_dict.get("fragment")
    if not isinstance(text, str) or not text.strip():
        return None
    other_keys = set(raw_dict) - {"text", "fragment", "reason"}
    if other_keys:
        return None
    return {"text": text, "reason": raw_dict.get("reason", "") or ""}


def _normalize_raw(raw: dict[str, Any], fallback_text: str = "") -> dict[str, Any]:
    """Patch known model quirks in-place before Pydantic validation.

    - unsupported_fragments: model sometimes uses "fragment" instead of "text"
    - claims: model sometimes omits the required "source_text" field
    - Expr nodes: model sometimes uses expr/operand/inner/lhs/rhs instead of arg/left/right
    - rules/decls: model sometimes adds description/notes (not in AST)
    """
    for uf in raw.get("unsupported_fragments", []):
        if not isinstance(uf, dict):
            continue
        if "fragment" in uf and "text" not in uf:
            uf["text"] = uf.pop("fragment")
        _strip_unknown(uf, _UNSUPPORTED_FIELDS)

    for amb in raw.get("ambiguities", []):
        if isinstance(amb, dict):
            _strip_unknown(amb, _AMBIGUITY_FIELDS)

    for claim in raw.get("claims", []):
        if "source_text" not in claim or not claim["source_text"]:
            claim["source_text"] = fallback_text
        phase2_coerce._normalize_expr_dict(claim.get("premise"))
        phase2_coerce._normalize_expr_dict(claim.get("conclusion"))

    for decl in raw.get("declarations", []):
        if not isinstance(decl, dict):
            continue
        kind = decl.get("kind")
        if kind == "symbol":
            _strip_unknown(decl, _SYMBOL_DECL_FIELDS)
        elif kind == "enum":
            _strip_unknown(decl, _ENUM_DECL_FIELDS)
        elif kind == "group":
            if "id" in decl and "group_id" not in decl:
                decl["group_id"] = decl.pop("id")
            if "roles" in decl and "attributes" not in decl:
                decl["attributes"] = decl.pop("roles")
            if "members" in decl and "attributes" not in decl:
                decl["attributes"] = decl.pop("members")
            if "attribute" in decl and "attributes" not in decl:
                # model gave a single attribute instead of the attributes list
                val = decl.pop("attribute")
                decl["attributes"] = [val] if isinstance(val, str) else val
            _strip_unknown(decl, _GROUP_DECL_FIELDS)

    # Formalize envelope: walk every Expr under rules; drop unknown rule keys.
    for rule in raw.get("rules", []):
        if not isinstance(rule, dict):
            continue
        _strip_unknown(rule, _RULE_FIELDS)
        phase2_coerce._normalize_expr_dict(rule.get("guard"))
        phase2_coerce._normalize_expr_dict(rule.get("assertion"))
        for exc in rule.get("exceptions") or []:
            phase2_coerce._normalize_expr_dict(exc)

    # Scenario envelopes: group_instantiations (scenario-specific group
    # membership — established by Phase 2a, never by policy formalization).
    for gi in raw.get("group_instantiations", []):
        if not isinstance(gi, dict):
            continue
        if "id" in gi and "group_id" not in gi:
            gi["group_id"] = gi.pop("id")
        if "group" in gi and "group_id" not in gi:
            gi["group_id"] = gi.pop("group")
        for member in gi.get("members", []) or []:
            if not isinstance(member, dict):
                continue
            if "id" in member and "member_id" not in member:
                member["member_id"] = member.pop("id")
            if "name" in member and "member_id" not in member:
                member["member_id"] = member.pop("name")
            # note → text (optional GroupMember annotation)
            if "note" in member and "text" not in member:
                member["text"] = member.pop("note")
            values = member.get("values")
            if isinstance(values, dict):
                # model gave {"attr": true, ...} instead of [["attr", true], ...]
                member["values"] = [[k, v] for k, v in values.items()]
            elif "attributes" in member and "values" not in member:
                attrs = member.pop("attributes")
                if isinstance(attrs, dict):
                    member["values"] = [[k, v] for k, v in attrs.items()]

    # Translate envelopes: premise and/or conclusion Expr roots.
    if "premise" in raw:
        phase2_coerce._normalize_expr_dict(raw["premise"])
    if "conclusion" in raw:
        phase2_coerce._normalize_expr_dict(raw["conclusion"])

    return raw
