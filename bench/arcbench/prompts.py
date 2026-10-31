"""Prompt cards for the DSL and the policy-unit / premise / question prompts."""

from __future__ import annotations

from typing import Any

# ── DSL prompt card (generated from app.dsl.ast) ──────────────────────────────
# Production LLM calls inject the full Pydantic JSON schema (~8k chars), which
# confuses local models. The bench uses a human-readable card instead — but the
# card is *generated* from the live AST (ExprOp, model_fields, SortKind) so it
# cannot drift from ast.py the way a hand-copied string would.
#
# Narrative framing and worked examples stay hand-written; structural inventory
# (ops, field shapes, declaration/rule fields) is rendered at call time.

# Ops local models often invent that are NOT in ExprOp.
# NOTE: "forall"/"exists" are deliberately absent from this list — they are
# real ExprOp members (see EXPR NODES → Quantifiers below), not hallucinations.
_HALLUCINATED_OPS = (
    "len", "list", "in", "iff-then", "if-true", "if",
    "contains", "all", "any",
)

# Example JSON shapes for each op group — values are illustrative only.
_EXPR_EXAMPLES: dict[str, list[str]] = {
    "ref":     ['{"op": "ref",  "symbol_id": "<symbol_id>"}'],
    "bool":    [
        '{"op": "bool", "bool_value": true}',
        '{"op": "bool", "bool_value": false}',
    ],
    "int":     ['{"op": "int",  "int_value": 42}'],
    "real":    ['{"op": "real", "real_value": {"numerator": 3, "denominator": 4}}'],
    "enum":    ['{"op": "enum", "enum_id": "<eid>", "enum_member": "<member>"}'],
    "not":     ['{"op": "not",     "arg": <Expr>}'],
    "and":     ['{"op": "and",     "args": [<Expr>, <Expr>, ...]}   ← args must be non-empty'],
    "or":      ['{"op": "or",      "args": [<Expr>, <Expr>, ...]}   ← args must be non-empty'],
    "implies": ['{"op": "implies", "antecedent": <Expr>, "consequent": <Expr>}'],
    "eq":      ['{"op": "eq",  "left": <Expr>, "right": <Expr>}'],
    "ne":      ['{"op": "ne",  "left": <Expr>, "right": <Expr>}'],
    "lt":      ['{"op": "lt",  "left": <Expr>, "right": <Expr>}'],
    "le":      ['{"op": "le",  "left": <Expr>, "right": <Expr>}'],
    "gt":      ['{"op": "gt",  "left": <Expr>, "right": <Expr>}'],
    "ge":      ['{"op": "ge",  "left": <Expr>, "right": <Expr>}'],
    "add":     ['{"op": "add", "args": [<Expr>, <Expr>, ...]}   ← variadic, non-empty'],
    "sub":     ['{"op": "sub", "left": <Expr>, "right": <Expr>}'],
    "mul":     ['{"op": "mul", "args": [<Expr>, <Expr>, ...]}   ← variadic, non-empty'],
    "div":     ['{"op": "div", "left": <Expr>, "right": <Expr>}'],
    "forall":  ['{"op": "forall", "group_id": "<declared group_id>", "attribute": "<declared attribute>"}   ← TRUE iff EVERY member of that group has the Bool attribute (needs a matching GroupDecl; empty group ⇒ vacuously TRUE)'],
    "exists":  ['{"op": "exists", "group_id": "<declared group_id>", "attribute": "<declared attribute>"}   ← TRUE iff AT LEAST ONE member of that group has the Bool attribute (needs a matching GroupDecl; empty group ⇒ FALSE)'],
}


def _load_ast_types() -> dict[str, Any]:
    """Import DSL types from the live package (same source the validator uses)."""
    from app.dsl.ast import (  # noqa: PLC0415
        Ambiguity,
        EnumDecl,
        Expr,
        ExprOp,
        GroupDecl,
        Rule,
        SortKind,
        SourceRef,
        SymbolDecl,
        UnsupportedFragment,
    )
    return {
        "Ambiguity": Ambiguity,
        "EnumDecl": EnumDecl,
        "Expr": Expr,
        "ExprOp": ExprOp,
        "GroupDecl": GroupDecl,
        "Rule": Rule,
        "SortKind": SortKind,
        "SourceRef": SourceRef,
        "SymbolDecl": SymbolDecl,
        "UnsupportedFragment": UnsupportedFragment,
    }


