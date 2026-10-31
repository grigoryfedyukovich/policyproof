"""Action neighbour / identity diagnostics."""

from __future__ import annotations

import difflib
import re
from typing import Any

from . import answer_gates, frontier_diagnostics, question_match, vocab_ontology

_ACTION_NEIGHBOR_DROP = frozenset({
    "you", "your", "their", "the", "a", "an", "to", "of", "for", "with",
    "usually", "normally", "generally", "typically", "something", "someone",
    "more", "less", "than", "ago", "before", "after", "only", "if", "when",
    "unless", "provided", "that", "about", "may", "must", "not", "can", "cannot",
})


def _action_neighbor_tokens(label: str) -> list[str]:
    return [tok for tok in vocab_ontology._label_tokens(label) if tok not in _ACTION_NEIGHBOR_DROP and not vocab_ontology._is_number_token(tok)]


def _token_fuzzy_equal(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) < 5 or len(b) < 5:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.82


def _fuzzy_token_overlap(a: list[str], b: list[str]) -> tuple[int, float]:
    if not a or not b:
        return 0, 0.0
    used: set[int] = set()
    matches = 0
    for left in a:
        for index, right in enumerate(b):
            if index in used:
                continue
            if _token_fuzzy_equal(left, right):
                used.add(index)
                matches += 1
                break
    return matches, matches / max(1, min(len(a), len(b)))


