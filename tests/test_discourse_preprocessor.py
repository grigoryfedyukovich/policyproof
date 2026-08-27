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


def test_comma_after_if_does_not_shift_the_split_to_a_later_if() -> None:
    """Regression (dev-13): "X will not be affected if, before 15 May
    2019, you: [list]. It does not matter if your partner is..." -- a
    comma directly follows the FIRST "if" (introducing a parenthetical
    temporal clause before the antecedent's real content), and a SECOND,
    unrelated "if" appears later in the sentence with no comma after it.

    modal_if's split marker required "if" to be followed directly by
    whitespace (\\bif\\b\\s+). "if," fails that (a comma sits between "if"
    and the whitespace), so the lazy antecedent-group kept extending right
    past the correct first "if" looking for one immediately followed by
    a space -- and found the second, unrelated one instead, badly
    misassigning consequent ("your partner is under State Pension age.")
    and antecedent (nearly the entire rest of the sentence, colon-list and
    all) to the wrong roles. An optional comma after "if" must not shift
    the split point to a different "if" later in the sentence.
    """
    text = (
        "Your existing claim will not be affected if, before 15 May 2019,\n"
        "you:\n"
        "were getting Housing Benefit\n"
        "had reached State Pension age\n"
        "It does not matter if your partner is under State Pension age."
    )
    trees = process_text(text)
    assert len(trees) == 1
    tree = trees[0]
    assert tree.type == "implication"
    assert tree.meta.get("pattern") == "X if Y"

    jobs = trees_to_llm_jobs(trees)
    roles_and_clauses = {(j["role"], j["clause"]) for j in jobs}
    # The real consequent must reach its own job, not vanish into a
    # misassigned antecedent.
    assert ("consequent", "Your existing claim will not be affected") in roles_and_clauses
    # Both real eligibility conditions must appear as their own jobs.
    assert ("list_item", "were getting Housing Benefit") in roles_and_clauses
    assert ("list_item", "had reached State Pension age") in roles_and_clauses
    # The trailing, unrelated sentence must survive as one clean list item
    # in its own right -- not garbled/merged into a neighbour the way it
    # was before this fix (previously: "were getting Housing Benefit had
    # reached State Pension age It does not matter", with the "if your
    # partner..." clause silently dropped and "It does not matter" left a
    # dangling, disconnected fragment). Further decomposing its own
    # embedded "if" is outside what this fix addresses.
    assert (
        "list_item",
        "It does not matter if your partner is under State Pension age.",
    ) in roles_and_clauses


def test_multiline_eligibility_bullets_stay_separate_list_items() -> None:
    """Regression (dev-13): GOV.UK-style eligibility bullets are routinely
    sentence fragments with no terminal punctuation of their own ("were
    getting Housing Benefit", "had reached State Pension age"), one per
    line. The general soft-wrap heuristic in _join_soft_linebreaks (no
    trailing [.!?], next line starts lowercase) is designed to rejoin a
    single sentence that got hard-wrapped across display lines -- applied
    to a bullet list instead, it silently glued every item into one blob
    before build_list_colon() ever had a boundary to split on, so only the
    first bullet's content survived as a distinct fact and the rest were
    lost inside one unsplittable clause.

    Once a colon has introduced a list, each subsequent line must stay its
    own list item regardless of capitalization or trailing punctuation,
    unless it starts with an explicit continuation connector (and/or/but).
    """
    text = "To qualify you:\nwere self-employed\nhad profits above the threshold\nfiled a return on time"
    trees = process_text(text)
    jobs = trees_to_llm_jobs(trees)
    clauses_by_role = [(j["role"], j["clause"]) for j in jobs]
    assert ("list_item", "were self-employed") in clauses_by_role
    assert ("list_item", "had profits above the threshold") in clauses_by_role
    assert ("list_item", "filed a return on time") in clauses_by_role
    # None of the three conditions should have been swallowed into a
    # neighbour -- three distinct list items, not one merged blob.
    list_item_clauses = [c for r, c in clauses_by_role if r == "list_item"]
    assert len(list_item_clauses) == 3

    # Sanity: a genuinely wrapped single sentence (no colon list at all)
    # must still merge exactly as before -- this fix must not turn every
    # multi-line paragraph into a list.
    wrapped = (
        "You can apply for a special guardianship order if you have been\n"
        "living with the child for at least one year before the application."
    )
    wrapped_trees = process_text(wrapped)
    assert len(wrapped_trees) == 1