def _expr_op_groups(ExprOp: Any) -> dict[str, list[Any]]:
    """Classify ops the same way Expr.operation_shape does.

    Returns ordered groups for the prompt card. Any ExprOp member that is not
    classified is collected under "unclassified" so schema drift is visible.
    """
    unary = {ExprOp.NOT}
    variadic = {ExprOp.AND, ExprOp.OR, ExprOp.ADD, ExprOp.MUL}
    binary = {
        ExprOp.EQ, ExprOp.NE, ExprOp.LT, ExprOp.LE,
        ExprOp.GT, ExprOp.GE, ExprOp.SUB, ExprOp.DIV,
    }
    literals = {ExprOp.REF, ExprOp.BOOL, ExprOp.INT, ExprOp.REAL, ExprOp.ENUM}
    logical = {ExprOp.NOT, ExprOp.AND, ExprOp.OR, ExprOp.IMPLIES}
    comparison = {ExprOp.EQ, ExprOp.NE, ExprOp.LT, ExprOp.LE, ExprOp.GT, ExprOp.GE}
    arithmetic = {ExprOp.ADD, ExprOp.SUB, ExprOp.MUL, ExprOp.DIV}
    quantifiers = {ExprOp.FORALL, ExprOp.EXISTS}

    classified = unary | variadic | binary | literals | {ExprOp.IMPLIES} | quantifiers
    all_ops = set(ExprOp)
    unclassified = sorted(all_ops - classified, key=lambda o: o.value)

    def ordered(ops: set[Any]) -> list[Any]:
        return sorted(ops, key=lambda o: list(ExprOp).index(o))

    return {
        "literals": ordered(literals),
        "logical": ordered(logical),
        "comparison": ordered(comparison),
        "arithmetic": ordered(arithmetic),
        "quantifiers": ordered(quantifiers),
        "unclassified": unclassified,
        "unary": unary,
        "variadic": variadic,
        "binary": binary,
    }


def render_expr_nodes_card(
    *,
    symbol_id_placeholder: str = "<declared symbol_id>",
    context: str = "rule",
    include_quantifiers: bool = True,
) -> str:
    """Human-readable EXPR NODES section derived from ExprOp + operation_shape.

    context="rule"  — for prompts that produce PolicyModule rules (Phase 1:
                       policy-unit, atom, repair). forall/exists are shown as
                       FORBIDDEN there, with the correct workaround, because
                       typecheck.py's _reject_group_refs() rejects any
                       group_id reference in a rule's guard/exception/
                       assertion — a rule is compiled once and reused across
                       many claims, but a group's membership is only known
                       per-claim.
    context="claim" — for prompts that produce Claim.premise/conclusion
                       (Phase 2: scenario, question) — the only place
                       forall/exists may legally appear.
    include_quantifiers — whether to render the Quantifiers section at all.
                       Callers that already know THIS item's
                       policy_vocabulary has no declared groups (Phase 2,
                       where the vocabulary is fixed before the call) should
                       pass False: there is nothing to quantify over, so the
                       section is dead weight on every such call. Callers
                       that are themselves discovering the vocabulary from
                       raw text (context="rule", Phase 1) can't know this in
                       advance and should leave the default True.
    """
    types = _load_ast_types()
    ExprOp = types["ExprOp"]
    groups = _expr_op_groups(ExprOp)

    lines: list[str] = [
        "═══════════════════════════════════════════════════════════════",
        "EXPR NODES (closed set from the DSL — use EXACTLY these ops and fields)",
        "═══════════════════════════════════════════════════════════════",
        "Every value is an Expr object with an \"op\" field. Never place raw JSON",
        "values (true, false, 0, 42) directly — always wrap them in the",
        "corresponding Expr. Each op uses EXACTLY the fields shown.",
        "",
    ]

    section_titles = [
        ("literals", "── Literals ──"),
        ("logical", "── Logical ──"),
        ("comparison", "── Comparison (left/right both required) ──"),
        ("arithmetic", "── Arithmetic ──"),
        ("quantifiers", "── Quantifiers over a declared GROUP (see DECLARATIONS → GroupDecl) ──"),
    ]
    for key, title in section_titles:
        if key == "quantifiers" and not include_quantifiers:
            continue  # this item's vocabulary has no declared groups
        lines.append(title)
        if key == "quantifiers" and groups[key] and context == "rule":
            lines.extend([
                "  forall/exists exist in the DSL but MUST NEVER appear in a rule's",
                "  guard, exception, or assertion — REJECTED at validation time. A rule",
                "  is compiled once and reused across many claims, but a group's",
                "  membership is only known per-claim.",
                "  For a role with an unfixed number of people ('everyone who has",
                "  expedition permit', 'all crew leads', 'any co-signer'):",
                "    1. Declare a GroupDecl for the role (group_id + a Bool attribute).",
                "    2. ALSO declare an ordinary Bool SymbolDecl for the aggregate fact",
                '       itself (e.g. "all_have_consented") — THIS is what the rule uses.',
                "    3. Write the rule entirely in terms of that plain symbol, exactly",
                "       like any other condition/outcome:",
                '         {"op":"ref","symbol_id":"all_have_consented"}',
                '  The forall/exists linkage — asserting "all_have_consented" really',
                "  does equal FOR ALL members of the group — is established later, per",
                "  scenario, by the scenario compiler. NEVER write forall/exists here.",
                "",
            ])
            continue  # do not print the forall/exists JSON shapes in rule context
        if key == "quantifiers" and groups[key]:
            lines.append("  Use these — do NOT flatten a quantified clause into a single Bool —")
            lines.append("  whenever the text quantifies over a role with an unfixed number of")
            lines.append("  people ('everyone named on the expedition permit', 'all crew leads',")
            lines.append("  'any co-signer'), not a single fixed party.")
            lines.append("  group_id must name a GroupDecl you also emit in \"declarations\";")
            lines.append("  attribute must be one of that GroupDecl's declared \"attributes\".")
        for op in groups[key]:
            examples = _EXPR_EXAMPLES.get(op.value)
            if examples is None:
                # Fallback: emit a generic shape so new ops are still documented.
                lines.append(f'  {{"op": "{op.value}", ...}}   ← see Expr.operation_shape')
                continue
            for ex in examples:
                # Specialize the ref placeholder when the caller asks for vocabulary ids.
                if op.value == "ref" and symbol_id_placeholder != "<declared symbol_id>":
                    ex = ex.replace("<symbol_id>", symbol_id_placeholder)
                elif op.value == "ref":
                    ex = ex.replace("<symbol_id>", "<declared symbol_id>")
                lines.append(f"  {ex}")
        lines.append("")

    if groups["unclassified"]:
        lines.append("── Unclassified (present in ExprOp but not grouped — update renderer) ──")
        for op in groups["unclassified"]:
            lines.append(f'  {{"op": "{op.value}", ...}}')
        lines.append("")

    # Forbidden = common hallucinations minus anything that actually exists.
    live_ops = {op.value for op in ExprOp}
    forbidden = [name for name in _HALLUCINATED_OPS if name not in live_ops]
    lines.append("FORBIDDEN — these ops do not exist in the schema:")
    lines.append("  " + "  ".join(forbidden))

    return "\n".join(lines)


