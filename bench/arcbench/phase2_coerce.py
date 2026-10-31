"""Phase 2 expression/envelope normalisation."""

from __future__ import annotations

from typing import Any

# Common op-name aliases models invent for Expr nodes. Keys are wrong names;
# values are the canonical ExprOp token. Applied to node["op"] before the
# field-alias pass in _normalize_expr_dict. Seeded only from observed typos
# (do not invent synonyms the model has never produced).
_EXPR_OP_ALIASES: dict[str, str] = {
    "boolean_not": "not",
}

# Common field-name aliases models invent for Expr nodes. Keys are wrong names;
# values are the canonical AST field. Applied recursively before validation.
_EXPR_FIELD_ALIASES: dict[str, str] = {
    # unary (not) — models invent many names for the single child
    "expr": "arg",
    "operand": "arg",
    "argument": "arg",
    "child": "arg",
    "inner": "arg",
    "body": "arg",
    "value": "arg",  # only applied when op is not (see filter below)
    # variadic (and / or / add / mul)
    "operands": "args",
    "arguments": "args",
    "children": "args",
    "items": "args",
    # binary / comparison
    "lhs": "left",
    "rhs": "right",
    # implies
    "if": "antecedent",
    "then": "consequent",
    "premise": "antecedent",  # only remap when op is implies (handled below)
    "conclusion": "consequent",
    # quantifiers (forall / exists)
    "group": "group_id",
    "id": "group_id",
    "attr": "attribute",
    "attribute_name": "attribute",
}


def _normalize_expr_dict(node: Any) -> None:
    """Recursively patch Expr-shaped dicts to match ast.Expr field names."""
    if not isinstance(node, dict):
        return
    # Normalize invented op names before field aliases (aliases key off op).
    raw_op = node.get("op")
    if isinstance(raw_op, str) and raw_op in _EXPR_OP_ALIASES:
        node["op"] = _EXPR_OP_ALIASES[raw_op]
    op = node.get("op")

    # Rename known alias keys → canonical, without clobbering an existing field.
    for alias, canonical in _EXPR_FIELD_ALIASES.items():
        if alias not in node or canonical in node:
            continue
        # "premise"/"conclusion" are only implies aliases; skip for other ops
        # and for top-level envelope fields (those live outside Expr trees).
        if alias in ("premise", "conclusion") and op != "implies":
            continue
        if alias in ("if", "then") and op != "implies":
            continue
        # "value" is too generic — only treat as unary child for not
        if alias == "value" and op != "not":
            continue
        # "operand" is unary; "operands" is variadic — already distinct keys
        if alias == "operand" and op in ("and", "or", "add", "mul"):
            continue
        if alias in ("operands", "arguments", "children", "items") and op == "not":
            # not is unary — if model put a 1-element list under operands, unwrap
            val = node[alias]
            if isinstance(val, list) and len(val) == 1:
                node["arg"] = val[0]
                node.pop(alias)
            continue
        # "group"/"id"/"attr"/"attribute_name" are only quantifier aliases —
        # "id" in particular is too generic to rename on every op (a ref node
        # might use "id" to mean symbol_id, not group_id).
        if alias in ("group", "id", "attr", "attribute_name") and op not in (
            "forall", "exists",
        ):
            continue
        node[canonical] = node.pop(alias)

    # Recurse into nested Expr slots and args lists.
    for key in ("arg", "left", "right", "antecedent", "consequent"):
        if key in node:
            _normalize_expr_dict(node[key])
    args = node.get("args")
    if isinstance(args, list):
        for item in args:
            _normalize_expr_dict(item)


# Top-level fields allowed on Phase 2 bench envelopes (used to strip stray keys).
_BENCH_PREMISE_ENVELOPE_FIELDS = frozenset({
    "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
    "premise", "group_instantiations", "ambiguities", "unsupported_fragments",
})
_BENCH_QUESTION_ENVELOPE_FIELDS = frozenset({
    "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
    "question_kind", "matched", "conclusion", "ambiguities", "unsupported_fragments",
})


