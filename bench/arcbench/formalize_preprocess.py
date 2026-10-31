"""Preprocessor-driven formalisation: atom-response parsing, repair."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import (
    console,
    formalize,
    llm_calls,
    phase2_coerce,
    raw_normalize,
    vocab_ontology,
)

# NOTE: relation classification and deterministic rule construction
# (formerly _relation_from_discourse / _bool_symbol_decl / _ref / _implies /
# _necessity_implies / _compose_envelope_from_trees, defined inline here)
# now live in app.policy_builder.relation_rules, shared with production.
# _clean_symbol_id_field / _parse_group_field moved there too since
# _parse_atom_response (below) needs them; imported lazily to match this
# file's existing app.* import convention.


def _parse_atom_response(content: str, role: str | None = None) -> dict[str, Any]:
    """Parse Condition/Action/Relation atom JSON (legacy Expr shape still accepted).

    `role` is the discourse role this atom was extracted for (e.g. "root",
    "antecedent", "consequent", "scope") -- the same value already sent to
    the model in the request payload's "role" field. Passing it here lets
    this function enforce, deterministically, the instruction the prompt
    already states but cannot force on its own: "relation -- ONLY fill when
    role=root". Composition (gather_expr / atom_to_expr in relation_rules.py)
    never reads `relation` for a non-root leaf today, so a model that fills
    it anyway is currently harmless by accident, not by design -- confirmed
    live on 6 syllo-corpus atoms with role="scope" carrying relation=
    "necessary" despite the prompt saying not to. That's exactly the kind of
    fragility that turns into a live bug the moment anything downstream
    starts trusting the field more broadly. Nulling it out here, at parse
    time, removes the dependency on every future consumer remembering not
    to read it.
    """
    from app.policy_builder.relation_rules import (  # noqa: PLC0415
        clean_symbol_id_field as _clean_symbol_id_field,
    )
    from app.policy_builder.relation_rules import (
        parse_group_field as _parse_group_field,
    )

    raw = json.loads(content)
    if not isinstance(raw, dict):
        raise ValueError("atom response is not a JSON object")
    raw_normalize._normalize_raw(raw)

    # Legacy path: old expr+declarations answers still compose via expr bridge
    if "expr" in raw and "kind" not in raw and "condition" not in raw and "action" not in raw:
        decls = raw.get("declarations") or []
        if not isinstance(decls, list):
            decls = []
        expr = raw.get("expr")
        if isinstance(expr, dict):
            phase2_coerce._normalize_expr_dict(expr)
        unsupported = raw.get("unsupported")
        if isinstance(unsupported, dict) and "fragment" in unsupported and "text" not in unsupported:
            unsupported["text"] = unsupported.pop("fragment")
        return {
            "kind": "legacy",
            "condition": None,
            "action": None,
            "relation": None,
            "declarations": decls,
            "expr": expr if isinstance(expr, dict) else None,
            "unsupported": unsupported if isinstance(unsupported, dict) else None,
        }

    unsupported = raw.get("unsupported")
    if isinstance(unsupported, dict) and "fragment" in unsupported and "text" not in unsupported:
        unsupported["text"] = unsupported.pop("fragment")

    condition = raw.get("condition")
    if not isinstance(condition, dict):
        condition = None
    elif not (condition.get("label") or "").strip():
        condition = None
    else:
        pol = (condition.get("polarity") or "positive").lower()
        if pol not in ("positive", "negative"):
            pol = "positive"
        condition = {
            "label": condition["label"].strip(),
            "polarity": pol,
            "symbol_id": _clean_symbol_id_field(condition.get("symbol_id")),
            "group": _parse_group_field(condition.get("group")),
        }

    action = raw.get("action")
    if not isinstance(action, dict):
        action = None
    elif not (action.get("label") or "").strip():
        action = None
    else:
        mod = (action.get("modality") or "may").lower()
        if mod not in ("may", "must", "must_not"):
            mod = "may"
        action = {
            "label": action["label"].strip(),
            "modality": mod,
            "symbol_id": _clean_symbol_id_field(action.get("symbol_id")),
            "group": _parse_group_field(action.get("group")),
        }

    relation = raw.get("relation")
    if relation is not None:
        relation = str(relation).lower().strip()
        if relation not in (
            "necessary", "enables", "prohibits", "alternative",
            "exception", "obligation",
        ):
            console.warn(f"Atom response: invalid relation value {relation!r} dropped (not in the documented enum)")
            relation = None
    # "relation -- ONLY fill when role=root" is a rule the prompt states but
    # cannot enforce; the model does not reliably follow
    # it (see docstring above). Composition already ignores this field for
    # non-root roles, but don't leave that as the only thing stopping a
    # stray value from being trusted -- null it out at the source instead
    # of relying on every future reader of this dict to remember not to.
    if relation is not None and role and role != "root":
        relation = None

    kind = (raw.get("kind") or "").lower()
    if kind not in ("condition", "action", "procedure", "mixed", "legacy"):
        if condition and action:
            kind = "mixed"
        elif condition:
            kind = "condition"
        elif action:
            kind = "action"
        elif unsupported:
            kind = "procedure"
        else:
            kind = "mixed"

    return {
        "kind": kind,
        "condition": condition,
        "action": action,
        "relation": relation,
        "declarations": [],
        "expr": None,
        "unsupported": unsupported if isinstance(unsupported, dict) else None,
    }


# NOTE: _looks_like_outcome_symbol moved to app.policy_builder.relation_rules.


# NOTE: _merge_declarations moved to app.policy_builder.relation_rules
# (merge_declarations) — production's multi-span propose_via_discourse
# needs it now; this was unused dead code in bench itself.


def _symbol_display_name(symbol_id: str) -> str | None:
    ont = vocab_ontology._load_vocab_ontology()
    meta = (ont.get("concepts") or {}).get(symbol_id) or {}
    if meta.get("display"):
        return str(meta["display"])
    return None


# NOTE: _bool_symbol_decl / _group_decl / _ref / _not_ref / _implies /
# _negate_expr / _necessity_implies / _compose_envelope_from_trees moved to
# app.policy_builder.relation_rules (shared with production). Imported
# lazily in _raw_formalize_preprocess, the only caller.


def _import_preprocessor():
    """Import the discourse-structure preprocessor.

    Canonical home is app.policy_builder.discourse (shared with production);
    falls back to a standalone nl2logic_preprocessor.py on sys.path for
    anyone still working from an old checkout that hasn't picked up the
    thin bench/nl2logic_preprocessor.py compatibility shim.
    """
    try:
        from app.policy_builder.discourse import (  # noqa: PLC0415
            Node,
            process_text,
            reconstruct,
            trees_to_llm_jobs,
        )
        return process_text, trees_to_llm_jobs, reconstruct, Node
    except ImportError:
        pass
    try:
        from nl2logic_preprocessor import (  # type: ignore
            Node,
            process_text,
            reconstruct,
            trees_to_llm_jobs,
        )
        return process_text, trees_to_llm_jobs, reconstruct, Node
    except ImportError as exc:
        raise ImportError(
            "Could not import the discourse preprocessor from "
            "app.policy_builder.discourse or nl2logic_preprocessor.py. "
            "Make sure you ran: pip install -e '.[llm]' from the repo root."
        ) from exc


def _raw_formalize_preprocess(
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
    vocab_path: Path | None = None,
    vocab_embed: bool = False,
    vocab_learn: bool = False,
    validate_composition: bool = False,
    validate_composition_max_leaves: int = 2,
) -> Any:
    """Phase 1 preprocess mode: split → per-clause LLM → compose envelope.

    Returns (PolicyUnitEnvelope, witness_premise_facts) -- the second
    element is a list of Expr-fragment dicts Skolemized from any "Some X
    are Y" atoms in this evidence span (see compose_envelope_from_trees),
    for the caller to fold into Phase 2a's premise. Empty for evidence with
    no existential ("some") clauses.

    validate_composition (see --validate-composition): after the normal
    bottom-up compose, independently reformalize every internal
    discourse-tree node's own surface text with a separate LLM call and
    compare against what bottom-up composition produced there. Purely
    diagnostic -- printed and written to
    preprocess_composition_validation.json, never changes the returned
    envelope or the run's verdict. A node whose own surface span carries no
    action (most conjunction nodes that only build up an antecedent, e.g.
    "A and B" before a later "then C") reports as not-comparable rather
    than agree/disagree: the CAR-atom-list path this reuses can only emit a
    rule from a condition+action pair, so it structurally cannot produce a
    bare conjunction-of-facts to compare against, regardless of whether the
    bottom-up composition was right.

    validate_composition_max_leaves: a node combining more than this many
    atomic per-clause answers (see count_leaf_nodes) is skipped entirely --
    no LLM call made -- rather than scored agree/disagree. Confirmed live
    on two real items: a long, multi-fact policy sentence gets reliably
    decomposed differently by the two paths (several independent CAR atoms
    vs. one combined Expr) for reasons that are about decomposition
    granularity, not content correctness, which was swamping the
    agree/disagree signal with structural noise neither side is actually
    wrong about. Default 2 -- the simplest possible combination (e.g. one
    antecedent leaf + one consequent leaf) -- based on that evidence; raise
    it to score more (noisier) nodes, or to 1 to disable comparison
    entirely while still seeing the discourse-tree structure itself.
    """
    from app.llm.schemas import PolicyUnitEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415
    try:
        from app.policy_builder.discourse import LIST_ITEM_BREAK  # noqa: PLC0415
    except ImportError:
        LIST_ITEM_BREAK = "\ue000"  # matches discourse.py's own definition

    process_text, trees_to_llm_jobs, _reconstruct, _Node = _import_preprocessor()

    trees = process_text(evidence_text)
    jobs = trees_to_llm_jobs(trees)

    print()
    console.field("Preprocess trees", str(len(trees)))
    console.field("Atomic LLM jobs", str(len(jobs)))
    for i, t in enumerate(trees):
        print(f"    [{i}] {t.type:12s}  {t.surface[:90]}")
    print()

    if run_dir is not None:
        (run_dir / "preprocess_trees.json").write_text(
            json.dumps([t.to_dict() for t in trees], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        (run_dir / "preprocess_jobs.json").write_text(
            json.dumps(jobs, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    answers: dict[str, dict[str, Any]] = {}
    atom_prompt = formalize.build_atom_prompt()
    known_condition_labels: list[str] = []
    known_action_labels: list[str] = []
    known_group_labels: list[str] = []

    skipped_ids: list[str] = []
    for job in jobs:
        role = job.get("role") or "root"
        # Elaboration / pure colon-list heads never contribute rules — skip
        # the LLM. Substantive dangling-colon clauses are now role=root
        # (see discourse._is_pure_list_intro) so they reach the formalizer.
        if role in ("general", "list_head"):
            answers[job["id"]] = {
                "kind": "procedure",
                "condition": None,
                "action": None,
                "relation": None,
                "declarations": [],
                "expr": None,
                "unsupported": None,
            }
            skipped_ids.append(job["id"])
            print(f"    skip LLM [{job['id']}] role={role} (elaboration/list head)")
            continue

        payload = {
            "clause": job["clause"],
            "parent_type": job.get("parent_type") or "",
            "parent_connectors": job.get("parent_connectors") or [],
            "discourse": job.get("discourse") or "",
            "role": role,
            "pattern": job.get("pattern") or "",
            "sentence_index": job.get("sentence_index"),
            "path": job.get("path"),
            "known_labels": {
                "conditions": list(known_condition_labels),
                "actions": list(known_action_labels),
                "groups": list(known_group_labels),
            },
        }
        from app.llm.schemas import AtomEnvelope  # noqa: PLC0415

        content = llm_calls._raw_call(
            raw_client,
            model=model,
            system_prompt=atom_prompt,
            user_payload=payload,
            timeout=timeout,
            trace_label=f"atom_{job['id']}",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=AtomEnvelope,
        )
        try:
            parsed = _parse_atom_response(content, role=role)
        except Exception as exc:
            console.warn(f"Atom {job['id']} parse failed ({exc}); treating as unsupported")
            parsed = {
                "kind": "procedure",
                "condition": None,
                "action": None,
                "relation": None,
                "declarations": [],
                "expr": None,
                "unsupported": {
                    "text": job["clause"],
                    "reason": f"atom formalization failed: {exc}",
                },
            }
        answers[job["id"]] = parsed
        if isinstance(parsed.get("condition"), dict):
            lab = (parsed["condition"].get("label") or "").strip()
            if lab and lab not in known_condition_labels:
                known_condition_labels.append(lab)
            grp = parsed["condition"].get("group")
            if isinstance(grp, dict):
                rlab = (grp.get("role_label") or "").strip()
                if rlab and rlab not in known_group_labels:
                    known_group_labels.append(rlab)
        if isinstance(parsed.get("action"), dict):
            lab = (parsed["action"].get("label") or "").strip()
            if lab and lab not in known_action_labels:
                known_action_labels.append(lab)
            grp = parsed["action"].get("group")
            if isinstance(grp, dict):
                rlab = (grp.get("role_label") or "").strip()
                if rlab and rlab not in known_group_labels:
                    known_group_labels.append(rlab)

    # Deterministic vocabulary normalization: synonym labels → one symbol_id
    # Safety net: if every job was skipped (list_head/general), composition
    # would yield an empty PolicyUnitEnvelope and fail schema validation with
    # zero LLM calls — a silent DEFERRED that hides recoverable content. Re-run
    # the single longest clause as role=root so the atom formalizer still sees it.
    if jobs and len(skipped_ids) == len(jobs):
        fallback = max(jobs, key=lambda j: len((j.get("clause") or "").split()))
        fid = fallback["id"]
        print(
            f"    ⚠ all {len(jobs)} job(s) skipped — forcing LLM on [{fid}] "
            f"as role=root (substantive fallback)"
        )
        role = "root"
        payload = {
            "clause": fallback.get("clause") or "",
            "parent_type": fallback.get("parent_type") or "",
            "parent_connectors": fallback.get("parent_connectors") or [],
            "discourse": fallback.get("discourse") or "",
            "role": role,
            "pattern": fallback.get("pattern") or "",
            "sentence_index": fallback.get("sentence_index"),
            "path": fallback.get("path"),
            "known_labels": {
                "conditions": list(known_condition_labels),
                "actions": list(known_action_labels),
                "groups": list(known_group_labels),
            },
        }
        from app.llm.schemas import AtomEnvelope  # noqa: PLC0415

        content = llm_calls._raw_call(
            raw_client,
            model=model,
            system_prompt=atom_prompt,
            user_payload=payload,
            timeout=timeout,
            trace_label=f"atom_{fid}_fallback",
            run_dir=run_dir,
            call_counter=call_counter,
            replay_dir=replay_dir,
            response_schema=AtomEnvelope,
        )
        try:
            parsed = _parse_atom_response(content, role=role)
        except Exception as exc:
            console.warn(f"Fallback atom {fid} parse failed ({exc}); treating as unsupported")
            parsed = {
                "kind": "procedure",
                "condition": None,
                "action": None,
                "relation": None,
                "declarations": [],
                "expr": None,
                "unsupported": {
                    "text": fallback.get("clause") or "",
                    "reason": f"fallback atom formalization failed: {exc}",
                },
            }
        answers[fid] = parsed
        skipped_ids.clear()

    vocab_map = vocab_ontology._normalize_vocabulary(
        answers,
        ontology_path=vocab_path,
        use_embeddings=vocab_embed,
    )
    metrics = {}
    if isinstance(vocab_map, dict) and "_metrics" in vocab_map:
        metrics = vocab_map.pop("_metrics") or {}
    if vocab_map:
        console.field(
            "Vocab normalize",
            f"{len(vocab_map)} label(s) → symbol_id"
            + (
                f"  (ontology={metrics.get('ontology_hits', 0)} "
                f"novel={metrics.get('novel_slugs', 0)} "
                f"merge={metrics.get('batch_merges', 0)} "
                f"embed={metrics.get('embed_hits', 0)})"
                if metrics else ""
            ),
        )
        for lab, sid in sorted(vocab_map.items()):
            print(f"      {lab!r:40s} → {sid}")

    if run_dir is not None:
        (run_dir / "preprocess_car_atoms.json").write_text(
            json.dumps(answers, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        (run_dir / "preprocess_vocab.json").write_text(
            json.dumps({"labels": vocab_map, "metrics": metrics}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    if vocab_learn:
        learn_report = vocab_ontology._learn_vocab_from_answers(
            answers, ontology_path=vocab_path, dry_run=False
        )
        console.field(
            "Vocab learn",
            f"+{learn_report['added_labels']} label(s), "
            f"+{learn_report['new_concepts']} concept(s) → {learn_report['path']}",
        )
        for sid, lab in learn_report.get("details_labels") or []:
            print(f"      learn {lab!r:40s} → {sid}")
        if run_dir is not None:
            (run_dir / "preprocess_vocab_learn.json").write_text(
                json.dumps(learn_report, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

    from app.policy_builder.relation_rules import (  # noqa: PLC0415
        compose_envelope_from_trees,
    )

    witness_premise_facts: list[dict] = []
    node_expr_trace: dict[str, dict] = {}
    composed = compose_envelope_from_trees(
        trees=trees,
        answers=answers,
        jobs=jobs,
        proposal_id=proposal_id,
        document_id=document_id,
        span_id=span_id,
        proposer_id="arc_bench",
        canonical_condition_id=vocab_ontology._canonical_condition_id,
        canonical_action_id=vocab_ontology._canonical_action_id,
        canonical_group_id=vocab_ontology._canonical_group_id,
        canonical_attribute_id=vocab_ontology._canonical_attribute_id,
        display_name_lookup=_symbol_display_name,
        witness_premise_facts_out=witness_premise_facts,
        node_expr_trace_out=node_expr_trace if validate_composition else None,
    )
    raw_normalize._normalize_raw(composed)

    if run_dir is not None:
        (run_dir / "preprocess_composed.json").write_text(
            json.dumps(composed, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    if validate_composition and node_expr_trace:
        console.header("Composition validation (bottom-up compose vs. direct re-formalize)")
        validation_report: list[dict] = []
        agree_n = 0
        not_comparable_n = 0
        error_n = 0
        repaired_n = 0
        dropped_atoms_n = 0
        compound_skipped_n = 0
        for node_id, entry in node_expr_trace.items():
            leaf_count = entry["leaf_count"]
            # node.surface retains internal discourse-parser markers --
            # LIST_ITEM_BREAK (U+E000) marks a genuine list-item boundary
            # ahead of proper list-splitting elsewhere in discourse.py.
            # Every OTHER place that sends a node's text to an LLM (see
            # trees_to_llm_jobs's own per-leaf job/prompt construction)
            # replaces it with a space first; --validate-composition's
            # validator call was the one path that didn't, so it was
            # sending the model raw, unrendered private-use codepoints
            # sitting where a paragraph or list break should be (confirmed
            # live: several real disagreements' surface text had literal
            # "\ue000" mid-sentence). Cleaned once here so the LLM payload,
            # the printed preview, and the JSON trace file's "surface"
            # field are all consistent and all readable.
            surface = formalize._clean_composition_surface(entry["surface"], list_item_break=LIST_ITEM_BREAK)
            surface_preview = surface[:70] + ("…" if len(surface) > 70 else "")

            if not formalize._should_validate_composition_node(leaf_count, validate_composition_max_leaves):
                compound_skipped_n += 1
                print(
                    f"    [{node_id}] ({entry['type']:12s}) ⊘ compound span skipped "
                    f"({leaf_count} leaves > --validate-composition-max-leaves="
                    f"{validate_composition_max_leaves})  — {surface_preview!r}"
                )
                validation_report.append({
                    "node_id": node_id,
                    "type": entry["type"],
                    "surface": surface,
                    "leaf_count": leaf_count,
                    "composed_expr": entry["expr"],
                    "status": "compound_skipped",
                })
                continue

            result = formalize._raw_validate_composition_node(
                raw_client=raw_client,
                model=model,
                timeout=timeout,
                node_path=node_id,
                node_surface=surface,
                proposal_id=proposal_id,
                document_id=document_id,
                span_id=span_id,
                run_dir=run_dir,
                call_counter=call_counter,
                replay_dir=replay_dir,
                canonical_condition_id=vocab_ontology._canonical_condition_id,
                canonical_action_id=vocab_ontology._canonical_action_id,
            )
            validated_expr = (
                formalize._fold_assertions_to_expr(result["assertions"]) if result["ok"] else None
            )
            # A validator call that succeeded but returned zero rules is NOT
            # a disagreement -- it's expected and structural, not a defect.
            # compose_envelope_from_atoms (see its own docstring/body) can
            # only emit a rule from a condition+action pair; a span like
            # "aged 18 or over and lived in the UK for 12 months" has no
            # action of its own (the action lives in a sibling node, e.g.
            # the outer implication's consequent), so the CAR-atom model
            # this validator reuses has no way to express "just a
            # conjunction of facts" as a rule at all. That's a limitation
            # of the atom-list representation, not evidence the bottom-up
            # composition got anything wrong -- so it's reported as its own
            # "not comparable" status rather than folded into agree/disagree.
            not_comparable = (
                result["ok"] and not result["assertions"] and entry["expr"] is not None
            )
            agrees = (
                formalize._compare_composition_exprs(entry["expr"], validated_expr)
                if result["ok"] and not not_comparable else False
            )
            status_kind = formalize._composition_node_status(
                validator_ok=result["ok"], not_comparable=not_comparable, agrees=agrees,
            )
            agree_n += int(status_kind == "agree")
            not_comparable_n += int(status_kind == "not_comparable")
            error_n += int(status_kind == "validator_error")
            repaired_n += int(result.get("repaired", False))
            dropped_atoms_n += result.get("atoms_dropped", 0)
            repaired_tag = " [repaired]" if result.get("repaired") else ""
            dropped_tag = (
                f" [{result['atoms_dropped']} atom(s) dropped]" if result.get("atoms_dropped") else ""
            )
            status_text = {
                "validator_error": f"⚠ validator error{repaired_tag}{dropped_tag}: {result['error']}",
                "not_comparable": f"○ not comparable{repaired_tag}{dropped_tag} (no action in this span)",
                "agree": f"✓ agree{repaired_tag}{dropped_tag}",
                "disagree": f"✗ DISAGREE{repaired_tag}{dropped_tag}",
            }[status_kind]
            print(f"    [{node_id}] ({entry['type']:12s}) {status_text}  — {surface_preview!r}")
            validation_report.append({
                "node_id": node_id,
                "type": entry["type"],
                "surface": surface,
                "leaf_count": leaf_count,
                "composed_expr": entry["expr"],
                "validator_ok": result["ok"],
                "validator_error": result["error"],
                "validator_repaired": result.get("repaired", False),
                "validator_atoms_dropped": result.get("atoms_dropped", 0),
                "validator_expr": validated_expr,
                "status": status_kind,
            })
        print()
        scored_n = len(node_expr_trace) - compound_skipped_n
        # comparable_n counts only nodes where an actual apples-to-apples
        # comparison happened -- agree_n + disagree_n. Both not_comparable
        # (validator ran fine, structurally nothing to compare -- see
        # --validate-composition's own caveat) and validator_error (the
        # call never produced anything to compare at all, even after the
        # repair retry) must be excluded from this denominator, not just
        # not_comparable -- an earlier version of this line only subtracted
        # not_comparable_n, which silently counted error nodes as failed
        # comparisons and inflated the apparent disagreement rate.
        comparable_n = scored_n - not_comparable_n - error_n
        console.field(
            "Composition agreement",
            (f"{agree_n}/{comparable_n} comparable node(s)" if comparable_n else "0/0 comparable node(s)")
            + f" ({not_comparable_n} not comparable, no action in span;"
            f" {error_n} validator error even after repair;"
            f" {compound_skipped_n} compound span skipped, >{validate_composition_max_leaves} leaves)",
        )
        console.field(
            "Validator repair retries",
            f"{repaired_n}/{scored_n} scored node(s) needed the schema-repair retry to parse at all",
        )
        if dropped_atoms_n:
            console.field(
                "Validator atoms dropped",
                f"{dropped_atoms_n} atom(s) across {scored_n} scored node(s) individually "
                "failed validation post-coerce and were dropped rather than costing "
                "their whole node's response (see _partial_validate_atoms)",
            )
        if run_dir is not None:
            (run_dir / "preprocess_composition_validation.json").write_text(
                json.dumps(validation_report, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

    content = json.dumps(composed, ensure_ascii=False)
    try:
        return PolicyUnitEnvelope.model_validate_json(content), witness_premise_facts
    except ValidationError as exc:
        console.err("Composed formalization failed schema validation:")
        for e in exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        raise


def _raw_formalize_repair(
    *,
    raw_client: Any,
    model: str,
    timeout: float,
    evidence_text: str,
    envelope: Any,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
) -> Any:
    """Optional Phase 1 repair: original paragraph + candidate envelope → fixed envelope."""
    from app.llm.schemas import PolicyUnitEnvelope  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    candidate = json.loads(envelope.model_dump_json())
    payload = {
        "original_text": evidence_text,
        "candidate_envelope": candidate,
    }
    content = llm_calls._raw_call(
        raw_client,
        model=model,
        system_prompt=formalize.build_repair_prompt(),
        user_payload=payload,
        timeout=timeout,
        trace_label="formalize_repair",
        run_dir=run_dir,
        call_counter=call_counter,
        replay_dir=replay_dir,
        response_schema=PolicyUnitEnvelope,
    )
    try:
        raw_dict = json.loads(content)
    except json.JSONDecodeError as exc:
        console.err(f"Repair response is not valid JSON: {exc}")
        raise
    # Preserve identity fields from the candidate if the model dropped them
    for k in ("proposal_id", "proposer_id", "document_id", "span_ids", "schema_version"):
        if k not in raw_dict or raw_dict[k] in (None, "", []):
            raw_dict[k] = candidate.get(k)
    raw_normalize._normalize_raw(raw_dict)
    content = json.dumps(raw_dict, ensure_ascii=False)
    try:
        return PolicyUnitEnvelope.model_validate_json(content)
    except ValidationError as exc:
        console.err("Repair response failed schema validation:")
        for e in exc.errors():
            loc = " → ".join(str(x) for x in e["loc"])
            print(f"    [{loc}]  {e['msg']}")
        raise