def _field_required(model: Any, name: str) -> bool:
    field = model.model_fields[name]
    # Pydantic v2: required if no default and not default_factory.
    return field.is_required()


def _field_inventory(model: Any, *, skip: frozenset[str] = frozenset()) -> str:
    """Compact required/optional field list from a Pydantic model."""
    required: list[str] = []
    optional: list[str] = []
    for name, field in model.model_fields.items():
        if name in skip:
            continue
        if field.is_required():
            required.append(name)
        else:
            optional.append(name)
    parts: list[str] = []
    if required:
        parts.append("required: " + ", ".join(required))
    if optional:
        parts.append("optional: " + ", ".join(optional))
    return "; ".join(parts) if parts else "(no fields)"


def render_declarations_card() -> str:
    types = _load_ast_types()
    SymbolDecl = types["SymbolDecl"]
    EnumDecl = types["EnumDecl"]
    GroupDecl = types["GroupDecl"]
    SortKind = types["SortKind"]

    sort_lines = []
    for kind in SortKind:
        if kind.value == "Enum":
            sort_lines.append(
                '  {"kind": "Enum", "enum_id": "AgeClass"}   — named enum (must declare the EnumDecl too)'
            )
        else:
            label = {
                "Bool": "true/false",
                "Int": "integer",
                "Real": "rational number",
            }.get(kind.value, kind.value)
            sort_lines.append(f'  {{"kind": "{kind.value}"}}                          — {label}')

    sym_req = _field_required(SymbolDecl, "description")
    desc_note = (
        '"description" is REQUIRED (non-empty string).'
        if sym_req
        else '"description" is optional.'
    )

    return "\n".join([
        "═══════════════════════════════════════════════════════════════",
        "DECLARATIONS",
        "═══════════════════════════════════════════════════════════════",
        "Declare every symbol, enum type, and group you use in rules.",
        "Every symbol referenced by a rule MUST appear in declarations.",
        "Allowed kinds: \"symbol\", \"enum\", \"group\". Do not invent \"alias\" decls —",
        "that kind is reserved for human-reviewed vocabulary aliases, never for",
        "formalization output.",
        "",
        "Always declare BOTH:",
        "  • condition symbols (inputs: consent, age, status, …)",
        "  • at least one outcome/action symbol (the permission, obligation, or",
        "    prohibition the policy decides — e.g. may_perform_action,",
        "    must_notify, must_not_perform_action).",
        "A module with only condition symbols and no action symbol is incomplete.",
        "A ban-only policy is not incomplete: must_not_* IS the governed action.",
        "",
        "── SymbolDecl ──",
        f'A typed variable. "kind" is always "symbol". {desc_note}',
        f"Fields ({_field_inventory(SymbolDecl, skip=frozenset({'kind', 'status', 'aliases'}))}):",
        "  {",
        '    "kind":        "symbol",',
        '    "symbol_id":   "has_consent",',
        '    "name":        "Has consent",',
        '    "sort":        {"kind": "Bool"},',
        '    "description": "Whether all named permit holders have signed the waiver.",',
        '    "provenance":  [{"span_id": "<span_id>", "start": 0, "end": 45}]',
        "  }",
        "",
        "Sort options (Sort.kind values from the DSL):",
        *sort_lines,
        "",
        "Optional bounds for Int or Real symbols (stringified numbers):",
        '  "bounds": {"minimum": "0", "maximum": "150"}   — both optional; omit if no bound',
        "",
        "── EnumDecl ──",
        'A named set of values. "kind" is always "enum".',
        "Members must be non-empty and unique. Declare this BEFORE any SymbolDecl that uses it.",
        f"Fields ({_field_inventory(EnumDecl, skip=frozenset({'kind'}))}):",
        "  {",
        '    "kind":      "enum",',
        '    "enum_id":   "AgeClass",',
        '    "name":      "Age class",',
        '    "members":   ["ADULT", "MINOR", "SENIOR"],',
        '    "provenance": [{"span_id": "<span_id>", "start": 0, "end": 20}]',
        "  }",
        "",
        "── GroupDecl ──",
        'A scenario-bounded set of people who share Bool attributes. "kind" is',
        'always "group". Use this — instead of one hand-rolled symbol per',
        "person — whenever the text quantifies over a role with an unfixed",
        "number of members: \"everyone named on the expedition permit\",",
        '"all crew leads", "any co-signer". Do NOT use it for a single fixed',
        'party ("the applicant", "the landlord") — that stays an ordinary',
        "SymbolDecl. How many members exist, and each member's attribute",
        "values, are NOT decided here — they are supplied later per-scenario;",
        "you are only declaring that the role and its quantified attribute(s)",
        "exist.",
        f"Fields ({_field_inventory(GroupDecl, skip=frozenset({'kind', 'status'}))}):",
        "  {",
        '    "kind":        "group",',
        '    "group_id":    "expedition_permit_holders",',
        '    "name":        "Named permit holders",',
        '    "attributes":  ["has_consented"],',
        '    "description": "Everyone named on the expedition permit.",',
        '    "provenance":  [{"span_id": "<span_id>", "start": 0, "end": 60}]',
        "  }",
        "",
        '"attributes" is a non-empty list of Bool attribute names scoped to this',
        "group (they are NOT separate SymbolDecls) — never write",
        '{"op":"ref","symbol_id":"<an attribute name>"}, since an attribute name',
        "was not declared as its own symbol_id and that reference fails",
        "validation. IMPORTANT: forall/exists over this group can NEVER appear",
        "in a RULE — only in a scenario's claim, later. A GroupDecl by itself is",
        "not enough for the rules you write in THIS response: also declare a",
        "SEPARATE ordinary Bool SymbolDecl, with its own symbol_id, for the",
        "aggregate fact (e.g. \"all_have_consented\") and use a plain ref to",
        "THAT symbol_id in your rules — see EXPR NODES → Quantifiers and",
        "STAGE 6.F.",
    ])


