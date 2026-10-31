"""Scenario/question translation (``_raw_translate_*``, ``_raw_encode_*``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import (
    atom_coercion,
    bench_errors,
    console,
    leakguard,
    llm_calls,
    outcomes,
    phase2_atoms,
    phase2_coerce,
    prompts,
    question_match,
    raw_normalize,
    state,
    strict,
)

# Negation cues checked against the RAW question text (not the matched
# symbol) before flipping a verdict -- a question can legitimately be
# phrased negatively itself ("Must the tenant NOT sublet?"), in which case
# a VALID must_not_* match is already answering "yes" correctly and must
# not be flipped. This list is seeded from observed cases requiring the
# flip, none of which contained any of these cues -- not a guess at
# exhaustive coverage of every way a question can be phrased negatively.
_QUESTION_NEGATION_CUES = (
    " not ", "n't", "never", "cannot", "can't", "won't", "without",
)


def _question_text_has_negation_cue(question_text: str) -> bool:
    q = f" {(question_text or '').lower()} "
    return any(cue in q for cue in _QUESTION_NEGATION_CUES)


def _bare_outcome_sink_refs(expr: dict[str, Any]) -> list[str]:
    """Collect every symbol_id referenced as a bare ref (positive OR
    negative -- `ref(X)` unwrapped, or `not(ref(X))`) whose id looks like a
    permission/obligation sink (`looks_like_outcome_symbol`). Operates on a
    plain dict -- e.g. `premise.model_dump()` at the real call site, or a
    literal dict in tests -- so this is testable without a pydantic import.

    This is the structural half of the soundness-fix-plan.md Issue 1
    guard: a premise that asserts a may_*/must_* sink directly, with
    nothing in the scenario grounding it, predetermines the very
    conclusion being tested rather than deriving it. That failure is
    polarity-symmetric by construction -- a bare `ref(may_claim_back_25p)`
    with no grounding forces a trivial, unearned VALID exactly as readily
    as a bare `not(ref(may_claim_back_25p))` forces a trivial, unearned
    INVALID (the premise directly containing the negated conclusion is no
    more justified than it directly containing the conclusion). Both
    directions are equally capable of predetermining the outcome, so a
    bare ref is flagged regardless of how many `not`s wrap it -- polarity
    doesn't change whether the premise is doing something it shouldn't
    (hard-coding an outcome symbol's value with no textual basis), only
    which verdict direction it corrupts, and only checking one polarity
    would leave the other as an active false-negative source with no
    guard at all. Scope note: premises in this DSL are flat fact
    conjunctions, not general logical formulas -- rules (implies) live in
    the policy module, not the scenario -- so this only looks for a ref
    reached through zero or more direct `not` wrappers, not full De Morgan
    scope through every connective. If a premise Expr ever legitimately
    needs `implies`/`eq` at the top level, this will need revisiting.
    """
    from app.policy_builder.relation_rules import looks_like_outcome_symbol  # noqa: PLC0415

    found: list[str] = []

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        op = node.get("op")
        if op == "ref":
            sid = node.get("symbol_id") or ""
            if looks_like_outcome_symbol(sid):
                found.append(sid)
            return
        if op == "not":
            walk(node.get("arg"))
            return
        for child in node.get("args") or []:
            walk(child)
        for key in ("left", "right", "antecedent", "consequent", "arg"):
            if node.get(key) is not None:
                walk(node[key])

    walk(expr)
    seen: set[str] = set()
    ordered: list[str] = []
    for sid in found:
        if sid not in seen:
            seen.add(sid)
            ordered.append(sid)
    return ordered


def _premise_sink_grounded_in_scenario(
    symbol_id: str, scenario_text: str, vocab: dict[str, Any],
) -> bool:
    """Does the scenario text actually corroborate this outcome-sink
    symbol, or does the guard have only the bare symbol_id to go on?

    Reuses the same token-overlap heuristic Phase 2b's own "conclusion
    shares no content tokens with the question" check already relies on,
    rather than inventing a second matcher. This matters for calibration,
    not just code reuse: a `may_*`/`must_*` prefix isn't unique to genuine
    deontic permissions/obligations -- the same prefix convention is used
    for plain factual properties too (e.g. a scenario literally stating
    "X is mortal" legitimately grounds a symbol like `must_be_mortal`). A
    guard keyed only on the symbol_id's prefix shape, with no real
    corroboration check, would false-flag that whole class of legitimately
    grounded premises. Checking token overlap against the symbol's own
    label/description (not just presence of the symbol_id) is what tells
    a genuinely ungrounded case ("I care for her" against
    `may_help_make_decisions` -- no real overlap) apart from a grounded
    one ("X is mortal" against `must_be_mortal` -- real overlap).

    Plain token overlap alone isn't quite enough either, though -- it
    catches "topically unrelated" but not "topically related yet still
    unsettled". Example of why: the scenario "...I was approached by a
    charity asking permission to claim back my tax" genuinely shares
    tokens ("claim", "back") with `may_claim_back_25p`'s label, so plain
    overlap alone would call this grounded -- but "asking permission to"
    describes a pending request, not a fact the scenario has settled
    either way, and a premise hard-coding that symbol's value from this
    sentence alone would be exactly as ungrounded as a zero-overlap case.
    So: overlap is checked per-sentence (via discourse.py's own sentence
    splitter, not a naive regex split -- handles abbreviations/decimals
    the same way the real evidence-span parsing does), and a sentence only
    counts as grounding if it has the overlap AND isn't itself framed as a
    pending request. This is deliberately a per-sentence check, not a
    whole-scenario veto: a scenario mixing a genuine settled fact in one
    sentence with an unrelated pending request in another must still
    trust the settled one. Only when EVERY sentence containing the
    overlap is request-framed does this return False.
    """
    label = ""
    for sym in vocab.get("symbols", []):
        if sym.get("symbol_id") == symbol_id:
            label = sym.get("name") or sym.get("description") or ""
            break
    if not label:
        return False
    label_toks = question_match._symbol_tokens(symbol_id, label)

    from app.policy_builder.discourse import split_sentences  # noqa: PLC0415

    for sentence in split_sentences(scenario_text):
        sentence_toks = question_match._expand_question_tokens(sentence)
        if not (sentence_toks & label_toks):
            continue
        sentence_l = sentence.lower()
        if not any(cue in sentence_l for cue in _PENDING_REQUEST_CUES):
            return True
    # Either no overlap anywhere or every overlapping sentence was
    # request-framed -- not grounded either way.
    return False


# Phrases that frame a clause as a pending request, application, or desire
# rather than a settled fact -- "asking permission to X" or "wants to X" is
# not the same claim as "X is true". Deliberately narrow and request-verb-
# specific (not e.g. a bare "if ", which is both far too broad -- most
# scenarios legitimately use "if" for real conditions -- and already
# handled on the composition side by relation_rules.py's own hedge cues;
# this list is about a DIFFERENT thing, whether a fact has been settled at
# all, not whether a rule's antecedent is conditional).
_PENDING_REQUEST_CUES = (
    "asking", "asked for", "ask for", "asking for",
    "requesting", "requested", "request for",
    "wants to", "wanted to", "wants me to", "wanted me to",
    "would like to", "would like me to",
    "applying for", "applied for",
    "hoping to", "hopes to", "hoped to", "hope to",
)


def _finalize_premise_envelope(
    envelope: Any,
    *,
    scenario_text: str,
    vocab: dict[str, Any],
    raw_client: Any,
    model: str,
    timeout: float,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None,
) -> Any:
    """soundness-fix-plan.md Issue 1b: the deterministic backstop behind
    the prompt rule in build_premise_prompt() ("never use outcome/
    permission sinks as premise facts unless the scenario explicitly
    states the permission already holds"). The prompt rule alone was
    confirmed insufficient -- the model violates it on surface patterns
    (caregiving language, etc.) the one prompt example doesn't cover, and
    a violation here can flip a real "no" into a false "yes" -- or, in
    the opposite direction (a premise directly asserting `NOT
    may_claim_back_25p` with no textual basis), flip a real "yes" into a
    false "no". Either direction is a strictly
    worse failure than anything else Phase 2 guards against today
    (everything else fails safe, into an abstain) -- an active wrong
    answer, not a missed one -- so both polarities are covered.

    One targeted repair round-trip on first offense, naming the specific
    symbol_id and quoting the broken rule -- the same kind of specific,
    item-grounded feedback that's already worked better than a generic
    retry elsewhere in this pipeline. If the premise still asserts an
    unwarranted sink after that (or the repair call itself fails), this
    does NOT raise or abort the item -- a scenario can state other, real
    facts alongside an ungrounded one, and throwing the whole premise away
    would lose those too. Instead it flags the envelope
    (`unwarranted_sink_symbols`) so the Phase 3 verdict logic downstream
    can downgrade a PASS or FAIL that turns out to actually depend on the
    unwarranted fact, while leaving an unaffected result alone.
    """
    premise_dict = envelope.premise.model_dump()
    suspects = [
        sid for sid in _bare_outcome_sink_refs(premise_dict)
        if not _premise_sink_grounded_in_scenario(sid, scenario_text, vocab)
    ]
    if not suspects:
        return envelope

    console.warn(
        "Premise asserts outcome/permission sink(s) as a raw fact with no "
        f"scenario grounding found: {', '.join(suspects)}. Attempting a "
        "targeted repair pass …"
    )
    rule_text = (
        "Never use outcome / permission sinks (may_*, must_*) as premise "
        "facts -- in either polarity -- unless the scenario explicitly "
        "states that the permission already holds (positive) or has been "
        "denied/does not hold (negative)."
    )
    repair_payload = {
        "original_text": scenario_text,
        "candidate_envelope": json.loads(envelope.model_dump_json()),
        "validation_error": [
            {
                "loc": ["premise"],
                "msg": (
                    f"symbol_id '{sid}' is asserted as a bare fact (true or "
                    f"false) with no textual basis, but the rule it must "
                    f"follow is: {rule_text!r} Point to the exact scenario "
                    "text that states this permission or obligation already "
                    "holds or has been denied, or remove it from the premise."
                ),
            }
            for sid in suspects
        ],
    }
    try:
        repair_content = llm_calls._raw_call(
            raw_client,
            model=model,
            system_prompt=atom_coercion.build_phase2_repair_prompt(kind="premise"),
            user_payload=repair_payload,
            timeout=timeout,
            trace_label="scenario_sink_repair",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=type(envelope),
        )
        repair_dict = json.loads(repair_content)
        if not isinstance(repair_dict, dict):
            raise ValueError("repair response is not a JSON object")
        for k in ("schema_version", "translator_id", "policy_model_id", "policy_semantic_hash"):
            if k not in repair_dict or repair_dict[k] in (None, "", []):
                repair_dict[k] = getattr(envelope, k)
        raw_normalize._normalize_raw(repair_dict)
        repair_dict = phase2_coerce._coerce_phase2_envelope(repair_dict, kind="premise")
        new_envelope = type(envelope).model_validate(repair_dict)
    except Exception as repair_exc:
        # A failed repair must retain the original scenario and uncertainty.
        # Removing a fact can hide inconsistency or change the asked case.
        envelope.unsupported_fragments.append({
            "text": scenario_text,
            "reason": f"scenario grounding audit unavailable: {type(repair_exc).__name__}",
        })
        console.err(f"Premise sink repair pass failed: {repair_exc}")
        envelope.unwarranted_sink_symbols = suspects
        return envelope

    new_premise_dict = new_envelope.premise.model_dump()
    still_suspect = [
        sid for sid in _bare_outcome_sink_refs(new_premise_dict)
        if not _premise_sink_grounded_in_scenario(sid, scenario_text, vocab)
    ]
    if still_suspect:
        console.warn(
            "Premise still asserts unwarranted sink fact(s) after repair: "
            f"{', '.join(still_suspect)}. A PASS depending on this will be "
            "downgraded to abstain rather than accepted."
        )
        new_envelope.unwarranted_sink_symbols = still_suspect
        new_envelope.unsupported_fragments.append({
            "text": scenario_text, "reason": "unresolved scenario grounding: " + ", ".join(still_suspect),
        })
    else:
        console.ok("Premise sink repair pass resolved the unwarranted fact(s).")
    return new_envelope


def _raw_translate_scenario_atoms(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    scenario_text: str,
    vocab: dict[str, Any],
    user_payload: dict[str, Any],
    envelope_cls: type,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None,
) -> Any:
    """Phase 2a, CAR-atom path (local models, has_groups=False only -- see
    the call site in _raw_translate_scenario). Asks for a flat list of
    (symbol_id, polarity) facts instead of a premise Expr, deterministically
    compiles it into one via _compile_premise_atoms, and returns an
    `envelope_cls` instance -- the exact same type the full-Expr path
    returns, so callers (Phase 3 verification, the sink-repair pass in
    _finalize_premise_envelope) never need to know which path produced it.
    """
    from pydantic import BaseModel, ConfigDict, Field, ValidationError  # noqa: PLC0415

    class _Atom(BaseModel):
        model_config = ConfigDict(extra="forbid")
        symbol_id: str = Field(min_length=1, max_length=64)
        polarity: str = "positive"

    class _AtomEnvelope(BaseModel):
        model_config = ConfigDict(extra="forbid")
        schema_version: str
        translator_id: str
        policy_model_id: str
        policy_semantic_hash: str
        facts: list[_Atom] = Field(default_factory=list)
        ambiguities: list[dict[str, Any]] = Field(default_factory=list)
        unsupported_fragments: list[dict[str, Any]] = Field(default_factory=list)

    def _once() -> str:
        return llm_calls._raw_call(
            raw_client,
            model=model,
            system_prompt=phase2_atoms.build_premise_atom_prompt(),
            user_payload=user_payload,
            timeout=timeout,
            trace_label="scenario_atoms",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=_AtomEnvelope,
        )

    try:
        content = _once()
    except (TimeoutError, OSError, ConnectionError) as exc:
        console.err(f"Scenario atom encoding timed out or failed transport ({exc}); retrying once …")
        content = _once()

    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        console.err(f"Scenario atom encoding response is not valid JSON: {exc}")
        raise

    if isinstance(raw_dict, dict):
        raw_dict = phase2_atoms._coerce_phase2_atom_envelope(raw_dict, kind="premise_atoms")
    else:
        console.err(
            "Scenario atom encoding response is not a JSON object "
            f"(got {type(raw_dict).__name__}); will attempt repair"
        )
        raw_dict = atom_coercion._wrap_non_dict_phase2_response(raw_dict)

    def _build_envelope(atom_dict: dict[str, Any]) -> Any:
        premise, dropped = phase2_atoms._compile_premise_atoms(
            [f for f in (atom_dict.get("facts") or []) if isinstance(f, dict)],
            vocab=vocab,
        )
        unsupported = list(atom_dict.get("unsupported_fragments") or [])
        for sid in dropped:
            unsupported.append({
                "text": sid,
                "reason": "symbol_id did not match this item's policy vocabulary",
            })
        return envelope_cls.model_validate({
            "schema_version": atom_dict.get("schema_version") or "0.2",
            "translator_id": atom_dict.get("translator_id") or user_payload["translator_id"],
            "policy_model_id": atom_dict.get("policy_model_id") or user_payload["policy_model_id"],
            "policy_semantic_hash": (
                atom_dict.get("policy_semantic_hash") or user_payload["policy_semantic_hash"]
            ),
            "premise": premise,
            "group_instantiations": [],
            "ambiguities": atom_dict.get("ambiguities") or [],
            "unsupported_fragments": unsupported,
        })

    try:
        atoms = _AtomEnvelope.model_validate(raw_dict)
        return _build_envelope(atoms.model_dump())
    except ValidationError as first_exc:
        console.err("Scenario atom encoding failed schema validation:")
        for e in first_exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        console.err("Attempting Phase 2a atom repair pass …")
        repair_payload = {
            "original_text": scenario_text,
            "candidate_envelope": raw_dict,
            "validation_error": leakguard._safe_validation_error_details(first_exc),
        }
        try:
            repair_content = llm_calls._raw_call(
                raw_client,
                model=model,
                system_prompt=phase2_atoms.build_phase2_atom_repair_prompt(kind="premise_atoms"),
                user_payload=repair_payload,
                timeout=timeout,
                trace_label="scenario_atoms_repair",
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                response_schema=_AtomEnvelope,
            )
            repair_dict = json.loads(repair_content)
            if not isinstance(repair_dict, dict):
                raise ValueError("repair response is not a JSON object")
            repair_dict = phase2_atoms._coerce_phase2_atom_envelope(repair_dict, kind="premise_atoms")
            atoms = _AtomEnvelope.model_validate(repair_dict)
            return _build_envelope(atoms.model_dump())
        except Exception as repair_exc:
            console.err(f"Scenario atom repair also failed: {repair_exc}")
            raise first_exc from repair_exc


def _raw_translate_scenario(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    scenario_text: str,
    module: Any,
    translator_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
) -> Any:
    """Phase 2a: scenario → premise Expr (Scenario factor of the entailment)."""
    from app.dsl.ast import Expr  # noqa: PLC0415
    from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
    from app.llm.services import policy_vocabulary  # noqa: PLC0415
    from pydantic import BaseModel, ConfigDict, Field, ValidationError  # noqa: PLC0415

    from app.llm.benchmark_schemas import _BenchPremiseEnvelope  # noqa: PLC0415

    full_vocab = policy_vocabulary(module)
    # Progressive initial pass: retain policy facts/premise symbols, but do not
    # expose unrelated generated modal closure siblings to scenario translation.
    # This filtering is structural and question-blind.
    filtered_vocab = outcomes.initial_scenario_vocabulary(module, full_vocab)
    has_groups = bool(filtered_vocab.get("groups"))

    user_payload = {
        "translator_id":        translator_id,
        "policy_model_id":      module.module_id,
        "policy_semantic_hash": module_semantic_hash(module),
        "scenario":              scenario_text,
        "policy_vocabulary":     filtered_vocab,
    }

    # The atom shortcut cannot carry the required semantic audit, so the
    # benchmark always uses the full envelope path regardless of provider.
    use_atom_shortcut = False
    if use_atom_shortcut and state._LLM_PROVIDER_NAME == "ollama" and not has_groups:
        # See the "Phase 2 CAR-atom path" comment above _resolve_atom_symbol_id
        # for why: this item has no groups, so its premise is guaranteed to
        # reduce to the flat bool-true/ref-or-not/and(args) shape
        # _compile_premise_atoms builds deterministically -- no reason to
        # ask a local model to author that Expr JSON by hand.
        envelope = _raw_translate_scenario_atoms(
            raw_client=raw_client,
            model=model,
            timeout=timeout,
            scenario_text=scenario_text,
            vocab=filtered_vocab,
            user_payload=user_payload,
            envelope_cls=_BenchPremiseEnvelope,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )
        return _finalize_premise_envelope(
            envelope,
            scenario_text=scenario_text,
            vocab=filtered_vocab,
            raw_client=raw_client,
            model=model,
            timeout=timeout,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )

    def _once() -> str:
        return llm_calls._raw_call(
            raw_client,
            model=model,
            system_prompt=prompts.build_premise_prompt(has_groups=bool(filtered_vocab.get("groups"))),
            user_payload=user_payload,
            timeout=timeout,
            trace_label="scenario",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=_BenchPremiseEnvelope,
        )

    try:
        content = _once()
    except (TimeoutError, OSError, ConnectionError) as exc:
        # One automatic retry on timeout / transport failure only.
        console.err(f"Scenario encoding timed out or failed transport ({exc}); retrying once …")
        content = _once()

    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        console.err(f"Scenario encoding response is not valid JSON: {exc}")
        raise

    if isinstance(raw_dict, dict):
        raw_normalize._normalize_raw(raw_dict)
        raw_dict = phase2_coerce._coerce_phase2_envelope(raw_dict, kind="premise")
    else:
        # e.g. the whole response was a bare `true`/`false` rather than an
        # envelope object. Don't give up here --
        # wrap it so it flows into the normal validate/repair path below
        # instead of a hard, unrepaired abort. The raw value is preserved
        # under a marker key so the repair prompt still sees what the model
        # actually said, not just "everything was missing".
        console.err(f"Scenario encoding response is not a JSON object (got {type(raw_dict).__name__}); will attempt repair")
        raw_dict = atom_coercion._wrap_non_dict_phase2_response(raw_dict)
    bare_fragment = raw_normalize._bare_unsupported_fragment_shape(raw_dict)
    if bare_fragment is not None:
        console.err(
            "Scenario encoding could not match the text to the policy "
            f"vocabulary: {bare_fragment['reason'] or '(no reason given)'}"
        )
        raise ValueError(
            f"Scenario encoding returned no matchable premise: {bare_fragment['text'][:200]}"
        )
    content = json.dumps(raw_dict, ensure_ascii=False)

    class _ScenarioSemanticAudit(BaseModel):
        model_config = ConfigDict(extra="forbid")
        supported: bool
        reason: str

    def _finalize(envelope: Any) -> Any:
        finalized = _finalize_premise_envelope(
            envelope,
            scenario_text=scenario_text,
            vocab=filtered_vocab,
            raw_client=raw_client,
            model=model,
            timeout=timeout,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )
        audit_payload = {
            "scenario": scenario_text,
            "candidate_premise": finalized.premise.model_dump(),
            "policy_vocabulary": filtered_vocab,
        }
        audit_prompt = "\n".join([
            "You are a strict scenario-grounding auditor.",
            "Decide whether candidate_premise contains only facts explicitly",
            "stated in scenario using the supplied policy_vocabulary.",
            "Do not accept lexical similarity, intent, relationship, request,",
            "plausible inference, or an unstated complement as support.",
            "If any asserted fact is unsupported or mapping is ambiguous, set",
            "supported=false. Return only {\"supported\":true|false,\"reason\":\"...\"}.",
        ])
        try:
            audit_content = llm_calls._raw_call(
                raw_client, model=model, system_prompt=audit_prompt,
                user_payload=audit_payload, timeout=timeout,
                trace_label="scenario_semantic_audit", run_dir=run_dir,
                call_counter=call_counter, replay_dir=replay_dir,
                response_schema=_ScenarioSemanticAudit,
            )
            audit = _ScenarioSemanticAudit.model_validate_json(audit_content)
        except bench_errors.OfflineSecondarySkip as exc:
            # Three-step offline protocol: drop the LLM audit, keep the
            # compiled premise, tag llm_audit=skipped. Do NOT treat skip as
            # supported=false (that would inject an unsupported fragment)
            # and do NOT stub supported=true.
            console.warn(
                f"scenario semantic audit skipped ({exc}) — "
                "llm_audit=skipped; keeping the compiled premise."
            )
            return finalized
        except Exception as exc:
            if state._CONSUME_BUNDLE_MODE:
                console.warn(
                    f"scenario semantic audit unavailable ({type(exc).__name__}: {exc}) — "
                    "llm_audit=skipped; keeping the compiled premise."
                )
                return finalized
            audit = _ScenarioSemanticAudit(
                supported=False, reason=f"semantic audit unavailable: {type(exc).__name__}",
            )
        if audit.supported:
            return finalized
        return finalized.model_copy(update={
            "unsupported_fragments": [*finalized.unsupported_fragments, {
                "text": scenario_text,
                "reason": f"scenario-grounding audit abstained: {audit.reason}",
            }],
        })

    try:
        return _finalize(_BenchPremiseEnvelope.model_validate_json(content))
    except ValidationError as first_exc:
        console.err("Scenario encoding failed schema validation:")
        for e in first_exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        # LLM repair fallback (mirrors _raw_formalize_repair).
        console.err("Attempting Phase 2a repair pass …")
        repair_payload = {
            "original_text": scenario_text,
            "candidate_envelope": raw_dict,
            # Not first_exc.errors() directly -- Pydantic embeds the raw
            # exception object in ctx.error for any error raised from a
            # custom validator's `raise ValueError(...)` (exactly what
            # "enum requires enum_id and enum_member" is), and that's not
            # JSON-serializable. json.loads(first_exc.json()) is Pydantic's
            # own JSON-safe serialization of the same error detail -- the
            # raw .errors() call here crashed
            # the repair pass itself with "Object of type ValueError is
            # not JSON serializable", before the repair LLM call ever went
            # out, masking whatever the repair might otherwise have fixed.
            "validation_error": leakguard._safe_validation_error_details(first_exc),
        }
        try:
            repair_content = llm_calls._raw_call(
                raw_client,
                model=model,
                system_prompt=atom_coercion.build_phase2_repair_prompt(kind="premise"),
                user_payload=repair_payload,
                timeout=timeout,
                trace_label="scenario_repair",
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                response_schema=_BenchPremiseEnvelope,
            )
            repair_dict = json.loads(repair_content)
            if not isinstance(repair_dict, dict):
                raise ValueError("repair response is not a JSON object")
            for k in (
                "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
            ):
                if k not in repair_dict or repair_dict[k] in (None, "", []):
                    repair_dict[k] = raw_dict.get(k) or user_payload.get(k)
            raw_normalize._normalize_raw(repair_dict)
            repair_dict = phase2_coerce._coerce_phase2_envelope(repair_dict, kind="premise")
            return _finalize(_BenchPremiseEnvelope.model_validate_json(
                json.dumps(repair_dict, ensure_ascii=False)
            ))
        except Exception as repair_exc:
            console.err(f"Scenario repair also failed: {repair_exc}")
            raise first_exc from repair_exc


def _raw_encode_question_atoms(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    question_text: str,
    outcome_candidates: list[str],
    user_payload: dict[str, Any],
    envelope_cls: type,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None,
) -> Any:
    """Phase 2b, CAR-atom path (local models, has_groups=False only -- see
    the call site in _raw_encode_question). Asks for a flat selection from
    `outcome_candidates` instead of a conclusion Expr, deterministically
    compiles it into one via _compile_conclusion_atoms, and returns an
    `envelope_cls` instance -- the exact same type the full-Expr path
    returns.
    """
    from pydantic import BaseModel, ConfigDict, Field, ValidationError  # noqa: PLC0415

    class _AtomEnvelope(BaseModel):
        model_config = ConfigDict(extra="forbid")
        schema_version: str
        translator_id: str
        policy_model_id: str
        policy_semantic_hash: str
        question_kind: str = "OTHER"
        matched_outcome_candidates: list[Any] = Field(default_factory=list)
        ambiguities: list[dict[str, Any]] = Field(default_factory=list)
        unsupported_fragments: list[dict[str, Any]] = Field(default_factory=list)

    def _once() -> str:
        return llm_calls._raw_call(
            raw_client,
            model=model,
            system_prompt=phase2_atoms.build_question_atom_prompt(),
            user_payload=user_payload,
            timeout=timeout,
            trace_label="question_atoms",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=_AtomEnvelope,
        )

    try:
        content = _once()
    except (TimeoutError, OSError, ConnectionError) as exc:
        console.err(f"Question atom encoding timed out or failed transport ({exc}); retrying once …")
        content = _once()

    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        console.err(f"Question atom encoding response is not valid JSON: {exc}")
        raise

    if isinstance(raw_dict, dict):
        raw_dict = phase2_atoms._coerce_phase2_atom_envelope(raw_dict, kind="question_atoms")
    else:
        console.err(
            "Question atom encoding response is not a JSON object "
            f"(got {type(raw_dict).__name__}); will attempt repair"
        )
        raw_dict = atom_coercion._wrap_non_dict_phase2_response(raw_dict)

    def _build_envelope(atom_dict: dict[str, Any]) -> Any:
        conclusion, matched, dropped = phase2_atoms._compile_conclusion_atoms(
            list(atom_dict.get("matched_outcome_candidates") or []),
            outcome_candidates=outcome_candidates,
            question_kind=str(atom_dict.get("question_kind") or ""),
            question_text=question_text,
        )
        unsupported = list(atom_dict.get("unsupported_fragments") or [])
        for entry in dropped:
            if phase2_atoms._CONCLUSION_REJECT_MARK in entry:
                text, reason = entry.split(phase2_atoms._CONCLUSION_REJECT_MARK, 1)
                unsupported.append({"text": text, "reason": f"selection rejected: {reason}"})
            else:
                unsupported.append({
                    "text": entry,
                    "reason": "symbol_id was not one of the given outcome_candidates",
                })
        return envelope_cls.model_validate({
            "schema_version": atom_dict.get("schema_version") or "0.2",
            "translator_id": atom_dict.get("translator_id") or user_payload["translator_id"],
            "policy_model_id": atom_dict.get("policy_model_id") or user_payload["policy_model_id"],
            "policy_semantic_hash": (
                atom_dict.get("policy_semantic_hash") or user_payload["policy_semantic_hash"]
            ),
            "question_kind": atom_dict.get("question_kind") or "OTHER",
            "matched": matched,
            "conclusion": conclusion,
            "ambiguities": atom_dict.get("ambiguities") or [],
            "unsupported_fragments": unsupported,
        })

    try:
        atoms = _AtomEnvelope.model_validate(raw_dict)
        return _build_envelope(atoms.model_dump())
    except ValidationError as first_exc:
        console.err("Question atom encoding failed schema validation:")
        for e in first_exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        console.err("Attempting Phase 2b atom repair pass …")
        repair_payload = {
            "original_text": question_text,
            "candidate_envelope": raw_dict,
            "validation_error": leakguard._safe_validation_error_details(first_exc),
        }
        try:
            repair_content = llm_calls._raw_call(
                raw_client,
                model=model,
                system_prompt=phase2_atoms.build_phase2_atom_repair_prompt(kind="question_atoms"),
                user_payload=repair_payload,
                timeout=timeout,
                trace_label="question_atoms_repair",
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                response_schema=_AtomEnvelope,
            )
            repair_dict = json.loads(repair_content)
            if not isinstance(repair_dict, dict):
                raise ValueError("repair response is not a JSON object")
            repair_dict = phase2_atoms._coerce_phase2_atom_envelope(repair_dict, kind="question_atoms")
            atoms = _AtomEnvelope.model_validate(repair_dict)
            return _build_envelope(atoms.model_dump())
        except Exception as repair_exc:
            console.err(f"Question atom repair also failed: {repair_exc}")
            raise first_exc from repair_exc


def _raw_encode_question(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    question_text: str,
    module: Any,
    outcome_candidates: list[str],
    translator_id: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
    unsupported_fragments: Any = None,
) -> Any:
    """Phase 2b: question → conclusion Expr (Answer(Question) factor)."""
    from app.dsl.ast import Expr  # noqa: PLC0415
    from app.dsl.hashes import module_semantic_hash  # noqa: PLC0415
    from app.llm.services import policy_vocabulary  # noqa: PLC0415
    from pydantic import BaseModel, ConfigDict, Field, ValidationError  # noqa: PLC0415

    from app.llm.benchmark_schemas import _BenchQuestionEnvelope  # noqa: PLC0415

    full_vocab = policy_vocabulary(module)
    # Structural, question-blind narrowing: Phase 2b sees only source-backed
    # outcome families chosen before looking at the question text.
    filtered_vocab = outcomes.initial_question_vocabulary(full_vocab, outcome_candidates)
    modal_families = outcomes.initial_modal_families(module, outcome_candidates)
    has_groups = bool(filtered_vocab.get("groups"))
    rules_ctx = outcomes.outcome_candidate_context(module, outcome_candidates)

    user_payload = {
        "translator_id":        translator_id,
        "policy_model_id":      module.module_id,
        "policy_semantic_hash": module_semantic_hash(module),
        "question":              question_text,
        "outcome_candidates":    outcome_candidates,
        "outcome_modal_families": modal_families,
        "outcome_candidate_rules": rules_ctx,
        "policy_vocabulary":     filtered_vocab,
    }

    # Keep provider behavior uniform: the shortcut lacks semantic-link audit.
    use_atom_shortcut = False
    if use_atom_shortcut and state._LLM_PROVIDER_NAME == "ollama" and not has_groups:
        # See the "Phase 2 CAR-atom path" comment above _resolve_atom_symbol_id
        # for why: with no groups this item's conclusion is guaranteed to
        # reduce to the flat bool-false/ref/not(ref)/or(args) shape
        # _compile_conclusion_atoms builds deterministically from a
        # selection out of outcome_candidates (polarity=negative -> not(ref))
        # selection out of outcome_candidates -- no reason to ask a local
        # model to author that Expr JSON by hand.
        return _raw_encode_question_atoms(
            raw_client=raw_client,
            model=model,
            timeout=timeout,
            question_text=question_text,
            outcome_candidates=outcome_candidates,
            user_payload=user_payload,
            envelope_cls=_BenchQuestionEnvelope,
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
        )

    def _once() -> str:
        return llm_calls._raw_call(
            raw_client,
            model=model,
            system_prompt=prompts.build_question_prompt(has_groups=bool(filtered_vocab.get("groups"))),
            user_payload=user_payload,
            timeout=timeout,
            trace_label="question",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=_BenchQuestionEnvelope,
        )

    class _QuestionSemanticAudit(BaseModel):
        model_config = ConfigDict(extra="forbid")
        supported: bool
        reason: str

    def _require_semantic_link(envelope: Any) -> Any:
        """Annotate semantic-link problems without preventing Phase 3.

        Deterministic and LLM semantic audits still set ``matched=false`` and
        retain an unsupported diagnostic when they reject the mapping. That
        forces the final answer layer to abstain, but verifier-first benchmark
        flow deliberately keeps the typed candidate so SAT/UNSAT evidence can
        localize refinement. Structural/schema failure to obtain a typed Expr is
        still a hard stop elsewhere.

        Explicit offline omission is recorded as a skipped secondary audit.
        Neither audit proves correspondence to the natural-language source.
        """
        det_ok, det_reason = strict._deterministic_semantic_audit(
            question_text, envelope.conclusion, outcome_candidates, module,
            unsupported_fragments=unsupported_fragments,
        )
        if not det_ok:
            console.warn(f"deterministic semantic audit: {det_reason}")
            return envelope.model_copy(update={
                "matched": False,
                "unsupported_fragments": [*envelope.unsupported_fragments, {
                    "text": question_text,
                    "reason": f"deterministic semantic audit abstained: {det_reason}",
                }],
            })
        console.ok(f"deterministic semantic audit: {det_reason}")
        audit_payload = {
            "question": question_text,
            "candidate_conclusion": envelope.conclusion.model_dump(),
            "outcome_candidates": outcome_candidates,
            "outcome_modal_families": modal_families,
            "outcome_candidate_rules": rules_ctx,
        }
        audit_prompt = "\n".join([
            "You are a semantic-link auditor.",
            "Decide whether candidate_conclusion expresses exactly the claim",
            "asked in question using the declared policy vocabulary. A factual",
            "symbol need not have a governing rule to be a valid query.",
            "Do not infer equivalence from topical similarity, token overlap,",
            "or a plausible policy result. A topical neighbor -- same subject,",
            "different asserted action or status -- is not the same claim. Being",
            "more specific or more general than the question's own wording is",
            "not by itself a mismatch -- judge whether it's the SAME asserted",
            "action, not how broadly the question happened to phrase it.",
            "outcome_candidates are source-backed rule outputs. outcome_modal_families",
            "may additionally authorize the declared may/must/must_not query symbol for",
            "the SAME source-backed action; using such a sibling is not by itself a mismatch.",
            "A permission question (\"can I X?\") asks may_X. A conclusion built from",
            "a ban of X -- ref(must_not_X) or not(ref(must_not_X)) -- is NOT the same",
            "claim: it asserts, or denies, the ban rather than the permission.",
            "Return supported=false for it. A ban of a different action is a",
            "topical neighbor.",
            "Claim-restricting qualifiers in the question (time bound, unpaid vs",
            "paid, only/solely, legal form, means, named rate/amount) must appear",
            "in the conclusion symbol or its governing rule; a generic sink that",
            "drops them is not the asked claim.",
            "Do not treat proving must_X as a yes to 'is X not required?', proving",
            "must_Z as a yes to 'may they refuse Z?', or proving must_two_Y as a",
            "yes to 'is only one Y OK?'. Those are inverted speech acts.",
            "When uncertain whether sink ≡ question claim, return supported=false.",
            'Return only {"supported": true|false, "reason": "..."}.',
        ])
        try:
            content = llm_calls._raw_call(
                raw_client, model=model, system_prompt=audit_prompt,
                user_payload=audit_payload, timeout=timeout,
                trace_label="question_semantic_audit", run_dir=run_dir,
                call_counter=call_counter, replay_dir=replay_dir,
                response_schema=_QuestionSemanticAudit,
            )
            audit = _QuestionSemanticAudit.model_validate_json(content)
        except bench_errors.OfflineSecondarySkip as exc:
            console.warn(f"question semantic audit skipped in offline mode: {exc}")
            return envelope
        except Exception as exc:
            return envelope.model_copy(update={
                "matched": False,
                "unsupported_fragments": [*envelope.unsupported_fragments, {
                    "text": question_text,
                    "reason": f"question semantic audit unavailable: {type(exc).__name__}",
                }],
            })
        if audit.supported:
            return envelope
        return envelope.model_copy(update={
            "matched": False,
            "unsupported_fragments": [*envelope.unsupported_fragments, {
                "text": question_text,
                "reason": f"semantic-link audit abstained: {audit.reason}",
            }],
        })

    try:
        content = _once()
    except (TimeoutError, OSError, ConnectionError) as exc:
        console.err(f"Question encoding timed out or failed transport ({exc}); retrying once …")
        content = _once()

    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        console.err(f"Question encoding response is not valid JSON: {exc}")
        raise

    if isinstance(raw_dict, dict):
        raw_normalize._normalize_raw(raw_dict)
        raw_dict = phase2_coerce._coerce_phase2_envelope(raw_dict, kind="question")
    else:
        # Same rationale as the premise path above --
        # wrap and let it flow into validate/repair rather than aborting
        # unrepaired.
        console.err(f"Question encoding response is not a JSON object (got {type(raw_dict).__name__}); will attempt repair")
        raw_dict = atom_coercion._wrap_non_dict_phase2_response(raw_dict)
    content = json.dumps(raw_dict, ensure_ascii=False)

    try:
        return _require_semantic_link(_BenchQuestionEnvelope.model_validate_json(content))
    except ValidationError as first_exc:
        console.err("Question encoding failed schema validation:")
        for e in first_exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        console.err("Attempting Phase 2b repair pass …")
        repair_payload = {
            "original_text": question_text,
            "candidate_envelope": raw_dict,
            # See the identical fix + comment in _raw_translate_scenario's
            # scenario-repair path above -- same bug, same fix.
            "validation_error": leakguard._safe_validation_error_details(first_exc),
        }
        try:
            repair_content = llm_calls._raw_call(
                raw_client,
                model=model,
                system_prompt=atom_coercion.build_phase2_repair_prompt(kind="question"),
                user_payload=repair_payload,
                timeout=timeout,
                trace_label="question_repair",
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                response_schema=_BenchQuestionEnvelope,
            )
            repair_dict = json.loads(repair_content)
            if not isinstance(repair_dict, dict):
                raise ValueError("repair response is not a JSON object")
            for k in (
                "schema_version", "translator_id", "policy_model_id", "policy_semantic_hash",
            ):
                if k not in repair_dict or repair_dict[k] in (None, "", []):
                    repair_dict[k] = raw_dict.get(k) or user_payload.get(k)
            raw_normalize._normalize_raw(repair_dict)
            repair_dict = phase2_coerce._coerce_phase2_envelope(repair_dict, kind="question")
            return _require_semantic_link(_BenchQuestionEnvelope.model_validate_json(
                json.dumps(repair_dict, ensure_ascii=False)
            ))
        except Exception as repair_exc:
            console.err(f"Question repair also failed: {repair_exc}")
            raise first_exc from repair_exc
