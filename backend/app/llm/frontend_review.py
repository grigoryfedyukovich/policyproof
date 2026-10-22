"""Source/candidate preflights for translators, without changing any logical claim.

Citation coverage is an accounting check, not a natural-language fidelity proof.
Surface cues only locate review work; they never manufacture a rule or a match.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

VERSION = "frontend-review-v2"
_NORM = re.compile(
    r"\b(?:must|shall|may|cannot|can(?:not|['’]t)?|(?:is|are)\s+(?:not\s+)?"
    r"(?:(?:normally|usually)\s+)?(?:required|permitted|allowed|prohibited)|(?:need|needs)\s+to)\b", re.I
)
_CONDITION = re.compile(r"\b(?:if|when|whenever|unless|except|provided\s+that|only\s+if)\b", re.I)
_QUESTION_HEADING = re.compile(r"^\s*(?:how|what|who|when|where|why)\b", re.I)
_YES_NO = re.compile(
    r"^\s*(?:is|are|am|was|were|do|does|did|can|could|may|must|shall|should|will|"
    r"would|have|has)\b", re.I
)
_DESCRIPTIVE = re.compile(r"\b(?:will\s+(?:normally|usually)|usually|normally)\b", re.I)


def fingerprint(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def source_units(source: str) -> list[dict[str, Any]]:
    """Exact half-open offsets; sentence/line boundaries are localization only.

    Decimal punctuation stays inside a unit. Abbreviations can still split a
    sentence; that never grants an interpretation or changes source content.
    """
    units = []
    offset = 0
    for line in source.splitlines(keepends=True):
        for match in re.finditer(r".+?(?:[.!?](?=\s+[A-Z\"“]|\s*$)|$)", line.rstrip("\r\n")):
            raw = match.group()
            start = offset + match.start() + len(raw) - len(raw.lstrip())
            end = offset + match.end() - len(raw) + len(raw.rstrip())
            if end <= start:
                continue
            text = source[start:end]
            units.append({"unit_id": f"u{len(units)+1:04d}", "start": start,
                          "end": end, "text": text, "normative_cue": bool(_NORM.search(text))})
        offset += len(line)
    return units


def _true_condition(atom: dict[str, Any]) -> bool:
    condition = atom.get("condition") or {}
    expr = condition.get("expression") or {}
    guard = atom.get("guard") or {}
    guard_expr = guard.get("expression") or {}
    guard_true = not guard or (guard_expr.get("op") == "bool" and guard_expr.get("bool_value") is True)
    return (expr.get("op") == "bool" and expr.get("bool_value") is True
            and not atom.get("conditions") and guard_true
            and not atom.get("exceptions") and not atom.get("scope_conditions")
            and not atom.get("scope_refs"))


def audit_car(source: str, atoms: list[dict[str, Any]], *,
              scope_definitions: list[dict] | None = None) -> dict[str, Any]:
    """Account for exact quotes and locate possible missing scope/force.

    Repeated quotes account for text but remain ambiguous: their occurrence and
    scope are not certified. A larger unique quote can disambiguate occurrence.
    Unsupported text accounts for coverage without becoming a supported rule.
    """
    units = source_units(source)
    issues: list[dict[str, Any]] = []
    citations = []

    def issue(code: str, severity: str, **details: Any) -> None:
        issues.append({"code": code, "severity": severity, **details})

    from app.policy_builder.condition_scopes import resolve_condition_scopes
    try:
        bindings = resolve_condition_scopes(atoms, scope_definitions or [], source)
    except ValueError as exc:
        bindings = {}
        issue("invalid_condition_scope", "error", reason=str(exc))
    for index, bound in bindings.items():
        for excerpt in (*bound.evidence, bound.child):
            citations.append({"atom_index": index, "kind": "bound_scope", "start": excerpt.start,
                              "end": excerpt.end, "unique": True})

    for index, atom in enumerate(atoms):
        supported = bool(atom.get("action") and not atom.get("unsupported"))
        if supported and not atom.get("source_quote"):
            issue("missing_source_quote", "error", atom_index=index)
        fields = [("supported", atom.get("source_quote"))] if supported and index not in bindings else []
        if supported and atom.get("scope_quote"):
            fields.append(("scope", atom["scope_quote"]))
        unsupported = atom.get("unsupported") or {}
        if unsupported.get("text"):
            fields.append(("unsupported", unsupported["text"]))
        for kind, quote in fields:
            if not isinstance(quote, str) or not quote.strip():
                issue("invalid_quote", "error", atom_index=index, kind=kind)
                continue
            starts = [m.start() for m in re.finditer(f"(?={re.escape(quote)})", source)]
            if not starts:
                issue("quote_not_in_source", "error", atom_index=index, kind=kind, text=quote)
                continue
            if len(starts) > 1:
                issue("ambiguous_quote", "warning", atom_index=index, kind=kind,
                      occurrence_count=len(starts), text=quote)
            for start in starts:
                citations.append({"atom_index": index, "kind": kind, "start": start,
                                  "end": start + len(quote), "unique": len(starts) == 1})
        if not supported:
            continue
        quote = atom.get("source_quote") or ""
        if _true_condition(atom) and (_CONDITION.search(quote) or atom.get("scope_quote")):
            issue("unconditional_scope_review", "warning", atom_index=index, text=quote)
        # Force is deliberately a review hint, never a lexical rewrite or veto.
        if _DESCRIPTIVE.search(quote) and not _NORM.search(quote):
            issue("descriptive_modal_review", "warning", atom_index=index, text=quote)

    for index in range(len(atoms)):
        hits = [c for c in citations if c["atom_index"] == index and c["kind"] == "supported"]
        quoted_norms = {u["unit_id"] for u in units if u["normative_cue"]
                        and any(c["start"] <= u["start"] and c["end"] >= u["end"] for c in hits)}
        if len(quoted_norms) > 1:
            issue("multi_clause_quote_review", "warning", atom_index=index,
                  unit_ids=sorted(quoted_norms))

    for position, unit in enumerate(units):
        meaningful = {i for i in range(unit["start"], unit["end"]) if source[i].isalnum()}
        hits = [c for c in citations if c["kind"] != "scope"
                and c["start"] < unit["end"] and c["end"] > unit["start"]]
        unique_hits = [c for c in hits if c["unique"]]
        covered: set[int] = set()
        uniquely_covered: set[int] = set()
        for citation in hits:
            covered.update(range(max(unit["start"], citation["start"]),
                                 min(unit["end"], citation["end"])))
            if citation["unique"]:
                uniquely_covered.update(range(max(unit["start"], citation["start"]),
                                              min(unit["end"], citation["end"])))
        accounted = meaningful <= covered
        unit["citation_status"] = ("accounted" if meaningful <= uniquely_covered else "ambiguous") if accounted else ("partial" if meaningful & covered else "unreferenced")
        unit["atom_indices"] = sorted({c["atom_index"] for c in unique_hits})
        if unit["normative_cue"] and not accounted:
            # Possibility/capability and interrogative headings are review hints,
            # not definite norms. Do not force them into unsupported merely to
            # satisfy an authoring check and inflate downstream overlap vetoes.
            coverage_kind = ("heading_review" if _QUESTION_HEADING.search(unit["text"])
                             else "list_evidence_review" if unit["text"].endswith(":")
                             else "unaccounted_normative_text")
            issue("normative_citation_gap", "warning", unit_id=unit["unit_id"],
                  text=unit["text"], citation_status=unit["citation_status"],
                  coverage_kind=coverage_kind, semantic_omission_established=False)
        # Adjacent short context may be a heading. Its authority is NOT inferred.
        if position and unit["normative_cue"]:
            previous = units[position - 1]
            context = previous["text"]
            if (not previous["normative_cue"] and len(context) <= 180
                    and not context.endswith((".", "!", "?"))):
                unconditional = sorted({c["atom_index"] for c in unique_hits
                                        if c["kind"] == "supported" and _true_condition(atoms[c["atom_index"]])})
                if unconditional:
                    issue("preceding_context_review", "warning", unit_id=unit["unit_id"],
                          context_unit_id=previous["unit_id"], context=context,
                          atom_indices=unconditional)

    return {"version": VERSION, "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "car_sha256": fingerprint(atoms), "units": units, "issues": issues,
            "citation_errors": sum(i["severity"] == "error" for i in issues),
            "source_review_required": bool(issues),
            "semantic_fidelity_certified": False}


def audit_question(question: str, envelope: dict[str, Any]) -> dict[str, Any]:
    """Review question shape without selecting or authorizing a candidate."""
    allowed = {"schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
               "question_kind", "matched", "conclusion", "ambiguities", "unsupported_fragments"}
    extra = set(envelope) - allowed
    if extra:
        raise ValueError(f"unsupported question fields: {','.join(sorted(extra))}")
    issues = []
    if _YES_NO.search(question) and envelope.get("question_kind") == "OTHER":
        issues.append({"code": "boolean_kind_review", "severity": "warning",
                       "text": question})
    if envelope.get("matched") is False:
        issues.append({"code": "unmatched_target", "severity": "info"})
    conclusion = envelope.get("conclusion") or {}
    if conclusion.get("op") == "bool" and conclusion.get("bool_value") is False:
        issues.append({"code": "false_placeholder_not_negative_evidence", "severity": "info"})
    return {"version": VERSION, "question_sha256": fingerprint(question),
            "response_sha256": fingerprint(envelope), "issues": issues,
            "semantic_fidelity_certified": False}