def render_rule_card() -> str:
    types = _load_ast_types()
    Rule = types["Rule"]
    return "\n".join([
        "═══════════════════════════════════════════════════════════════",
        "RULES",
        "═══════════════════════════════════════════════════════════════",
        f"Fields ({_field_inventory(Rule, skip=frozenset({'review_status', 'author'}))}):",
        "  {",
        '    "rule_id":    "r-001",',
        '    "name":       "Human-readable name",',
        '    "guard":      <Expr>,        ← activation condition; use {"op":"bool","bool_value":true} if always active',
        '    "exceptions": [ <Expr>, ...],  ← omit or use [] if no exceptions',
        '    "assertion":  <Expr>,        ← the logical claim this rule makes',
        '    "provenance": [{"span_id": "<span_id>", "start": 0, "end": 100}]',
        "  }",
        "",
        "The most common assertion shape is implies:",
        '  IF <antecedent> THEN <consequent>  →  {"op":"implies","antecedent":<Expr>,"consequent":<Expr>}',
        "",
        "OUTCOME SYMBOL (mandatory):",
        "  The policy regulates some action, permission, obligation, or ban",
        "  (e.g. may_perform_action, must_notify, must_not_perform_action).",
        "  You MUST:",
        "  1. Declare that action as a Bool SymbolDecl.",
        "  2. Use a ref to that symbol as the consequent of at least one rule.",
        "  Do NOT use a bare bool literal as the sole consequent of the only rule",
        "  (e.g. NOT consent IMPLIES false). That names no governed action and the",
        "  pipeline cannot verify anything.",
        "  Prefer positive permission form when the text grants permission:",
        "    condition_holds  →  may_perform_action",
        "    NOT condition_holds → may_use_alternative_path   (when the text says so)",
        "  A prohibition is itself the governed action. Declare must_not_Y and",
        "  assert it as the consequent:",
        "    condition_holds  →  must_not_Y",
        "  Do NOT encode a ban-only clause as IF X THEN NOT may_Y (that makes",
        "  may_Y the sink and hides the ban). Invent may_Y only if the source",
        "  already names that positive permission.",
    ])


def render_ambiguity_card() -> str:
    types = _load_ast_types()
    Ambiguity = types["Ambiguity"]
    return "\n".join([
        "═══════════════════════════════════════════════════════════════",
        "AMBIGUITIES (prefer empty unless the text is genuinely ambiguous)",
        "═══════════════════════════════════════════════════════════════",
        f"Fields ({_field_inventory(Ambiguity)}):",
        "  {",
        '    "ambiguity_id": "a-001",',
        '    "message":      "<what is unclear>",',
        '    "blocking":     true,',
        '    "provenance":   [{"span_id": "<span_id>", "start": 0, "end": 20}]',
        "  }",
    ])


