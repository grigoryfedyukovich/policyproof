from __future__ import annotations

import sys
from pathlib import Path

from app.policy_builder.discourse import process_text, trees_to_llm_jobs

_BENCH_DIR = Path(__file__).resolve().parents[1] / "bench"


def test_process_text_splits_sentences() -> None:
    text = "You must be over 18. You must also be a resident."
    trees = process_text(text)
    assert len(trees) == 2


def test_plain_if_sentence_splits_into_antecedent_and_consequent_jobs() -> None:
    text = "If you cannot get consent, you can ask the court to decide."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    roles = {job["role"] for job in jobs}
    assert "antecedent" in roles
    assert "consequent" in roles


def test_jobs_carry_stable_ids_for_answer_lookup() -> None:
    text = "If you cannot get consent, you can ask the court to decide."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    ids = [job["id"] for job in jobs]
    assert len(ids) == len(set(ids))  # every job id is unique
    assert all(job_id.startswith("s0_") for job_id in ids)


def test_compat_shim_reexports_same_functions() -> None:
    """bench/nl2logic_preprocessor.py must keep working as a thin re-export
    of app.policy_builder.discourse — this is what bench's own import path
    (_import_preprocessor in arc_bench.py) falls back to.
    """
    if str(_BENCH_DIR) not in sys.path:
        sys.path.insert(0, str(_BENCH_DIR))
    import nl2logic_preprocessor as shim
    from app.policy_builder import discourse

    assert shim.process_text is discourse.process_text
    assert shim.trees_to_llm_jobs is discourse.trees_to_llm_jobs
    assert shim.reconstruct is discourse.reconstruct
    assert shim.Node is discourse.Node


def test_must_list_becomes_implication_not_bare_list() -> None:
    """GOV.UK 'must:' eligibility lists must produce implication nodes so
    conditions are not discarded by list/elaboration composition."""
    text = "To be eligible, you must: be an employee; have at least 2 years' continuous service; have been dismissed."
    trees = process_text(text)
    assert len(trees) >= 1
    root = trees[0]
    assert root.type == "implication", f"expected implication, got {root.type}"
    assert (root.meta or {}).get("pattern") == "must_list"
    ant = root.children[0]
    assert ant.type in ("conjunction", "atomic")
    if ant.type == "conjunction":
        assert len(ant.children) == 3


def test_must_list_jobs_include_conditions_and_consequent() -> None:
    text = "The donor must: give money; not get any benefit in return."
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    roles = {job["role"] for job in jobs}
    assert "consequent" in roles
    assert "conjunct" in roles or "antecedent" in roles


def test_bare_pronoun_colon_head_splits_into_list_items() -> None:
    """Regression (dev-72): a colon-introduced list headed by a bare
    subject pronoun ("you:", not "you must:") was invisible to every
    list/colon pattern -- must_list requires a modal verb before the
    colon, and colon_list's generic head requires >=10 chars, which "you"
    (3 chars) never clears. The whole multi-branch clause then became one
    opaque atomic leaf, which is what let two unrelated eligibility
    branches get cross-contaminated during atom extraction. A bare
    "you:"/"we:"/"they:" head must still split into list items.
    """
    text = (
        "you: want to ride a moped (up to 50cc) and you passed your car "
        "driving test before 1 February 2001; want to ride a motorcycle "
        "and have a full moped licence from passing a moped test since "
        "1 December 1990"
    )
    node = process_text(text)[0]
    assert node.type == "list", f"expected list, got {node.type}"
    assert (node.meta or {}).get("pattern") == "colon-list"
    jobs = trees_to_llm_jobs([node])
    roles = [j["role"] for j in jobs]
    assert roles.count("list_item") == 2
    assert "moped" in jobs[1]["clause"]
    assert "motorcycle" in jobs[2]["clause"]