def test_second_unrelated_colon_list_does_not_inherit_stale_in_list_state() -> None:
    """Regression (dev-0): a real gov.uk page had TWO separate, unrelated
    colon-introduced bulleted lists in the same paragraph (no blank line
    between them), each naming the same court form with slightly
    different wording. The first list's "'Family mediation and assessment
    meeting' (form FM1)" correctly stayed intact. The second, several
    sentences of ordinary prose later, did not: "a 'Family mediation
    information and assessment meeting' form (FM1)" got cut in half at
    its own embedded "and", landing "...a 'Family mediation information"
    in one job and "assessment meeting' form (FM1)..." in the next.

    Root cause: in_list is deliberately sticky for the rest of the
    paragraph once a colon introduces a list (dev-13, see the other test
    in this file) -- but with two separate lists in one paragraph, that
    stickiness meant the first list's in_list=True state was still active
    by the time the second, unrelated list's own items were being
    processed, even though several complete prose sentences sat in
    between. The fix: two consecutive complete, properly-punctuated
    sentences (not bare list-fragment lines) reset in_list back to False,
    so a later, unrelated colon can re-trigger it fresh.

    This uses the real page's actual wording/quote characters, trimmed to
    the minimal span that reproduces it -- confirmed against the live
    document via a bisection that narrowed the trigger down to the exact
    colon starting the first list.
    """
    text = (
        "You\u2019ll need to send the following forms to your local family court:\n"
        "\u2018Make an application in existing court proceedings relating to children\u2019 (form C2)\n"
        "\u2018Family mediation and assessment meeting\u2019 (form FM1)\n"
        "Apply\n"
        "You can use a family mediator to help make arrangements with the child\u2019s family to avoid having to apply to the court.\n"
        "It costs \u00a3215 to apply to the court. You may be able to get help with court fees if you\u2019re on benefits or a low income.\n"
        "Applying to the court\n"
        "Fill in these forms and send them to your local family court:\n"
        "an \u2018Application for an order\u2019 (form C1)\n"
        "a supporting statement (form C13A)\n"
        "a \u2018Family mediation information and assessment meeting\u2019 form (FM1) to show you\u2019ve been through mediation or why you could not go\n"
        "Make copies of your completed forms before you send your application to the court."
    )
    jobs = trees_to_llm_jobs(process_text(text))
    clauses = [j["clause"] for j in jobs]
    # The first list's title: unaffected either way, but must still work.
    assert any(
        "Family mediation and assessment meeting" in c and "information" not in c
        for c in clauses
    )
    # The second, previously-broken list's title must survive whole in a
    # single job -- not split across two.
    assert any(
        "Family mediation information and assessment meeting" in c for c in clauses
    )


def test_every_time_reverse_splits_into_antecedent_and_consequent() -> None:
    """Regression (dev-39, false-positive PASS): 'You can claim back 25p
    every time an individual donates £1 to your charity' has no recognized
    conditional marker ('if'/'when'/'unless'/...), so it fell through to
    the atomic fallback as one unsplit clause. With no antecedent/
    consequent split, Phase 1 formalized it as an unconditional
    'TRUE IMPLIES may_claim_back_25p' rule -- true regardless of whether an
    individual actually donated anything, which is exactly what let the
    claim verify VALID against a scenario that never established a cash
    donation (donated goods, not money). 'every time' is a synonym for
    'when' here and must split the same way 'when' already does.
    """
    text = (
        "You can claim back 25p every time an individual donates £1 "
        "to your charity"
    )
    trees = process_text(text)
    assert len(trees) == 1
    root = trees[0]
    assert root.type == "implication", f"expected implication, got {root.type}"

    jobs = trees_to_llm_jobs(trees)
    roles_and_clauses = {(j["role"], j["clause"]) for j in jobs}
    assert ("antecedent", "an individual donates £1 to your charity") in roles_and_clauses
    assert ("consequent", "You can claim back 25p") in roles_and_clauses
    # The consequent must not have become a free-standing, unconditional
    # root fact -- every job from this sentence must carry a real role.
    assert all(j["role"] != "root" for j in jobs)


def test_each_time_and_whenever_reverse_also_split() -> None:
    """Same 'X <connective> Y' (consequent-first) shape, the other two
    synonyms for 'every time': 'each time' and 'whenever'."""
    for connective in ("each time", "whenever"):
        text = f"You must pay a deposit {connective} you rent a scooter"
        trees = process_text(text)
        assert len(trees) == 1
        assert trees[0].type == "implication", (
            f"{connective!r}: expected implication, got {trees[0].type}"
        )
        jobs = trees_to_llm_jobs(trees)
        roles_and_clauses = {(j["role"], j["clause"]) for j in jobs}
        assert ("antecedent", "you rent a scooter") in roles_and_clauses
        assert ("consequent", "You must pay a deposit") in roles_and_clauses


def test_leading_whenever_and_every_time_also_split() -> None:
    """Leading form (mirrors when_comma): 'Whenever X, Y' / 'Every time X,
    Y' / 'Each time X, Y' must split the same way leading 'When X, Y' does,
    not just the consequent-first form covered above."""
    cases = {
        "whenever": "Whenever you rent a scooter, you must pay a deposit.",
        "every time": "Every time you rent a scooter, you must pay a deposit.",
        "each time": "Each time you rent a scooter, you must pay a deposit.",
    }
    for connective, text in cases.items():
        trees = process_text(text)
        assert trees[0].type == "implication", (
            f"{connective!r}: expected implication, got {trees[0].type}"
        )
        jobs = trees_to_llm_jobs(trees)
        roles_and_clauses = {(j["role"], j["clause"]) for j in jobs}
        assert ("antecedent", "you rent a scooter") in roles_and_clauses
        assert ("consequent", "you must pay a deposit.") in roles_and_clauses or (
            "consequent", "you must pay a deposit"
        ) in roles_and_clauses


def test_every_time_does_not_false_match_unrelated_time_phrases() -> None:
    """Guard against over-matching: ordinary uses of 'time' ('on time', 'in
    time', 'a long time') must not be swept into the new connective and
    incorrectly split."""
    for text in (
        "You must submit the form on time",
        "You must apply in time for the deadline",
        "It took a long time to process the claim",
    ):
        trees = process_text(text)
        assert trees[0].type != "implication", (
            f"{text!r} was incorrectly split as a conditional"
        )