def render_unsupported_fragment_card(*, include_quantifiers: bool = True) -> str:
    types = _load_ast_types()
    UnsupportedFragment = types["UnsupportedFragment"]
    quantifier_caveat = (
        [
            "inventing operators. Quantified clauses ('everyone who…', 'all",
            "crew leads') ARE expressible — use a GroupDecl with forall/exists",
            "(see DECLARATIONS and EXPR NODES → Quantifiers) instead of putting",
            "them here.",
        ]
        if include_quantifiers
        else ["inventing operators."]
    )
    return "\n".join([
        "═══════════════════════════════════════════════════════════════",
        "UNSUPPORTED FRAGMENTS",
        "═══════════════════════════════════════════════════════════════",
        "If part of the text cannot be expressed in this schema",
        "(e.g. procedural steps, free-text references to forms, definitions of",
        "terms, vague cross-references), put it here instead of omitting it or",
        *quantifier_caveat,
        f"Fields ({_field_inventory(UnsupportedFragment, skip=frozenset({'provenance'}))}):",
        '  {"text": "<verbatim text>", "reason": "<why it cannot be expressed>"}',
        "",
        'NOT "fragment" — the field name is "text". Do not invent ops outside the',
        "Expr set above; put untranslatable text here instead.",
    ])


def render_provenance_card() -> str:
    return "\n".join([
        "═══════════════════════════════════════════════════════════════",
        "PROVENANCE",
        "═══════════════════════════════════════════════════════════════",
        "Every SymbolDecl, EnumDecl, and Rule SHOULD carry a provenance list",
        "pointing back to the span they came from. Use the span_id supplied in",
        "the input.",
        '  "provenance": [{"span_id": "<span_id from input>", "start": <int>, "end": <int>}]',
        "start/end are character offsets within the span text (0-indexed, end >= start).",
    ])