def _normalize_question_ambiguity_shape(raw: dict[str, Any]) -> dict[str, Any]:
    """Preserve legacy text ambiguities without manufacturing a question match.

    A bare string has no schema-validated blocking/scope information. Convert
    it into a *blocking* diagnostic and explicitly unmatch the candidate; an
    offline replay must not need an additional LLM repair file merely to
    report this loss of certainty. Unknown types remain schema errors.
    """
    if not isinstance(raw, dict) or not isinstance(raw.get("ambiguities"), list):
        return raw
    old = raw["ambiguities"]
    if not any(isinstance(item, str) for item in old):
        return raw
    result = dict(raw)
    result["ambiguities"] = [
        {"text": item, "reason": "legacy unstructured ambiguity", "blocking": True}
        if isinstance(item, str) else item for item in old
    ]
    result["matched"] = False
    result["conclusion"] = {"op": "bool", "bool_value": False}
    fragments = list(result.get("unsupported_fragments") or [])
    fragments.append({
        "text": " | ".join(item for item in old if isinstance(item, str))[:2000],
        "reason": "question ambiguity schema normalized; original match discarded",
    })
    result["unsupported_fragments"] = fragments
    return result


def _coerce_phase2_envelope(
    raw_dict: dict[str, Any],
    *,
    kind: str,
) -> dict[str, Any]:
    """Deterministic shape repairs for known Phase-2 LLM response quirks.

    Applied before schema validation. Does not call an LLM. Handles:
      1. Answer nested under an invented top-level "result" key (echo-INPUT pattern).
      2. Bare boolean where a premise/conclusion Expr is required.
      3. Stray unrecognized top-level keys (strip rather than reject).
    """
    if not isinstance(raw_dict, dict):
        return raw_dict

    # 1. Lift nested "result" if it looks like the real envelope payload.
    result = raw_dict.get("result")
    if isinstance(result, dict):
        expected = (
            ("premise",) if kind == "premise"
            else ("conclusion", "matched")
        )
        if any(k in result for k in expected) and not any(k in raw_dict for k in expected):
            promoted = dict(result)
            for id_key in (
                "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
            ):
                if id_key in raw_dict and id_key not in promoted:
                    promoted[id_key] = raw_dict[id_key]
            raw_dict = promoted

    # 2. Bare boolean → wrap as Expr bool node under the expected field.
    if kind == "premise":
        if isinstance(raw_dict.get("premise"), bool):
            raw_dict["premise"] = {"op": "bool", "bool_value": raw_dict["premise"]}
        elif "premise" not in raw_dict:
            if isinstance(raw_dict.get("bool_value"), bool) and raw_dict.get("op") == "bool":
                expr = {k: raw_dict.pop(k) for k in list(raw_dict.keys())
                        if k in ("op", "bool_value", "symbol_id", "arg", "args",
                                 "left", "right", "antecedent", "consequent")}
                if expr:
                    raw_dict["premise"] = expr
            elif set(raw_dict.keys()) <= {
                "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
                "value", "answer", "bool", "bool_value",
            }:
                for k in ("value", "answer", "bool", "bool_value"):
                    if isinstance(raw_dict.get(k), bool):
                        raw_dict["premise"] = {"op": "bool", "bool_value": raw_dict.pop(k)}
                        break

    if kind == "question":
        raw_dict = _normalize_question_ambiguity_shape(raw_dict)
        if isinstance(raw_dict.get("conclusion"), bool):
            raw_dict["conclusion"] = {
                "op": "bool", "bool_value": raw_dict["conclusion"],
            }

    # 3. Strip unrecognized top-level keys (narrow: Phase-2 envelopes only).
    allowed = (
        _BENCH_PREMISE_ENVELOPE_FIELDS if kind == "premise"
        else _BENCH_QUESTION_ENVELOPE_FIELDS
    )
    for key in list(raw_dict.keys()):
        if key not in allowed:
            raw_dict.pop(key)

    return raw_dict
