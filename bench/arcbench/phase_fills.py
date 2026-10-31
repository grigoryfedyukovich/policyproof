"""Phase fill compatibility checks and refine addenda."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import bench_errors, console, frontier_bundle, workfiles

# ── Legacy Stage-2 helper (public CLI is split apply-refine-car/all) ──────
#
# maybe_write_refine_bundle above is Stage 1: it always writes refine_car
# first (never scenario/question directly), because the rules are checked
# first. The legacy helper below predates the split public apply workflow,
# and implements the branch:
#   - rules were actually revised  -> apply them, and UNCONDITIONALLY reset
#     + regenerate scenario/question (vocabulary may have shifted even if
#     the fills looked fine before)
#   - rules were NOT revised       -> the issue must be elsewhere; write
#     symmetric refine_scenario / refine_question prompts instead, reusing
#     the SAME refine_targets diagnostic Stage 1 used.


def _split_phase_prompt_file(bundle_dir: Path, phase: str) -> tuple[str, dict[str, Any]]:
    """Recover (system_prompt, user_payload) from an already-written
    {phase}.prompt.txt.

    Exactly inverts _write_isolated_phase_pack's construction:
        file_text = header + "="*72 + "\n\n" + combined + "\n"
        combined  = f"{system_prompt}\n\nINPUT:\n{json.dumps(user_payload)}"
    (see _combined_live_message). Used to (a) recover the original
    refine_targets from refine_car.prompt.txt, and (b) recover the
    original scenario/question system prompt to build on for Stage 2,
    without needing either persisted anywhere else.
    """
    path = Path(bundle_dir) / f"{phase}.prompt.txt"
    if not path.exists():
        raise bench_errors.BenchConfigError(f"ERROR: {path} not found.")
    text = path.read_text(encoding="utf-8")
    header_sep = "=" * 72 + "\n\n"
    sep_idx = text.find(header_sep)
    combined = text[sep_idx + len(header_sep):] if sep_idx != -1 else text
    combined = combined.rstrip("\n")
    marker = "\n\nINPUT:\n"
    idx = combined.rfind(marker)
    if idx == -1:
        raise bench_errors.BenchConfigError(
            f"ERROR: {path} does not contain the expected INPUT marker "
            "(was it hand-edited?)."
        )
    system_prompt = combined[:idx]
    try:
        payload = json.loads(combined[idx + len(marker):])
    except json.JSONDecodeError as exc:
        raise bench_errors.BenchConfigError(f"ERROR: could not parse INPUT JSON in {path}: {exc}") from exc
    return system_prompt, payload


_PHASE2_IDENTITY_KEYS = frozenset({
    "translator_id", "policy_model_id", "policy_semantic_hash",
})


def _phase2_vocab_is_narrowing(
    previous: dict[str, Any], current: dict[str, Any],
) -> bool:
    """True when ``current`` only removes unchanged vocabulary entries.

    Reusing an old Phase-2 translation is sound under a pure narrowing: every
    option the current translator could choose already existed with identical
    semantics in the old prompt. Adding or changing an entry is different --
    the old model may have made another mapping had that option been present.
    """

    def _indexed_subset(key: str, id_key: str) -> bool:
        old_items = previous.get(key) or []
        new_items = current.get(key) or []
        old_by_id = {
            str(item.get(id_key)): item
            for item in old_items
            if isinstance(item, dict) and item.get(id_key) is not None
        }
        for item in new_items:
            if not isinstance(item, dict) or item.get(id_key) is None:
                return False
            if old_by_id.get(str(item[id_key])) != item:
                return False
        return True

    if not _indexed_subset("symbols", "symbol_id"):
        return False
    if not _indexed_subset("enums", "enum_id"):
        return False
    if not _indexed_subset("groups", "group_id"):
        return False

    old_aliases = {
        json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for item in (previous.get("aliases") or [])
    }
    new_aliases = {
        json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for item in (current.get("aliases") or [])
    }
    return new_aliases <= old_aliases


def _phase2_list_entries_are_narrowing(
    previous: list[Any], current: list[Any], *, id_key: str,
) -> bool:
    old_by_id = {
        str(item.get(id_key)): item
        for item in previous
        if isinstance(item, dict) and item.get(id_key) is not None
    }
    for item in current:
        if not isinstance(item, dict) or item.get(id_key) is None:
            return False
        if old_by_id.get(str(item[id_key])) != item:
            return False
    return True


def _collect_named_values(value: Any, field: str) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        raw = value.get(field)
        if isinstance(raw, str):
            found.add(raw)
        for child in value.values():
            found.update(_collect_named_values(child, field))
    elif isinstance(value, list):
        for child in value:
            found.update(_collect_named_values(child, field))
    return found


def _assert_phase2_fill_compatible(
    bundle_dir: Path,
    *,
    phase: str,
    current_payload: dict[str, Any],
    response_content: str,
) -> str:
    """Validate a saved scenario/question fill against the current phase input.

    Phase-2 prompt files are regenerated by ``--advance-bundle``.  They are
    therefore *not* reliable provenance for an older filled JSON that the user
    intentionally kept across implementation changes.  In particular, using
    the current prompt's whole vocabulary as a proxy for the vocabulary seen by
    that old fill can spuriously force re-translation when unrelated symbols are
    added, removed, or reordered.

    Scenario fills are consequently validated by their actual dependencies:
    the scenario text must still identify the same item, and every symbol,
    enum, and group referenced by the saved response must still be available in
    the current scenario vocabulary.  Unused vocabulary changes do not make an
    already-valid premise stale.

    Question fills retain the stricter semantic-input comparison because adding
    or changing a candidate can change which target the question should map to.

    On success identity fields are rebound in-memory to the current module; the
    user's saved JSON file is left untouched.
    """
    if phase not in {"scenario", "question"}:
        return response_content

    try:
        raw_response = json.loads(response_content)
    except json.JSONDecodeError as exc:
        raise bench_errors.BenchConfigError(
            f"ERROR: filled {phase}.json is not valid JSON: {exc}"
        ) from exc
    if not isinstance(raw_response, dict):
        # Let the normal schema/repair path report the shape problem.
        return response_content

    _old_system, previous_payload = _split_phase_prompt_file(bundle_dir, phase)
    current_vocab = current_payload.get("policy_vocabulary") or {}

    allowed_symbols = {
        str(item.get("symbol_id"))
        for item in (current_vocab.get("symbols") or [])
        if isinstance(item, dict) and item.get("symbol_id")
    }
    if phase == "question":
        allowed_symbols.update(str(x) for x in (current_payload.get("outcome_candidates") or []))
        for family in current_payload.get("outcome_modal_families") or []:
            if not isinstance(family, dict):
                continue
            allowed_symbols.update(
                str(value)
                for value in (family.get("query_symbols") or {}).values()
                if isinstance(value, str) and value
            )
    used_symbols = _collect_named_values(raw_response, "symbol_id")
    missing_symbols = sorted(used_symbols - allowed_symbols)
    if missing_symbols:
        raise bench_errors.BenchConfigError(
            f"ERROR: filled {phase}.json references symbol(s) no longer available in "
            f"the current phase input: {', '.join(missing_symbols)}. Refill only {phase}.json."
        )

    allowed_groups = {
        str(item.get("group_id"))
        for item in (current_vocab.get("groups") or [])
        if isinstance(item, dict) and item.get("group_id")
    }
    used_groups = _collect_named_values(raw_response, "group_id")
    missing_groups = sorted(used_groups - allowed_groups)
    if missing_groups:
        raise bench_errors.BenchConfigError(
            f"ERROR: filled {phase}.json references group(s) no longer available in "
            f"the current phase input: {', '.join(missing_groups)}. Refill only {phase}.json."
        )

    allowed_enums = {
        str(item.get("enum_id"))
        for item in (current_vocab.get("enums") or [])
        if isinstance(item, dict) and item.get("enum_id")
    }
    used_enums = _collect_named_values(raw_response, "enum_id")
    missing_enums = sorted(used_enums - allowed_enums)
    if missing_enums:
        raise bench_errors.BenchConfigError(
            f"ERROR: filled {phase}.json references enum(s) no longer available in "
            f"the current phase input: {', '.join(missing_enums)}. Refill only {phase}.json."
        )

    if phase == "scenario":
        # The prompt file may already have been regenerated, so do not use its
        # complete vocabulary as provenance for the saved JSON.  The stable item
        # text plus the response's live dependencies are the relevant contract.
        if previous_payload.get("scenario") != current_payload.get("scenario"):
            raise bench_errors.BenchConfigError(
                "ERROR: filled scenario.json belongs to different scenario text. "
                "Refill only scenario.json."
            )
        compatible = True
        reason = "all saved scenario dependencies remain available in the current phase input"
    else:
        # As with scenario fills, question.prompt.txt may have been regenerated
        # after the saved JSON was produced.  The question translation itself is
        # a mapping from stable natural-language question text to one or more
        # policy proposition identifiers.  Unrelated changes to the candidate
        # universe (including newly retained CAR rules, pruning, ordering, or
        # rule-body changes) do not invalidate an already matched mapping as long
        # as every proposition/group/enum it actually references is still live.
        #
        # The exception is an unmatched/no-dependency translation: whether there
        # is *no* suitable target depends on the whole candidate universe, so it
        # cannot safely be reused across a policy-identity change.
        if previous_payload.get("question") != current_payload.get("question"):
            compatible = False
            reason = "question text changed"
        else:
            matched = bool(raw_response.get("matched"))
            has_live_dependencies = bool(used_symbols or used_groups or used_enums)
            saved_policy_hash = raw_response.get("policy_semantic_hash")
            current_policy_hash = current_payload.get("policy_semantic_hash")

            if matched and has_live_dependencies:
                compatible = True
                reason = (
                    "all saved question target dependencies remain available "
                    "in the current phase input"
                )
            elif saved_policy_hash == current_policy_hash:
                compatible = True
                reason = "question has no target dependency, but policy identity is unchanged"
            else:
                compatible = False
                reason = (
                    "unmatched/dependency-free question translation cannot be reused "
                    "across a policy-identity change"
                )

    if not compatible:
        raise bench_errors.BenchConfigError(
            f"ERROR: filled {phase}.json was produced from a semantically different "
            f"{phase} INPUT. Prompt text/hash differences alone are allowed, but the "
            "question or its available candidate semantics changed. "
            f"Refill only {phase}.json."
        )

    for key in _PHASE2_IDENTITY_KEYS:
        if key in current_payload:
            raw_response[key] = current_payload[key]
    console.warn(f"Reusing filled {phase}.json: {reason}; rebound to current policy identity.")
    return json.dumps(raw_response, ensure_ascii=False)


def build_refine_addendum(phase: str) -> str:
    """Appended to the ORIGINAL {phase}.prompt.txt (scenario or question) to
    turn it into a Stage 2 refine prompt.

    Reuses the exact original phase prompt as the base — recovered fresh
    via _split_phase_prompt_file — rather than re-deriving its schema,
    since the exact required shape (has_groups True/False; the full
    permission-vs-ban / speech-act rules for question) depends on which
    prompt variant this particular bundle actually used. Reading it back
    guarantees the refine response has to satisfy the SAME contract the
    original fill did.

    Reached after a policy-rule refinement/audit returned the atoms
    unchanged. That is the specific claim this addendum tells the model:
    a rules-side edit was already considered and not applied, so it should
    seriously consider revising {phase}.
    """
    if phase == "scenario":
        phase_specific = (
            "     - A fact stated in the scenario text was not asserted at "
            "all, was asserted with the wrong polarity, or an outcome/"
            "action symbol was wrongly asserted as a bare fact (only facts "
            "explicitly stated may be asserted).\n"
        )
    else:
        phase_specific = (
            "     - The wrong outcome symbol was selected as the "
            "conclusion, `matched` was set incorrectly, or the polarity/"
            "speech-act was inverted (e.g. proving must_X answered a "
            "question about may_X).\n"
        )
    return (
        f"\n\n{'=' * 72}\n\n"
        f"ADDENDUM — refine {phase} (Stage 2 of refine mode; read this after "
        "the instructions above, which still define the required output "
        "shape in full)\n\n"
        "Independent SAT/SMT verification of a downstream claim over this "
        "policy found the problem(s) given below as INPUT.refine_targets. "
        "A prior policy-rule audit/refinement returned the policy atoms "
        f"unchanged, so the remaining problem may instead stem from how {phase} "
        "was translated. Entries in refine_targets carry a reason and may also "
        "carry a rule_id/source when one was available.\n\n"
        f"You are additionally given INPUT.existing_{phase} — the {phase} "
        "content previously submitted, in the exact shape the instructions "
        "above define.\n\n"
        "Your task:\n"
        f"  1. Re-read each refine_targets reason and ask: could this stem "
        f"from how {phase} was translated? In particular:\n"
        f"{phase_specific}"
        f"  2. If yes for at least one target: revise ONLY what's needed to "
        f"fix it, following the instructions above exactly, and return the "
        f"FULL corrected {phase} content (not a diff).\n"
        f"  3. If no — the {phase} translation looks correct by the rules "
        f"above and the issue must lie elsewhere — return "
        f"INPUT.existing_{phase} UNCHANGED, byte-for-byte. Do NOT add any "
        f"field that the {phase} schema above does not define: the schema "
        f"rejects unknown fields, and refine_{phase}.json must remain usable "
        f"as a drop-in replacement for {phase}.json.\n"
        f"  4. Write JSON only into refine_{phase}.json — no markdown "
        "fences, no commentary outside the JSON object.\n"
    )


def write_refine_bundle_for_phase(
    bundle_dir: Path,
    *,
    phase: str,
    targets: list[dict[str, str]],
    proposal_id: str,
) -> dict[str, Any]:
    """Write refine_{phase}.prompt.txt + placeholder + isolated zip for
    Stage 2 of refine mode. `phase` is "scenario" or "question".
    """
    if phase not in ("scenario", "question"):
        raise bench_errors.BenchConfigError(f"ERROR: write_refine_bundle_for_phase: unknown phase {phase!r}")
    bundle_dir = Path(bundle_dir)
    existing_content_path = bundle_dir / f"{phase}.json"
    if not frontier_bundle._phase_filled(existing_content_path):
        raise bench_errors.BenchConfigError(
            f"ERROR: {existing_content_path} is missing or still a "
            "placeholder — nothing to refine."
        )
    original_system_prompt, original_payload = _split_phase_prompt_file(bundle_dir, phase)
    existing_content = workfiles._read_json_maybe_fenced(existing_content_path)

    system_prompt = original_system_prompt + build_refine_addendum(phase)
    payload = {
        **original_payload,
        "translator_id": original_payload.get("translator_id") or "arc_bench_t0",
        "proposal_id": proposal_id,
        f"existing_{phase}": existing_content,
        "refine_targets": targets,
    }
    manifest = frontier_bundle._load_manifest(bundle_dir)
    prev_phases = manifest.get("phases") or {}
    refine_phase_name = f"refine_{phase}"
    pack = frontier_bundle._write_isolated_phase_pack(
        bundle_dir,
        phase=refine_phase_name,
        system_prompt=system_prompt,
        user_payload=payload,
        previous_prompt_sha256=(prev_phases.get(refine_phase_name) or {}).get("prompt_sha256"),
    )
    manifest["phases"] = {**prev_phases, refine_phase_name: pack}
    frontier_bundle._save_manifest(bundle_dir, manifest)
    return pack