def build_policy_unit_prompt() -> str:
    """Formalize prompt: compilation-style reasoning pipeline + AST cards."""
    return "\n".join([
        "You are a policy compiler. You translate natural-language policy text into a",
        "PolicyUnitEnvelope JSON object — a typed intermediate representation that a",
        "solver can check. Work like a compiler frontend: analyse the source, build",
        "an intermediate form, then emit the IR. Do not skip stages.",
        "",
        "Perform the following stages **in order** (silently — do not write them out).",
        "Only after stage 8, emit the final JSON object and nothing else.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 1 — SEGMENT THE SOURCE",
        "═══════════════════════════════════════════════════════════════",
        "Segment the policy text into normative units. Prefer sentence boundaries, but",
        "also split on semicolons, numbered/bulleted items, and clear 'if/when/unless'",
        "boundaries. When a unit uses OR/AND of conditions for the same permission",
        "(e.g. 'if A or B then may X'), keep that Boolean structure together — do not",
        "fragment it into unrelated rules with different action symbols. Either encode",
        "the combination in one condition, or emit parallel rules that share the same",
        "action symbol_id — but ONLY when doing so preserves the source's logic:",
        "parallel rules are correct for OR governing a permission/obligation grant",
        "(IF A THEN may_X) and (IF B THEN may_X), since either being sufficient",
        "matches OR; and for AND governing a necessity rule (IF NOT A THEN NOT",
        "may_X) and (IF NOT B THEN NOT may_X), since both being required matches",
        "AND. NEVER emit parallel rules for AND governing a permission/obligation",
        "grant, or for OR governing a necessity rule — splitting those silently",
        "swaps AND for OR (or OR for AND) in the compiled logic (e.g. 'X requires",
        "A and B' split into (IF NOT A THEN NOT may_X) and (IF NOT B THEN NOT",
        "may_X) is correct necessity, but 'A and B together grant X' split into",
        "(IF A THEN may_X) and (IF B THEN may_X) wrongly lets EITHER alone grant",
        "X). Encode those two cases in one compound condition instead.",
        "When source text gives an illustrative list under one condition, preserve each listed action rather than inventing an umbrella action.",
        "For each unit note approximate character offsets in the source span",
        "(0-based start/end) for later provenance.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 2 — CLASSIFY EACH CLAUSE",
        "═══════════════════════════════════════════════════════════════",
        "Label every clause with one primary kind:",
        "  • PERMISSION   — may / can / is allowed / is entitled",
        "  • OBLIGATION   — must / shall / need to / is required to",
        "  • PROHIBITION  — must not / may not / cannot / is not allowed",
        "  • CONDITION    — if / when / provided that / before / unless / except",
        "  • ALTERNATIVE  — otherwise / if you cannot / failing that",
        "  • DEFINITION   — means / refers to / includes",
        "  • PROCEDURE    — submit through a portal / file a form / send to / steps",
        "  • OTHER        — narrative, examples, non-normative guidance",
        "PROCEDURE and pure narrative usually become unsupported_fragments later,",
        "not rules.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 3 — EXTRACT CONDITIONS (inputs)",
        "═══════════════════════════════════════════════════════════════",
        "From CONDITION / ALTERNATIVE clauses, and from precondition phrases",
        "inside other clauses ('before you may…', 'only if…', 'need X to…'):",
        "  • State the condition as a yes/no fact or a comparison on a quantity.",
        "  • Give it a stable snake_case symbol_id (e.g. has_consent, age, is_resident).",
        "  • Prefer Bool for yes/no facts; Int/Real for numeric thresholds; Enum only",
        "    when the text uses a closed set of named categories.",
        "  • Note polarity: positive ('has consent') vs negated ('cannot get consent').",
        "These symbols are INPUTS — they will appear in antecedents, guards, or",
        "exceptions, not as the final governed action.",
        "  • Exception: if the condition is quantified over a role with an",
        "    unfixed number of people ('everyone named on the expedition",
        "    permit', 'all crew leads', 'any co-signer') rather than",
        "    a single fixed party, do NOT invent one flattened Bool that stands",
        "    for a single person — declare a GroupDecl for the role AND a plain",
        "    aggregate Bool symbol for the rule to use (forall/exists never",
        "    appear in a rule itself). See STAGE 6.F and DECLARATIONS → GroupDecl.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 4 — EXTRACT REGULATED ACTIONS (outputs)",
        "═══════════════════════════════════════════════════════════════",
        "From PERMISSION / OBLIGATION / PROHIBITION clauses, identify what the",
        "policy decides or controls — the action, status, entitlement, or ban:",
        "  e.g. may_perform_action, must_notify, must_not_perform_action,",
        "  benefit_payable, application_accepted.",
        "Each such action becomes a Bool symbol (unless the text clearly assigns a",
        "numeric result). These symbols are OUTPUTS — they must appear as rule",
        "consequents (or the thing equated in the consequent).",
        "A prohibition ('must not Y', 'may not Y', 'cannot Y', 'Y is not allowed')",
        "is itself a regulated action: declare must_not_Y as a Bool OUTPUT and use",
        "it as a consequent. Do not flatten it into NOT may_Y unless the source",
        "already names that positive permission. Later stages can only attach to",
        "symbols that exist as sinks — a dropped or rewritten ban is invisible.",
        "Do not dump a prohibition into unsupported_fragments or PROCEDURE just",
        "because it is negative.",
        "If the same underlying goal has several procedural paths (direct vs court,",
        "online vs post), you may introduce one symbol per path, and optionally a",
        "shared umbrella symbol (e.g. may_proceed) that each path implies.",
        "  • Exception: if the obligation is quantified over a role with an",
        "    unfixed number of people ('all crew leads have to agree'), see",
        "    STAGE 6.F — declare a GroupDecl plus a plain aggregate Bool symbol,",
        "    and use that symbol as the assertion (forall/exists never appear",
        "    in a rule itself).",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 5 — IDENTIFY ACTORS AND OBJECTS (only if needed)",
        "═══════════════════════════════════════════════════════════════",
        "Name roles or objects only when the rules branch on them (applicant vs",
        "sponsor, child vs adult). If the text is written to a single addressee and",
        "never branches on role, do not invent actor symbols.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 6 — BIND CLAUSES INTO RULE SKELETONS",
        "═══════════════════════════════════════════════════════════════",
        "For each normative clause, draft an English skeleton before coding Expr:",
        "",
        "  A. Permission with precondition",
        "       'You may do Y if X' / 'need X before Y'",
        "       →  IF X THEN may_Y",
        "       When the text says Y requires X ('need X before Y', 'only if X'),",
        "       ALSO encode the necessity half when it is clearly implied:",
        "       →  IF NOT X THEN NOT may_Y",
        "       (skip the necessity half only when the text gives an explicit",
        "       alternative path that still achieves Y without X.)",
        "",
        "  B. Alternative path",
        "       'If you cannot X, you may Z instead'",
        "       →  IF NOT X THEN may_Z",
        "",
        "  C. Obligation",
        "       'You must Y when X'",
        "       →  IF X THEN must_Y   (must_Y is still a Bool outcome symbol)",
        "       This is not a prohibition. 'Must I Y?' later asks whether",
        "       must_Y holds; do not rewrite an obligation as must_not_skip_Y",
        "       or as NOT may_Y.",
        "",
        "  D. Prohibition",
        "       'You must not Y if X' / 'you may not Y' / 'Y is not allowed'",
        "       →  IF X THEN must_not_Y",
        "       Declare must_not_Y as a Bool OUTPUT and use it as the consequent.",
        "       Do NOT encode a ban-only clause as IF X THEN NOT may_Y — that",
        "       makes may_Y the sink and hides the prohibition from later stages.",
        "       Invent may_Y only if the source already",
        "       names that positive permission (this clause then restricts it).",
        "       Unconditional ban: guard true, assertion must_not_Y.",
        "",
        "  E. Unconditional permission/obligation/prohibition",
        "       →  guard true, assertion may_Y / must_Y / must_not_Y directly, or",
        "          IF true THEN may_Y (or must_Y / must_not_Y)",
        "",
        "  F. Quantified condition or action over a role",
        "       'Everyone named on the permit must sign' /",
        "       'All crew leads have to agree' / 'Any co-signer may object'",
        "       → forall/exists can NEVER appear in a rule — a rule is compiled",
        "         once and reused across many scenarios, but a group's",
        "         membership is only known per-scenario (see EXPR NODES →",
        "         Quantifiers). Instead:",
        "         1. Declare a GroupDecl for the role (group_id + the Bool",
        "            attribute being quantified, e.g. \"has_consented\").",
        "         2. ALSO declare an ordinary Bool SymbolDecl for the aggregate",
        "            fact itself (e.g. \"all_have_consented\" for a universal",
        "            quantifier, \"any_has_objected\" for an existential one) —",
        "            THIS is what the rule uses, exactly like any other",
        "            condition or outcome symbol:",
        "            →  IF all_have_consented THEN may_proceed   (aggregate as input)",
        "            →  guard true, assertion any_has_objected   (aggregate as outcome)",
        "         The forall/exists linkage — establishing that",
        "         \"all_have_consented\" really does equal FOR ALL members of",
        "         the group — happens later, per scenario, never in the rule.",
        "       Only reach for a GroupDecl when the count of people is unfixed",
        "       by the policy itself. A single fixed party ('the applicant',",
        "       'the landlord') is still just an ordinary Bool SymbolDecl.",
        "",
        "Never encode a rule whose only consequent is a bare bool literal",
        "(IF NOT X THEN false). Always name the governed action as a symbol.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 7 — ALLOCATE DECLARATIONS AND RESIDUALS",
        "═══════════════════════════════════════════════════════════════",
        "  • Every symbol used in any rule appears in declarations (EnumDecl before",
        "    any SymbolDecl that references it; a GroupDecl before any rule uses",
        "    forall/exists over its group_id).",
        "  • At least one OUTPUT symbol must exist and appear as a consequent.",
        "    A ban-only policy still needs that must_not_* output — do not drop",
        "    a prohibition as PROCEDURE / unsupported_fragments.",
        "  • Procedural residue (form names, URLs, portal submission, filing steps)",
        "    → unsupported_fragments with reason.",
        "  • Genuinely unclear normative text → ambiguities (rare; prefer a rule).",
        "  • Attach provenance {span_id, start, end} on each declaration and rule.",
        "",
        "═══════════════════════════════════════════════════════════════",
        "STAGE 8 — EMIT THE IR (JSON only)",
        "═══════════════════════════════════════════════════════════════",
        "Copy proposal_id, proposer_id, document_id, span_ids verbatim from INPUT.",
        "Emit exactly this top-level shape:",
        "",
        "{",
        '  "schema_version":      "0.2",',
        '  "proposal_id":         "<copy from input>",',
        '  "proposer_id":         "<copy from input>",',
        '  "document_id":         "<copy from input>",',
        '  "span_ids":            ["<copy from input>"],',
        '  "declarations":        [ ...EnumDecl, SymbolDecl, or GroupDecl... ],',
        '  "rules":               [ ...Rule... ],',
        '  "ambiguities":         [],',
        '  "unsupported_fragments": []',
        "}",
        "",
        "═══════════════════════════════════════════════════════════════",
        "CRITICAL — FIELD NAMING",
        "═══════════════════════════════════════════════════════════════",
        "Use snake_case for ALL field names. Never camelCase.",
        "  ✓  proposal_id  rule_id  span_id  symbol_id  enum_id  bool_value",
        "     int_value  real_value  enum_member  antecedent  consequent",
        "  ✗  proposalId  ruleId  spanId  symbolId  enumId  boolValue",
        "For Expr op 'not', the child field is 'arg' — never 'expr', 'operand', or 'inner'.",
        "",
        render_declarations_card(),
        "",
        render_rule_card(),
        "",
        render_expr_nodes_card(context="rule"),
        "",
        render_provenance_card(),
        "",
        render_ambiguity_card(),
        "",
        render_unsupported_fragment_card(),
        "",
        # Do not include a policy worked example here.  Concrete examples can
        # encode a benchmark item's answer mapping and turn the prompt into a
        # hidden lookup table.  The generated schema cards above are enough to
        # specify the formal language without teaching a task-specific rule.
        "",
        "Return ONLY the JSON object — no prose, no markdown fences, no stage notes.",
    ])