def action_neighbor_diagnostics(module: Any, conclusion_expr: Any) -> list[dict[str, Any]]:
    """Find possible restrictions/prohibitions detached onto another action stem.

    This is intentionally a detector, not a rewrite.  It requires a different
    action_id plus lexical predicate evidence and a restriction-like modality or
    relation.  False positives only create a log warning; they never affect Z3.
    """
    decl_by_sid = {
        str(getattr(d, "symbol_id", "")): d
        for d in getattr(module, "declarations", ()) or ()
        if getattr(d, "symbol_id", None)
    }
    queried = [sid for sid in question_match._collect_symbol_ids(conclusion_expr) if sid in decl_by_sid]
    if not queried:
        return []

    rule_rows: list[tuple[Any, str, Any]] = []
    for rule in getattr(module, "rules", ()) or ():
        for sid in question_match._collect_symbol_ids(frontier_diagnostics._rule_consequent(rule)):
            decl = decl_by_sid.get(sid)
            if decl is not None:
                rule_rows.append((rule, sid, decl))

    warnings_out: list[dict[str, Any]] = []
    for qsid in queried:
        qdecl = decl_by_sid[qsid]
        q_action_id = str(getattr(qdecl, "action_id", "") or "")
        qlabel = str(getattr(qdecl, "name", "") or qsid)
        qtoks = _action_neighbor_tokens(qlabel)
        for rule, sid, decl in rule_rows:
            if sid == qsid:
                continue
            action_id = str(getattr(decl, "action_id", "") or "")
            if q_action_id and action_id and q_action_id == action_id:
                continue  # already linked; not detached
            modality = str(getattr(decl, "modality", "") or "")
            relation = str(getattr(rule, "source_relation", "") or "")
            restriction_like = (
                modality == "must_not"
                or relation in {"prohibits", "necessary"}
                or bool(getattr(rule, "exceptions", ()) or ())
            )
            if not restriction_like:
                continue
            label = str(getattr(decl, "name", "") or sid)
            ntoks = _action_neighbor_tokens(label)
            matches, coverage = _fuzzy_token_overlap(qtoks, ntoks)
            # One strong predicate-family match is enough to surface a detached
            # restriction candidate; two matches are required when coverage is
            # otherwise weak.  Diagnostic only, so this errs toward recall.
            if matches < 1 or (matches == 1 and coverage < 0.34):
                continue
            warnings_out.append({
                "query_symbol": qsid,
                "query_action_id": q_action_id,
                "neighbor_symbol": sid,
                "neighbor_action_id": action_id,
                "rule_id": str(getattr(rule, "rule_id", "")),
                "relation": relation,
                "modality": modality,
                "matched_tokens": matches,
                "coverage": round(coverage, 3),
            })
    # Stable de-duplication in case several rule shapes expose the same neighbor.
    seen: set[tuple[str, str, str]] = set()
    unique: list[dict[str, Any]] = []
    for row in warnings_out:
        key = (row["query_symbol"], row["neighbor_symbol"], row["rule_id"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


_ACTION_IDENTITY_LIGHT_VERBS = frozenset({
    "be", "become", "able", "make", "do", "get", "have", "take",
})
_ACTION_IDENTITY_EXTRA_DROP = frozenset({"as"})
_ACTION_IDENTITY_CONTRAST_PREFIXES = ("de", "dis", "un", "non", "re")


def _ordered_action_tokens(label: str) -> list[str]:
    raw = re.sub(r"[^a-z0-9\\s]+", " ", (label or "").lower()).split()
    return [
        tok for tok in raw
        if tok
        and tok not in vocab_ontology._STOPWORDS
        and tok not in _ACTION_NEIGHBOR_DROP
        and tok not in _ACTION_IDENTITY_EXTRA_DROP
        and not vocab_ontology._is_number_token(tok)
    ]


def _action_identity_core_tokens(label: str) -> list[str]:
    """Ordered content tokens for proposing semantic action-identity pairs."""
    return [tok for tok in _ordered_action_tokens(label) if tok not in _ACTION_IDENTITY_LIGHT_VERBS]


def _action_identity_predicate_token(label: str) -> str | None:
    toks = _ordered_action_tokens(label)
    for tok in toks:
        if tok not in _ACTION_IDENTITY_LIGHT_VERBS:
            return tok
    return toks[0] if toks else None


def _identity_token_equal(a: str, b: str) -> bool:
    if a == b:
        return True
    # Fuzzy spelling must not collapse morphologically opposed/directional acts
    # such as register/deregister, approve/disapprove, connect/disconnect, or
    # apply/reapply. These are precisely the dangerous action-identity errors.
    for prefix in _ACTION_IDENTITY_CONTRAST_PREFIXES:
        if len(a) >= len(prefix) + 3 and a == prefix + b:
            return False
        if len(b) >= len(prefix) + 3 and b == prefix + a:
            return False
    return _token_fuzzy_equal(a, b)


def _identity_token_overlap(a: list[str], b: list[str]) -> tuple[int, float]:
    if not a or not b:
        return 0, 0.0
    used: set[int] = set()
    matches = 0
    for left in a:
        for index, right in enumerate(b):
            if index in used:
                continue
            if _identity_token_equal(left, right):
                used.add(index)
                matches += 1
                break
    return matches, matches / max(1, min(len(a), len(b)))


def _provenance_gap(left: Any, right: Any) -> int | None:
    """Smallest same-span character gap between two provenance-bearing objects."""
    left_refs = tuple(getattr(left, "provenance", ()) or ())
    right_refs = tuple(getattr(right, "provenance", ()) or ())
    gaps: list[int] = []
    for a in left_refs:
        for b in right_refs:
            if str(getattr(a, "span_id", "")) != str(getattr(b, "span_id", "")):
                continue
            a0, a1 = int(getattr(a, "start", 0)), int(getattr(a, "end", 0))
            b0, b1 = int(getattr(b, "start", 0)), int(getattr(b, "end", 0))
            if a1 < b0:
                gaps.append(b0 - a1)
            elif b1 < a0:
                gaps.append(a0 - b1)
            else:
                gaps.append(0)
    return min(gaps) if gaps else None


def _source_excerpts(obj: Any, policy_text: str, *, max_chars: int = 700) -> list[str]:
    """Recover exact source slices for a declaration/rule when offsets are available."""
    out: list[str] = []
    for ref in tuple(getattr(obj, "provenance", ()) or ()):
        try:
            start = max(0, int(getattr(ref, "start", 0)))
            end = min(len(policy_text), int(getattr(ref, "end", 0)))
        except Exception:
            continue
        if end <= start:
            continue
        text = policy_text[start:end].strip()
        if not text:
            continue
        if len(text) > max_chars:
            text = text[: max_chars - 1].rstrip() + "…"
        if text not in out:
            out.append(text)
    return out


def action_identity_refinement_candidates(
    module: Any,
    conclusion_expr: Any,
    *,
    finding_value: str,
    policy_text: str = "",
) -> list[dict[str, Any]]:
    """Propose small, verifier-local action-identity pairs for LLM review.

    This is a *candidate generator only*.  It never rewrites declarations or
    rules and never changes a verdict.  A pair is proposed only when the current
    queried action has a different action_id and either:

    * a restriction-like neighbor has predicate/object evidence (with a narrow
      source-proximity escape hatch for lexical nominalizations), or
    * a SAT/non-entailed query has a close alternate outcome with strong shared
      action content.

    The thresholds are intentionally stricter than ``action_neighbor_diagnostics``
    because these rows will be sent to an LLM in the next refinement phase.
    """
    decl_by_sid = {
        str(getattr(d, "symbol_id", "")): d
        for d in getattr(module, "declarations", ()) or ()
        if getattr(d, "symbol_id", None)
    }
    queried = [
        sid for sid in question_match._collect_symbol_ids(conclusion_expr)
        if sid in decl_by_sid and getattr(decl_by_sid[sid], "action_id", None)
    ]
    if not queried:
        return []

    rules = tuple(getattr(module, "rules", ()) or ())
    from app.dsl.renderer import render_rule  # noqa: PLC0415
    name_map = {
        str(getattr(d, "symbol_id", "")): str(getattr(d, "name", "") or getattr(d, "symbol_id", ""))
        for d in getattr(module, "declarations", ()) or ()
        if getattr(d, "symbol_id", None)
    }

    def render_identity_rule(rule: Any) -> str:
        try:
            return render_rule(rule, name_map)
        except Exception:
            return f"RULE {getattr(rule, 'rule_id', '?')} {getattr(rule, 'name', '')}: {getattr(rule, 'assertion', '')}"

    rules_by_sid: dict[str, list[Any]] = {}
    for rule in rules:
        for sid in question_match._collect_symbol_ids(frontier_diagnostics._rule_consequent(rule)):
            if sid in decl_by_sid:
                rules_by_sid.setdefault(sid, []).append(rule)

    sat = str(finding_value) == "SATISFIABLE_BUT_NOT_ENTAILED"
    rows: list[dict[str, Any]] = []
    for qsid in queried:
        qdecl = decl_by_sid[qsid]
        q_action_id = str(getattr(qdecl, "action_id", "") or "")
        qlabel = str(getattr(qdecl, "name", "") or qsid)
        qcore = _action_identity_core_tokens(qlabel)
        qpred = _action_identity_predicate_token(qlabel)
        qrules = rules_by_sid.get(qsid, [])

        for nsid, ndecl in decl_by_sid.items():
            if nsid == qsid or not getattr(ndecl, "action_id", None):
                continue
            n_action_id = str(getattr(ndecl, "action_id", "") or "")
            if q_action_id and n_action_id == q_action_id:
                continue
            nrules = rules_by_sid.get(nsid, [])
            if not nrules:
                continue

            nlabel = str(getattr(ndecl, "name", "") or nsid)
            ncore = _action_identity_core_tokens(nlabel)
            npred = _action_identity_predicate_token(nlabel)
            shared, coverage = _identity_token_overlap(qcore, ncore)
            predicate_match = bool(qpred and npred and _identity_token_equal(qpred, npred))

            # Evaluate each neighbor rule because a single symbol can be emitted
            # by both an ordinary grant and a restriction-shaped rule.
            for rule in nrules:
                modality = str(getattr(ndecl, "modality", "") or "")
                relation = str(getattr(rule, "source_relation", "") or "")
                restriction_like = (
                    modality == "must_not"
                    or relation == "necessary"
                    or bool(getattr(rule, "exceptions", ()) or ())
                )
                gaps = [g for qr in qrules if (g := _provenance_gap(qr, rule)) is not None]
                source_gap = min(gaps) if gaps else _provenance_gap(qdecl, rule)

                trigger: str | None = None
                # Strong shared content is enough.  The source-proximity branch
                # exists for nominalizations such as complain/complaint where
                # temporal wording can swamp the object tokens.
                if restriction_like:
                    if shared >= 2 and coverage >= 0.50:
                        trigger = "detached_restriction"
                    elif predicate_match and shared >= 1 and source_gap is not None and source_gap <= 600:
                        trigger = "detached_restriction"
                if trigger is None and sat and not restriction_like:
                    if shared >= 2 and coverage >= 0.55:
                        trigger = "alternate_sink"

                if trigger is None:
                    continue

                rows.append({
                    "trigger": trigger,
                    "query_symbol": qsid,
                    "query_action_id": q_action_id,
                    "query_label": qlabel,
                    "query_modality": str(getattr(qdecl, "modality", "") or ""),
                    "neighbor_symbol": nsid,
                    "neighbor_action_id": n_action_id,
                    "neighbor_label": nlabel,
                    "neighbor_rule_id": str(getattr(rule, "rule_id", "")),
                    "neighbor_relation": relation,
                    "neighbor_modality": modality,
                    "shared_tokens": shared,
                    "coverage": round(coverage, 3),
                    "predicate_match": predicate_match,
                    "source_gap": source_gap,
                    "query_source": list(dict.fromkeys(
                        text for qr in qrules for text in _source_excerpts(qr, policy_text)
                    )),
                    "neighbor_source": _source_excerpts(rule, policy_text),
                    "query_rules": [render_identity_rule(qr) for qr in qrules],
                    "neighbor_rule": render_identity_rule(rule),
                })

    # One semantic review decision per symbol pair. A pair can qualify through
    # both paths (for example a close SAT alternate that is also restriction-
    # shaped); prefer detached_restriction because it is the safety-critical
    # reason for reviewing identity, then strongest lexical evidence.
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["query_symbol"], row["neighbor_symbol"])
        rank = (
            int(row["trigger"] == "detached_restriction"),
            int(row["shared_tokens"]),
            float(row["coverage"]),
            -(row["source_gap"] if row["source_gap"] is not None else 10**9),
        )
        old = best.get(key)
        if old is None:
            best[key] = row
            continue
        old_rank = (
            int(old["trigger"] == "detached_restriction"),
            int(old["shared_tokens"]),
            float(old["coverage"]),
            -(old["source_gap"] if old["source_gap"] is not None else 10**9),
        )
        if rank > old_rank:
            best[key] = row
    return sorted(best.values(), key=lambda r: (r["query_symbol"], r["trigger"], r["neighbor_symbol"]))


def annotate_action_identity_effect_relevance(
    candidates: list[dict[str, Any]],
    *,
    claim: Any,
    verify_module: Any,
    verify_claim_fn: Any,
    expr_cls: Any,
    timeout_ms: int,
) -> list[dict[str, Any]]:
    """Annotate whether the current premise entails each neighboring proposition.

    This is a deterministic *effect* gate, not a semantic-identity test.  For an
    alternate sink, aliasing a neighbor that is not already entailed cannot turn
    the current SAT result into VALID.  Likewise, a detached restriction that is
    merely possible but not forced by the current premise cannot constrain the
    current verdict.  We therefore allow only premise-entailed neighbors to
    affect the action-identity dry-run or to trigger constrained-action CAR
    repair.  Candidate generation itself remains unchanged so existing filled
    v0.2 reviews stay applicable to current bundles.
    """
    out: list[dict[str, Any]] = []
    for row in candidates:
        enriched = dict(row)
        sid = str(row.get("neighbor_symbol") or "")
        finding = "ERROR"
        error = ""
        try:
            neighbor_expr = expr_cls.model_validate({"op": "ref", "symbol_id": sid})
            neighbor_claim = claim.model_copy(update={"conclusion": neighbor_expr})
            result = verify_claim_fn(
                claim=neighbor_claim,
                module=verify_module,
                timeout_ms=timeout_ms,
                smt_dump_session=None,
            )
            finding = answer_gates._finding_value(result.finding)
        except Exception as exc:  # diagnostic/refinement gating only
            error = f"{type(exc).__name__}: {exc}"
        enriched["neighbor_entailment_finding"] = finding
        enriched["effect_relevant"] = finding == "VALID"
        if error:
            enriched["neighbor_entailment_error"] = error
        out.append(enriched)
    return out


def select_action_identity_review_candidates(
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return the small, effect-relevant frontier worth semantic identity review.

    The two triggers have asymmetric risk:

    * detached_restriction is safety-oriented, so any premise-entailed
      restriction candidate survives for semantic review;
    * alternate_sink can create a new positive proof, so require the neighbor to
      be premise-entailed *and* to have the same modality and a compatible
      predicate before spending an LLM decision on it.

    This is only a review/frontier filter.  It does not change solver semantics.
    """
    out: list[dict[str, Any]] = []
    for row in candidates:
        if row.get("effect_relevant") is not True:
            continue
        trigger = str(row.get("trigger") or "")
        if trigger == "detached_restriction":
            out.append(row)
            continue
        if trigger != "alternate_sink":
            continue
        qmod = str(row.get("query_modality") or "")
        nmod = str(row.get("neighbor_modality") or "")
        if qmod and nmod and qmod != nmod:
            continue
        if not bool(row.get("predicate_match")):
            continue
        out.append(row)
    return out