def test_if_you_colon_list_antecedent_keeps_branches_separate() -> None:
    """Regression (dev-72): after the outer "X if Y" split hands "you:
    [branch A]; [branch B]" to analyse() as the antecedent, the two
    branches must come back as two distinct jobs -- not merged into one
    clause that risks the LLM blending terms from both branches into a
    single, internally contradictory condition.
    """
    text = (
        "You do not have to take CBT if you: want to ride a moped (up to "
        "50cc) and you passed your car driving test before 1 February "
        "2001; want to ride a motorcycle and have a full moped licence "
        "from passing a moped test since 1 December 1990."
    )
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    branch_clauses = [j["clause"] for j in jobs if j["role"] == "list_item"]
    assert len(branch_clauses) == 2
    moped_branch = next(c for c in branch_clauses if "moped (up to 50cc)" in c)
    motorcycle_branch = next(c for c in branch_clauses if "motorcycle" in c)
    assert "motorcycle" not in moped_branch
    assert "moped (up to 50cc)" not in motorcycle_branch


def test_vacuous_preamble_no_longer_double_wraps_a_complete_inner_rule() -> None:
    """Regression (dev-16/dev-21): "How much you get depends on: if you
    have a spare room Your Housing Benefit could be reduced if you live
    in council or social housing and have a spare bedroom." used to be
    misrouted through a hardcoded "how much you get depends on" entry in
    _MODAL_SUBJECT, treating the vacuous topic preamble as the
    CONSEQUENT of an outer "if" whose antecedent was the entire, already-
    complete inner rule -- producing (A∧B→C)→C, which defeats sink
    detection (C appears inside a guard) and forces the item to abort.

    The preamble must now be a plain, ignorable colon-list head, with the
    real rule text handed on as its own unit (not split across an
    outer/inner implication pair, and not torn apart at the "and" that
    belongs to the inner if-clause's own antecedent).
    """
    text = (
        "How much you get depends on: if you have a spare room "
        "Your Housing Benefit could be reduced if you live in council or "
        "social housing and have a spare bedroom."
    )
    trees = process_text(text)
    assert len(trees) == 1
    top = trees[0]
    assert top.type == "list"
    assert (top.meta or {}).get("pattern") == "colon-list"
    jobs = trees_to_llm_jobs(trees)
    roles = [j["role"] for j in jobs]
    assert "list_head" in roles
    # No role should carry the double-wrapped shape where the topic
    # preamble itself becomes a "consequent" paired with an "if"-pattern
    # antecedent -- i.e. no job should still be tagged pattern="X if Y"
    # rooted at this preamble.
    assert not any(j.get("pattern") == "X if Y" and j["clause"].strip() == "How much you get depends on" for j in jobs)
    # The nested antecedent's own "and" (council housing AND spare
    # bedroom) must not be severed from its "if" into a sibling job.
    assert not any(j["clause"].strip() == "have a spare bedroom." for j in jobs)


def test_dangling_colon_list_head_is_tagged_list_head_not_root() -> None:
    """Regression (dev-119): an evidence span can be truncated right after
    a list-introducing colon, e.g. "...You can get the reduced rate on:"
    with the actual list of items never captured. colon_list requires a
    non-empty tail, so this never becomes a "list" node -- it used to fall
    all the way through analyse()'s atomic fallback with role="root" (a
    self-contained top-level clause), and the composer then compiled it
    into an unconditional "WHEN TRUE ASSERT TRUE IMPLIES <action>" rule
    that's true regardless of any scenario fact -- a verified soundness
    bug (false positive) in the bench trace archive.

    A promised-but-missing list body must be suppressed like any other
    list head, not treated as a standalone assertion.
    """
    text = "You can get the reduced rate on:"
    trees = process_text(text)
    assert len(trees) == 1
    jobs = trees_to_llm_jobs(trees)
    assert len(jobs) == 1
    assert jobs[0]["role"] == "list_head"
    assert jobs[0]["clause"] == "You can get the reduced rate on"

    # Sanity: a colon list that *does* capture its items is unaffected --
    # this only fires when the tail never arrived at all.
    text_with_body = "You can get the reduced rate on: wheelchairs, stairlifts."
    trees2 = process_text(text_with_body)
    jobs2 = trees_to_llm_jobs(trees2)
    roles2 = [j["role"] for j in jobs2]
    assert roles2[0] == "list_head"
    assert "list_item" in roles2