def build_premise_prompt(*, has_groups: bool = True) -> str:
    """Initial scenario compiler: simple, explicit facts only."""
    group_lines: list[str] = []
    if has_groups:
        group_lines = [
            "For a declared group, instantiate only members/attributes explicitly described",
            "by the scenario. Omit groups the scenario does not describe.",
        ]
    return chr(10).join([
        "You compile SCENARIO facts into a premise over INPUT policy_vocabulary.",
        "Use only facts explicitly stated in the scenario; do not infer eligibility,",
        "permission, obligation, intent, causation, or an unstated opposite.",
        "Match stable real-world facts to declared symbols and combine multiple facts with AND.",
        "Keep who did what to whom, which event each date belongs to, and all negations distinct.",
        "A date for event A NEVER proves the same date for event B (e.g. an administrative",
        "decision date is not the date of alleged professional misconduct).",
        "Do not infer adoption placement from an adoption order, suspension from an appeal,",
        "or an active refusal from a merely pending payment. Preserve stated qualifiers.",
        "A negative explicit fact becomes not(ref(symbol)). Zero matched facts gives bool true.",
        "Do not assert may_*/must_*/must_not_* merely because the scenario requests an outcome.",
        "Clearly irrelevant narrative may be ignored. Put text in unsupported_fragments only",
        "when it appears policy-relevant but the supplied vocabulary cannot represent it faithfully.",
        *group_lines,
        "Return only this JSON object, copying identity fields from INPUT:",
        '{"schema_version":"0.2","translator_id":"<copy>",',
        '"policy_model_id":"<copy>","policy_semantic_hash":"<copy>",',
        '"premise":<Expr>,"group_instantiations":[],"ambiguities":[],',
        '"unsupported_fragments":[]}',
        render_expr_nodes_card(symbol_id_placeholder="<id from policy_vocabulary>",
                               context="claim", include_quantifiers=has_groups),
        render_unsupported_fragment_card(include_quantifiers=has_groups),
    ])


