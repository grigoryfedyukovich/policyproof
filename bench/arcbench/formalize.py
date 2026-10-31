"""Heuristic sufficiency rules, ``_raw_formalize*`` and composition validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import (
    atom_coercion,
    console,
    frontier_bundle,
    leakguard,
    llm_calls,
    outcomes,
    prompts,
    question_match,
    raw_normalize,
    state,
)


def build_heuristic_sufficiency_rules(module: Any) -> list[Any]:
    """For each outcome symbol governed ONLY by necessity-shaped rules
    (see _necessity_components) -- one or more -- build a single companion
    rule ANDing all their antecedents together and asserting sufficiency:
    (X_1 ∧ X_2 ∧ ...) IMPLIES Y. Recovers "the stated criteria are also
    sufficient" as an explicit, separately-tagged, lower-confidence rule.

    This is Option 3 from the recall discussion: a "must: A. B." sentence
    only licenses necessity (¬(A∧B) → ¬outcome) -- there could be other
    unstated requirements, so a positive ("yes") proof is never available
    from that rule alone (e.g. "paid Income Tax = True" still can't prove
    a donor may claim back a refund, since the antecedent being false is
    the only thing the rule says anything about). Rather than silently assuming
    completeness (which would reopen exactly the soundness question this
    session's fixes have been closing), the companion rule is built but
    never used in the primary verification pass -- see main()'s Phase 3
    handling, which only consults it as an explicit, separately-reported
    second pass when the primary (sound) pass comes back inconclusive, and
    reports the result as a distinct verdict tier rather than a plain PASS.

    Scoped conservatively: fires when EVERY rule governing that outcome
    symbol is necessity-shaped -- i.e. nothing else in the evidence spans
    already shows there's a *different kind* of information for this
    symbol (a plain sufficiency rule from unrelated "if" text, a
    "prohibits"/"exception" rule signalling alternative pathways, etc).
    Multiple necessity rules for the SAME symbol are common and expected
    -- eligibility criteria routinely get split across several "must:"
    sentences that Phase 1 composes as separate rules. Requiring exactly one governing rule
    would treat that ordinary split as a red flag and never fire on the
    single most common shape this feature exists for. What actually
    signals "there's more to the story" is a governing rule that ISN'T
    necessity-shaped -- that's still a hard block, unchanged from before.

    This doesn't make the assumption "safe" in any absolute sense (the
    evidence spans themselves are a partial slice of a larger source
    page), just narrower than "no other information exists for this
    symbol at all," which was too strict to fire on the common case.
    """
    # A necessary condition is not evidence that it is sufficient.  Earlier
    # benchmark runs exposed this optional guessed direction as
    # PASS_HEURISTIC; even with a label, such a result is an unsupported
    # affirmative answer.  Keep this function as a compatibility no-op for
    # callers/imports, but never synthesize a rule from missing information.
    return []

    from app.dsl.ast import Expr, Rule  # noqa: PLC0415

    # Group every rule by which symbol(s) it governs as a consequent.
    rules_by_symbol: dict[str, list[Any]] = {}
    for rule in module.rules:
        assertion = rule.assertion
        consequent = (
            assertion.consequent if assertion.op.value == "implies" else assertion
        )
        for sid in question_match._collect_symbol_ids(consequent):
            rules_by_symbol.setdefault(sid, []).append(rule)

    heuristic_rules: list[Any] = []
    for symbol_id, governing_rules in rules_by_symbol.items():
        components = [outcomes._necessity_components_for_rule(r) for r in governing_rules]
        if any(c is None for c in components):
            # At least one governing rule is NOT necessity-shaped -- a
            # real signal of a different kind of information for this
            # symbol (a separate sufficiency/if rule, an exception, an
            # alternative pathway). Block entirely, as before.
            continue
        antecedents = [c[0] for c in components]
        consequents = [c[1] for c in components]
        # All governing rules should be asserting the same outcome symbol
        # via a structurally-identical consequent (typically a bare
        # ref(symbol_id)) -- if they don't agree, don't guess at how to
        # combine them.
        first_cons_ids = question_match._collect_symbol_ids(consequents[0])
        if any(question_match._collect_symbol_ids(c) != first_cons_ids for c in consequents[1:]):
            continue
        combined_antecedent = (
            antecedents[0] if len(antecedents) == 1
            else Expr(op="and", args=tuple(antecedents))
        )
        source_ids = "+".join(r.rule_id for r in governing_rules)
        source_names = "; ".join(r.name for r in governing_rules)
        heuristic_rules.append(
            Rule(
                rule_id=f"{source_ids}-heuristic",
                name=f"[heuristic — treats stated criteria as complete] {source_names}",
                assertion=Expr(op="implies", antecedent=combined_antecedent, consequent=consequents[0]),
                provenance=tuple(p for r in governing_rules for p in r.provenance),
            ),
        )
    return heuristic_rules


def _raw_formalize(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    evidence_text: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
) -> Any:
    """Call LLM directly (no output_schema) for Phase 1 and parse the result."""
    from app.llm.schemas import PolicyUnitEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    user_payload = {
        "proposal_id":  proposal_id,
        "proposer_id":  "arc_bench",
        "document_id":  document_id,
        "span_ids":     [span_id],
        "text":         evidence_text,
    }

    content = llm_calls._raw_call(
        raw_client,
        model=model,
        system_prompt=prompts.build_policy_unit_prompt(),
        user_payload=user_payload,
        timeout=timeout,
        trace_label="formalize",
        run_dir=run_dir,
        call_counter=call_counter,
        replay_dir=replay_dir,
        response_schema=PolicyUnitEnvelope,
    )

    # Normalize before validation: patch 'fragment'→'text' in unsupported_fragments
    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        console.err(f"Formalization response is not valid JSON: {exc}")
        raise
    raw_normalize._normalize_raw(raw_dict)
    content = json.dumps(raw_dict, ensure_ascii=False)

    try:
        envelope = PolicyUnitEnvelope.model_validate_json(content)
    except ValidationError as exc:
        console.err("Formalization response failed schema validation:")
        for e in exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        raise

    return envelope


# ── Phase 1 formalize modes: preprocess (multi-query) + optional repair ───────


def _raw_formalize_car_monolithic(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    evidence_text: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
) -> Any:
    """CAR atoms in one call: same relation_expr necessity guarantees as
    preprocess mode, same one-call-per-span cost as monolithic mode.

    Reuses CAR_LIST_PROMPT / AtomListEnvelope / atom_to_answer_dict from
    app.llm.services (the same production monolithic-CAR path,
    PolicyUnitFormalizationService.propose_via_car_monolithic) and
    compose_envelope_from_atoms from app.policy_builder.relation_rules, so
    this mode can't drift from what production actually runs.
    """
    from app.llm.schemas import AtomEnvelope, AtomListEnvelope, PolicyUnitEnvelope  # noqa: PLC0415
    from app.llm.services import (  # noqa: PLC0415
        CAR_LIST_PROMPT, apply_initial_car_safeguards, atom_to_answer_dict,
        retain_quantitative_coverage_gaps,
    )
    from app.policy_builder.relation_rules import compose_envelope_from_atoms  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    from app.documents.normalization import normalize_text
    from app.llm.source_alignment import align_car_source
    canonical_source = normalize_text(evidence_text)
    reply_source = frontier_bundle._car_reply_source(replay_dir, canonical_source) if replay_dir else canonical_source
    user_payload = {
        "text": reply_source,
        "known_labels": {"conditions": [], "actions": []},
    }

    content = llm_calls._raw_call(
        raw_client,
        model=model,
        system_prompt=CAR_LIST_PROMPT,
        user_payload=user_payload,
        timeout=timeout,
        trace_label="formalize_car",
        run_dir=run_dir,
        call_counter=call_counter,
        replay_dir=replay_dir,
        response_schema=AtomListEnvelope,
    )

    try:
        atom_list = AtomListEnvelope.model_validate_json(content)
    except (ValidationError, json.JSONDecodeError) as first_exc:
        # Deterministic coerce before giving up. Gemma 12B often emits empty
        # content, markdown, or {conditions, actions} lists instead of
        # {"atoms": [...]}; coerce + JSON salvage recover those without a
        # second call. An LLM repair pass is the fallback for local models
        # when coerce still can't make an envelope -- car_monolithic used to
        # abort the item instead, which zeroed a 285-item Gemma run.
        candidate = llm_calls._extract_json_value(content)
        if candidate is None:
            try:
                candidate = json.loads(content) if content else None
            except json.JSONDecodeError:
                candidate = content
        atom_list = None
        dropped = 0
        if isinstance(candidate, (dict, list)):
            coerced = atom_coercion._coerce_atom_list_envelope(candidate)
            try:
                atom_list = AtomListEnvelope.model_validate(coerced)
            except ValidationError:
                kept, dropped = atom_coercion._partial_validate_atoms(coerced, AtomEnvelope, ValidationError)
                if kept:
                    atom_list = AtomListEnvelope(atoms=kept)
        if atom_list is None and state._LLM_PROVIDER_NAME == "ollama":
            console.err(
                "CAR atom-list failed schema validation; "
                "trying one local-model repair call …"
            )
            try:
                repair_content = llm_calls._raw_call(
                    raw_client,
                    model=model,
                    system_prompt=build_atom_list_repair_prompt(),
                    user_payload={
                        "original_text": evidence_text,
                        "candidate_atoms": candidate if candidate is not None else content,
                        "validation_error": str(first_exc)[:1500],
                    },
                    timeout=timeout,
                    trace_label="formalize_car_repair",
                    run_dir=run_dir,
                    call_counter=call_counter,
                    replay_dir=replay_dir,
                    response_schema=AtomListEnvelope,
                )
                repair_candidate = llm_calls._extract_json_value(repair_content)
                if repair_candidate is None:
                    repair_candidate = json.loads(repair_content)
                coerced = atom_coercion._coerce_atom_list_envelope(repair_candidate)
                try:
                    atom_list = AtomListEnvelope.model_validate(coerced)
                except ValidationError:
                    kept, dropped = atom_coercion._partial_validate_atoms(
                        coerced, AtomEnvelope, ValidationError
                    )
                    if kept:
                        atom_list = AtomListEnvelope(atoms=kept)
            except Exception as repair_exc:
                console.err(f"CAR atom-list repair failed: {repair_exc}")
        if atom_list is None:
            console.err("CAR atom-list response failed schema validation:")
            errors = getattr(first_exc, "errors", None)
            if callable(errors):
                for e in first_exc.errors():
                    loc = " → ".join(str(x) for x in e["loc"])
                    print(f"    [{loc}]  {e['msg']}")
            else:
                print(f"    {first_exc}")
            raise
        if dropped:
            print(
                f"    → recovered via deterministic coerce, {dropped} atom(s) "
                "individually dropped (see _coerce_atom_list_envelope / "
                "_partial_validate_atoms)"
            )
        else:
            print("    → recovered via deterministic coerce (see _coerce_atom_list_envelope)")

    atom_list, alignment = align_car_source(
        atom_list, supplied_source=reply_source, canonical_source=canonical_source,
    )
    if run_dir is not None:
        (run_dir / "car_source_alignment.json").write_text(
            json.dumps(alignment, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    evidence_text = canonical_source
    atom_list, quantitative_gaps = retain_quantitative_coverage_gaps(
        atom_list, evidence_text
    )
    atom_list, safeguard_diagnostics = apply_initial_car_safeguards(
        atom_list, evidence_text
    )
    print(f"    → {len(atom_list.atoms)} atom(s) extracted/retained in one call")
    frontier_bundle._report_unsupported_atom_rate(atom_list)
    state._CAR_EXTRACTION_STATS["car_quantitative_gap_count"] = len(quantitative_gaps)
    state._CAR_EXTRACTION_STATS["car_safeguard_gap_count"] = len(safeguard_diagnostics)
    if quantitative_gaps:
        console.warn(
            f"CAR extraction omitted {len(quantitative_gaps)} quantitative source "
            "unit(s); retaining them as unsupported diagnostics."
        )
    if safeguard_diagnostics:
        console.warn(
            f"CAR safeguards retained/downgraded {len(safeguard_diagnostics)} source "
            "unit(s) as unsupported diagnostics."
        )
    atoms = [atom_to_answer_dict(atom) for atom in atom_list.atoms]
    composed = compose_envelope_from_atoms(
        atoms, proposal_id=proposal_id, document_id=document_id,
        scope_definitions=[d.model_dump(exclude_none=True) for d in atom_list.scope_definitions],
        span_id=span_id, proposer_id="arc_bench", source_text=evidence_text,
    )
    return PolicyUnitEnvelope.model_validate(composed)


# ── Composition validation (preprocess mode, --validate-composition) ──────────

def _raw_validate_composition_node(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    node_path: str,
    node_surface: str,
    proposal_id: str,
    document_id: str,
    span_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
    canonical_condition_id: Any = None,
    canonical_action_id: Any = None,
) -> dict[str, Any]:
    """Independently (re-)formalize one discourse-tree node's full surface
    text, for comparison against however preprocess mode's bottom-up
    per-leaf-then-compose pipeline formalized that same span.

    Deliberately reuses the exact CAR_LIST_PROMPT / AtomListEnvelope /
    compose_envelope_from_atoms path car_monolithic mode already uses (see
    _raw_formalize_car_monolithic) rather than a bespoke prompt, so a
    disagreement means something about the *comparison*, not about two
    independently-invented formalization strategies. canonical_condition_id
    / canonical_action_id should be the SAME callables the main run passed
    to compose_envelope_from_trees, so matching English labels land on the
    same symbol_ids on both sides instead of drifting into incomparable
    strings that look like a disagreement but aren't.

    Two known characteristics of what this can and can't meaningfully catch,
    both inherent to the atom-list representation itself, not bugs in this
    function -- see --validate-composition's own caveat and
    _raw_formalize_preprocess's "not_comparable" handling at the call site:
      - A span with no action of its own (most conjunction nodes that only
        build up an antecedent) can never produce a rule here at all --
        compose_envelope_from_atoms only emits a rule from a condition+
        action pair. Reported as not-comparable, not a disagreement.
      - A span with several conditions and ONE action (e.g. "A and B, must
        C") may come back as several independent atoms, each its own
        condition-enables-action rule, which is NOT the same claim as one
        rule with a conjunctive antecedent (A alone sufficient vs. A-and-B
        jointly required are genuinely different statements) -- a
        disagreement here may be surfacing a real strategic difference in
        how the two formalization paths handle compound antecedents, not
        necessarily an extraction error in either one. Interpret
        accordingly rather than assuming the tree-composed side is always
        the ground truth.

    Returns {"ok": bool, "assertions": list[Expr dict], "error": str|None,
    "repaired": bool, "atoms_dropped": int}. "repaired" is True only when
    the first AtomListEnvelope response failed schema validation AND a
    deterministic coerce (_coerce_atom_list_envelope) couldn't rescue it
    either, so a second LLM call (see build_atom_list_repair_prompt) was
    actually spent -- a malformed-but-coerced response still reports
    "repaired": False, same as a clean first try, since no second call was
    made either way. "atoms_dropped" is the count of individual atoms lost
    to per-atom validation after coercion (see _partial_validate_atoms) --
    nonzero only when the whole-list validate still failed post-coerce but
    SOME atoms were individually salvageable, so this happened without a
    second call either. Together these three distinguish "worked first
    time", "fixed for free" (repaired=False, atoms_dropped=0), "fixed for
    free but lost some atoms" (repaired=False, atoms_dropped>0), and
    "needed a second call to work at all" (repaired=True) -- which matters
    for judging how much this feature actually costs in practice. Never
    raises: this pass is diagnostic (see
    --validate-composition) and a malformed/unparseable validator response
    -- even after the repair retry -- must not take down a run that would
    otherwise have succeeded; it's reported via "error" instead, same
    spirit as the atom-parse-failure fallback a few hundred lines up in
    _raw_formalize_preprocess.
    """
    from app.llm.schemas import AtomEnvelope, AtomListEnvelope, PolicyUnitEnvelope  # noqa: PLC0415
    from app.llm.services import CAR_LIST_PROMPT, atom_to_answer_dict  # noqa: PLC0415
    from app.policy_builder.relation_rules import compose_envelope_from_atoms  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    user_payload = {
        "text": node_surface,
        "known_labels": {"conditions": [], "actions": []},
    }
    compose_kwargs: dict[str, Any] = {}
    if canonical_condition_id is not None:
        compose_kwargs["canonical_condition_id"] = canonical_condition_id
    if canonical_action_id is not None:
        compose_kwargs["canonical_action_id"] = canonical_action_id

    repaired = False
    atoms_dropped = 0
    try:
        content = llm_calls._raw_call(
            raw_client,
            model=model,
            system_prompt=CAR_LIST_PROMPT,
            user_payload=user_payload,
            timeout=timeout,
            trace_label=f"validate_composition_{node_path or 'root'}",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=AtomListEnvelope,
        )
        try:
            atom_list = AtomListEnvelope.model_validate_json(content)
        except ValidationError as first_exc:
            # candidate_atoms falls back to the raw string when content
            # wasn't even valid JSON, so whichever path below needs it
            # (coerce or repair) still sees exactly what the model
            # actually said rather than nothing.
            try:
                candidate_atoms = json.loads(content)
            except json.JSONDecodeError:
                candidate_atoms = content

            # Deterministic coerce FIRST -- free, and per
            # build_atom_list_repair_prompt's docstring the vast majority
            # of these failures are the same well-characterized shape
            # mistake every time (see _coerce_atom_list_envelope). Only
            # fall through to a second LLM call (a full generation, not a
            # local fix) when coerce genuinely can't make sense of it.
            atom_list = None
            dropped = 0
            if isinstance(candidate_atoms, (dict, list)):
                coerced = atom_coercion._coerce_atom_list_envelope(candidate_atoms)
                try:
                    atom_list = AtomListEnvelope.model_validate(coerced)
                except ValidationError:
                    # Coercion reshaped every atom it could, but the WHOLE
                    # list still doesn't validate -- see
                    # _partial_validate_atoms's docstring for why
                    # pydantic's own per-atom error, not another
                    # whole-list attempt, is what should decide each
                    # atom's fate from here. Only atoms that STILL don't
                    # validate individually are lost; if any survive,
                    # that's a real (if partial) recovery -- no repair
                    # call needed.
                    kept, dropped = atom_coercion._partial_validate_atoms(coerced, AtomEnvelope, ValidationError)
                    if kept:
                        atom_list = AtomListEnvelope(atoms=kept)

            if atom_list is not None:
                repaired = False
                atoms_dropped = dropped
                if dropped:
                    print(
                        f"    → recovered via deterministic coerce, {dropped} "
                        "atom(s) individually dropped (see _coerce_atom_list_envelope "
                        "/ _partial_validate_atoms)"
                    )
            else:
                # Single repair retry -- mirrors the Phase 2a
                # scenario-encoding repair fallback (see
                # build_phase2_repair_prompt's call site) in shape, but
                # with a purpose-built prompt: see
                # build_atom_list_repair_prompt's docstring for why (this
                # is a narrow, well-characterized shape mistake, not
                # open-ended content repair).
                repair_payload = {
                    "original_text": node_surface,
                    "candidate_atoms": candidate_atoms,
                    # first_exc.json() (pydantic's own JSON-safe error
                    # serialization), NOT first_exc.errors() directly -- the
                    # latter can embed a non-JSON-serializable ValueError in
                    # ctx.error for a custom-validator-raised error, which
                    # would crash THIS repair pass before the repair LLM call
                    # ever went out (see the identical comment at the Phase
                    # 2a repair call site).
                    "validation_error": leakguard._safe_validation_error_details(first_exc),
                }
                repair_content = llm_calls._raw_call(
                    raw_client,
                    model=model,
                    system_prompt=build_atom_list_repair_prompt(),
                    user_payload=repair_payload,
                    timeout=timeout,
                    trace_label=f"validate_composition_repair_{node_path or 'root'}",
                    run_dir=run_dir,
                    call_counter=call_counter,
                    replay_dir=replay_dir,
                    response_schema=AtomListEnvelope,
                )
                atom_list = AtomListEnvelope.model_validate_json(repair_content)
                repaired = True
        atoms = [atom_to_answer_dict(atom) for atom in atom_list.atoms]
        composed = compose_envelope_from_atoms(
            atoms,
            proposal_id=proposal_id,
            document_id=document_id,
            span_id=span_id,
            proposer_id="arc_bench_validator",
            scope_definitions=[d.model_dump(exclude_none=True) for d in atom_list.scope_definitions],
            **compose_kwargs,
        )
        PolicyUnitEnvelope.model_validate(composed)  # sanity check only; result unused
    except (MemoryError, RecursionError):
        raise
    except Exception as exc:  # noqa: BLE001 -- diagnostic pass, must never take the run down
        return {
            "ok": False, "assertions": [], "error": f"{type(exc).__name__}: {exc}",
            "repaired": repaired, "atoms_dropped": atoms_dropped,
        }

    assertions = [
        r["assertion"] for r in composed.get("rules", [])
        if isinstance(r, dict) and r.get("assertion")
    ]
    return {
        "ok": not bool(composed["unsupported_fragments"]), "assertions": assertions,
        "error": "incomplete CAR translation" if composed["unsupported_fragments"] else None,
        "unsupported_fragments": composed["unsupported_fragments"],
        "repaired": repaired, "atoms_dropped": atoms_dropped,
    }


def _should_validate_composition_node(leaf_count: int, max_leaves: int) -> bool:
    """Whether a node is simple enough for --validate-composition to call
    the LLM on at all (see --validate-composition-max-leaves).

    A node combining more than max_leaves atomic per-clause answers has
    its surface text span several loosely-related facts (a long run-on
    policy sentence bundling a decision, a procedural step, and a
    conditional aside is a real example, not a hypothetical -- see
    _raw_validate_composition_node's docstring), and the CAR-atom-list
    model the validator re-formalizes through naturally wants to emit one
    atom per distinct fact there, which reliably diverges in SHAPE (not
    necessarily content) from the tree's single combined Expr. Skipping
    the LLM call for these nodes entirely -- rather than calling it and
    reporting a disagreement neither side is actually wrong about -- both
    cuts real cost and keeps agree/disagree meaning what it says.
    """
    return leaf_count <= max_leaves


def _composition_node_status(
    *, validator_ok: bool, not_comparable: bool, agrees: bool,
) -> str:
    """Classify a validated (non-skipped) node: 'validator_error',
    'not_comparable', 'agree', or 'disagree'. Pure and separate from
    _should_validate_composition_node (the skip gate, checked earlier and
    before ever calling the LLM) so each decision is independently
    testable rather than tangled into one branchy block inline in
    _raw_formalize_preprocess's validation loop.
    """
    if not validator_ok:
        return "validator_error"
    if not_comparable:
        return "not_comparable"
    return "agree" if agrees else "disagree"


def _clean_composition_surface(surface: str, *, list_item_break: str) -> str:
    """Replace the discourse parser's internal LIST_ITEM_BREAK marker
    (U+E000, a genuine list-item boundary awaiting proper list-splitting
    elsewhere in discourse.py) with a plain space.

    node.surface retains this marker -- every OTHER place that sends a
    node's text to an LLM (trees_to_llm_jobs's own per-leaf job/prompt
    construction) already does this replacement before using the text;
    --validate-composition's validator call was, for a while, the one path
    that didn't, so it was sending the model raw, unrendered private-use
    codepoints sitting where a paragraph or list break should be.
    Confirmed live: several real disagreements' surface text had a literal
    "\\ue000" mid-sentence, which very plausibly confused both the
    validator's own reading of the text and, more subtly, this function's
    caller (leaf_count reflects the discourse tree's boundaries, not
    whatever an LLM reading the marker as a stray token might infer).
    Extracted as its own function -- despite being a single .replace()
    call -- specifically so it has a name and is unit-testable on its own,
    rather than an inline call buried in _raw_formalize_preprocess's
    validation loop where a regression could only be caught by a full,
    heavily-mocked end-to-end run.
    """
    return surface.replace(list_item_break, " ")


def _fold_assertions_to_expr(assertions: list[dict]) -> dict | None:
    """AND together zero or more rule assertions into one comparable Expr.

    Every rule's real content lives in "assertion" (guard is always the
    trivial True in both compose_envelope_from_trees's emit_rule_for and
    compose_envelope_from_atoms -- see either function), so this is the
    correct fold: no rules -> None (nothing asserted), one rule -> that
    assertion as-is, several -> their conjunction, matching how a single
    discourse-tree node's surface text is "one or more things jointly
    asserted by this span."
    """
    clean = [a for a in assertions if isinstance(a, dict)]
    if not clean:
        return None
    if len(clean) == 1:
        return clean[0]
    return {"op": "and", "args": clean}


def _compare_composition_exprs(composed: dict | None, validated: dict | None) -> bool:
    """True if two raw Expr dicts are equivalent up to canonicalize_expr.

    Structural equivalence (commutative reordering, double-negation
    elimination, comparison-direction normalization, EQ/NE ordering) via
    the SAME canonicalize_expr/semantic_hash already used elsewhere in this
    codebase -- not full logical/semantic equivalence (e.g. this will not
    recognize p_or_q as equivalent to not(not_p_and_not_q)). Two Nones
    (neither side asserted anything for this node) count as agreeing.
    """
    from app.dsl.ast import Expr  # noqa: PLC0415
    from app.dsl.canonicalize import canonicalize_expr, semantic_hash  # noqa: PLC0415

    if composed is None and validated is None:
        return True
    if composed is None or validated is None:
        return False
    try:
        a = canonicalize_expr(Expr.model_validate(composed))
        b = canonicalize_expr(Expr.model_validate(validated))
    except Exception:  # noqa: BLE001 -- malformed Expr shape counts as a mismatch, not a crash
        return False
    return semantic_hash(a) == semantic_hash(b)


def build_atom_prompt() -> str:
    """Use the detailed single-clause CAR prompt shared with the service."""
    from app.llm.services import ATOM_PROMPT
    return ATOM_PROMPT


def build_atom_list_repair_prompt() -> str:
    """Repair against the same closed CAR contract used for extraction."""
    from app.llm.services import CAR_LIST_REPAIR_PROMPT
    return CAR_LIST_REPAIR_PROMPT


def build_repair_prompt() -> str:
    """Optional Phase-1 repair: original paragraph + candidate PolicyUnitEnvelope → fixed envelope."""
    return "\n".join([
        "You are a policy formalization repairer. You receive:",
        "  1. original_text — the source policy paragraph",
        "  2. candidate_envelope — a PolicyUnitEnvelope JSON produced by a prior formalizer",
        "",
        "Your job is to VALIDATE and, if needed, REPAIR the candidate so that it faithfully",
        "and completely captures the normative content of original_text.",
        "",
        "Rules:",
        "  • Preserve identity fields (proposal_id, proposer_id, document_id, span_ids,",
        "    schema_version) unless they are clearly wrong.",
        "  • Keep symbol_ids and labels stable when the meaning is unchanged; only rename",
        "    or add symbols when the candidate missed or distorted a requirement.",
        "  • Fix missing rules, inverted polarities, dropped exceptions, or unsupported",
        "    fragments that should be rules (or vice-versa).",
        "  • Do not invent requirements that are absent from original_text.",
        "  • Return ONLY a valid PolicyUnitEnvelope JSON object — no prose, no markdown.",
        "",
        "INPUT is a JSON object with keys original_text and candidate_envelope.",
    ])