def build_question_prompt(*, has_groups: bool = True) -> str:
    """Initial question compiler with a small source-backed candidate set."""
    group_lines: list[str] = []
    if has_groups:
        group_lines = [
            "If the question itself quantifies over a declared group and no symbol expresses",
            "the claim, you may build forall/exists over the supplied group and attribute.",
        ]
    return chr(10).join([
        "You compile QUESTION into the proposition it asks about.",
        "First identify ALL requested answer components, independently of available targets.",
        "A question requesting both a Boolean decision and a procedure/explanation/value",
        "is not completely answered by its Boolean part. Classify the whole request as OTHER,",
        "matched=false, with a specific unsupported fragment; never silently drop a component.",
        "For a single Boolean request, identify its speech act before choosing a target.",
        "A yes/no question keeps its YES_NO kind even if no candidate matches; OTHER",
        "is for requests for a value, explanation or procedure, not for a difficult match.",
        "Review the actual candidates and their governing rules before rejecting a target.",
        "Active/passive wording and faithful paraphrases can express the same claim.",
        "Exact words are unnecessary; actor, object, modality and outcome restrictions",
        "still have to agree. A rule's quoted source is evidence to inspect, not a",
        "certificate of complete scope. Do not silently broaden a restricted outcome.",
        "Matching a target does not assert eligibility or satisfaction of its conditions.",
        "Choose ONE asked proposition from INPUT outcome_candidates (plus declared groups when applicable).",
        "outcome_candidates contains only source-backed rule outputs; do not search unrelated condition facts.",
        "For ordinary yes/no questions, never combine distinct outcome sinks with top-level OR or AND.",
        "If the wording genuinely appears to ask an explicit disjunction/conjunction of different outcomes,",
        "set matched=false and retain that ambiguity for question-local refinement instead of weakening or strengthening the query.",
        "For a modal action, INPUT outcome_modal_families gives the declared query symbol for",
        "permission / obligation / prohibition of that SAME action. It does not add a policy rule.",
        "Match meaning, actor, governed action/status, and speech act — not token overlap.",
        "Also match agent/actor, patient/recipient, beneficiary and governed object.",
        "Who nominates whom matters: agent A nominating B differs from B nominating A.",
        "A generic 'someone' is not automatically a particular applicant without a",
        "source-backed instantiation; if roles cannot be grounded, set matched=false.",
        "For permission use the family's permission symbol; obligation uses obligation;",
        "prohibition uses prohibition. For a factual question use the factual source candidate.",
        "The solver, not this stage, decides whether scenario facts satisfy a rule's conditions.",
        "Therefore applicant circumstances introduced by because/if/even-though/etc. usually",
        "belong in the scenario, not in the conclusion. But restrictions ON the requested",
        "outcome itself (amount, duration, paid/unpaid form, object/type, only/solely) must",
        "be preserved by the chosen proposition/rule.",
        "Never substitute a related actor's duty/permission for the actor asked about.",
        "Never answer a permission question with a ban literal or with absence of a duty.",
        "Never encode a permission question with a ban literal: for example,",
        "Can I camp after dark? means conclusion=ref(may_camp_after_dark),",
        "not a negation of must_not_camp_after_dark.",
        "May they refuse Z? targets may_refuse_Z. The absence of a duty to Z",
        "is NOT a sound encoding of it either; never substitute not(must_Z).",
        "ambiguities MUST be JSON objects, never strings; each has text, reason and",
        "blocking (boolean). If an ambiguity affects which action is asked, set",
        "matched=false and conclusion to the Boolean false protocol placeholder.",
        "If no candidate faithfully expresses the asked proposition, set matched=false and",
        'use {"op":"bool","bool_value":false} only as the protocol placeholder.',
        "Do not encode scenario facts here and do not invent symbols.",
        *group_lines,
        "Return only this JSON object, copying identity fields from INPUT:",
        '{"schema_version":"0.2","translator_id":"<copy>",',
        '"policy_model_id":"<copy>","policy_semantic_hash":"<copy>",',
        '"question_kind":"YES_NO_PERMISSION|YES_NO_OBLIGATION|YES_NO_FACT|OTHER",',
        '"matched":true,"conclusion":<Expr>,"ambiguities":[],',
        '"unsupported_fragments":[]}',
        render_expr_nodes_card(symbol_id_placeholder="<id from outcome_candidates or outcome_modal_families.query_symbols>",
                               context="claim", include_quantifiers=has_groups),
        render_unsupported_fragment_card(include_quantifiers=has_groups),
    ])
