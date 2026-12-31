import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as legacy
from bench.policy_disagreement import r812_frame_inline as inline
from bench.policy_disagreement.study import stable

SOURCE = (
    "Owners may read restricted documents. "
    "Members may read restricted documents. "
    "Suspension disables exactly one of these reading permissions. "
    "Temporary approval lifts that restriction."
)


def condition(action, ids, **terms):
    return reader.Condition(action=action, terms=terms, sentence_ids=ids)


def example(*, clear=True, duplicate=False):
    owner, member, restriction, clearance = reader.sentence_inventory(SOURCE)
    ids = (restriction, restriction) if duplicate else (restriction,)
    proof = legacy.SourceReason(sentence_ids=ids, reason="Only one permission is affected.")
    target = inline.GrantTarget(
        sentence_ids=ids, single_target=proof, phrase="exactly one of these reading permissions"
    )
    draft = inline.InlineFrame(
        grants=(
            inline.InlineGrant(when=condition("read", (owner,), owner=True, restricted=True)),
            inline.InlineGrant(when=condition("read", (member,), member=True, restricted=True)),
        ),
        barriers=(
            inline.InlineBarrier(
                when=condition("read", ids, suspended=True), scope=inline.LocalScope(target=target)
            ),
        ),
        waivers=(
            inline.InlineWaiver(
                when=condition("read", (clearance,), approved=True),
                target=inline.BarrierTarget(sentence_ids=(clearance,)),
            ),
        )
        if clear
        else (),
        unresolved=()
        if clear
        else (
            inline.UnresolvedClause(sentence_id=clearance, reason="Clearance withheld for review."),
        ),
    )
    return draft


def test_host_packet_admits_two_cited_singleton_bindings_and_deduplicates_in_place():
    draft = example(duplicate=True)
    issued = inline.packet(SOURCE, "reviewer-1", "f" * 32)
    serialized = stable({"status": "reviewed", "frame": draft.model_dump(mode="json")})
    receipt, compiled = inline.admit(serialized, issued)
    assert receipt["status"] == "complete"
    assert issued["protocol"] == inline.PROTOCOL
    assert len(receipt["enumeration"]["alternatives"]) == 2
    assert compiled.grant_ids == ("grant/1", "grant/2")
    (scope,), (clearance,) = compiled.scope_references, compiled.waiver_references
    assert compiled.frame.references[scope].kind == "grant"
    assert compiled.frame.references[clearance].kind == "barrier"
    assert set(compiled.frame.references[scope].excludes) == {legacy.GLOBAL}
    assert len(compiled.frame.barriers[0].when.sentence_ids) == 1
    assert len(compiled.frame.references[scope].single_target.sentence_ids) == 1
    assert len(draft.barriers[0].when.sentence_ids) == 2
    assert (
        receipt["host_evidence"]["grant-use/1"]["phrase"]
        == "exactly one of these reading permissions"
    )
    assert inline.admit(serialized, issued)[0] == receipt


def test_explicit_sharing_reuses_a_typed_target_and_preserves_its_source_proof():
    draft = example(clear=False)
    owner, member, restriction, later = reader.sentence_inventory(SOURCE)
    shared = inline.SharedTarget(
        use=inline.RuleLocator(sentence_id=restriction),
        evidence=legacy.SourceReason(
            sentence_ids=(later,), reason="It refers to the same permission."
        ),
    )
    new_barrier = inline.InlineBarrier(
        when=condition("read", (later,), approved=False),
        scope=inline.LocalScope(target=shared),
    )
    proposal = draft.model_copy(
        update={"barriers": (*draft.barriers, new_barrier), "unresolved": ()}
    )
    compiled = inline.compile_inline(SOURCE, proposal)
    assert len(compiled.frame.references) == 1
    assert compiled.scope_references[0] == compiled.scope_references[1]
    receipt = compiled.evidence["grant-use/2"]
    assert receipt["shares_with"] == "grant-use/1"
    assert receipt["evidence"]["sentence_ids"] == [later]


def test_identical_target_evidence_does_not_merge_independent_uses():
    draft = example(clear=False)
    _, _, _, later = reader.sentence_inventory(SOURCE)
    second = draft.barriers[0].model_copy(
        update={"when": condition("read", (later,), approved=False)}
    )
    proposal = draft.model_copy(update={"barriers": (*draft.barriers, second), "unresolved": ()})
    compiled = inline.compile_inline(SOURCE, proposal)
    assert len(compiled.frame.references) == 2
    assert len(set(compiled.scope_references)) == 2


@pytest.mark.parametrize("defect", ["cycle", "cross_type", "bad_span", "unknown"])
def test_invalid_inline_targets_are_held_without_falling_back_to_global_scope(defect):
    draft = example()
    _, _, restriction, clearance = reader.sentence_inventory(SOURCE)
    barrier, waiver = draft.barriers[0], draft.waivers[0]
    original = barrier.scope.target
    if defect in {"cycle", "cross_type"}:
        shared = inline.SharedTarget(
            use=inline.RuleLocator(sentence_id=restriction),
            evidence=legacy.SourceReason(sentence_ids=(restriction,), reason="Potential link."),
        )
        if defect == "cycle":
            barrier = barrier.model_copy(update={"scope": inline.LocalScope(target=shared)})
        else:
            waiver = waiver.model_copy(update={"target": shared})
    else:
        updates = (
            {"phrase": "not in the supplied text"}
            if defect == "bad_span"
            else {"sentence_ids": ("source:p0001.s99",)}
        )
        barrier = barrier.model_copy(
            update={"scope": inline.LocalScope(target=original.model_copy(update=updates))}
        )
    modified = draft.model_copy(update={"barriers": (barrier,), "waivers": (waiver,)})
    packet = inline.packet(SOURCE, "reviewer-2", "f" * 32)
    receipt, compiled = inline.admit(
        stable({"status": "reviewed", "frame": modified.model_dump(mode="json")}), packet
    )
    assert receipt["status"] == "invalid"
    assert compiled is None


def test_locators_require_explicit_occurrence_for_multiple_rules_from_one_sentence():
    draft = example()
    owner = draft.grants[0].when.sentence_ids[0]
    other = draft.grants[1].when.sentence_ids[0]
    second = draft.grants[1].model_copy(
        update={"when": draft.grants[1].when.model_copy(update={"sentence_ids": (owner, other)})}
    )
    restriction = draft.barriers[0]
    target = restriction.scope.target
    proof = legacy.SourceReason(sentence_ids=target.sentence_ids, reason="Exclude one named route.")
    selection = inline.Exclude(target=inline.RuleLocator(sentence_id=owner), evidence=proof)
    model = draft.model_copy(update={"grants": (draft.grants[0], second)})

    def selecting(exclude):
        revised = target.model_copy(update={"excludes": (exclude,)})
        barrier = restriction.model_copy(update={"scope": inline.LocalScope(target=revised)})
        return model.model_copy(update={"barriers": (barrier,)})

    with pytest.raises(ValueError, match="missing or ambiguous"):
        inline.compile_inline(SOURCE, selecting(selection))
    selection = selection.model_copy(
        update={"target": inline.RuleLocator(sentence_id=owner, occurrence=2)}
    )
    compiled = inline.compile_inline(SOURCE, selecting(selection))
    (reference,) = compiled.scope_references
    assert set(compiled.frame.references[reference].excludes) == {legacy.GLOBAL, "grant/2"}


def test_empty_target_sets_and_unresolved_clauses_are_kept_unavailable():
    draft = example()
    barrier = draft.barriers[0]
    target = barrier.scope.target
    exclusions = tuple(
        inline.Exclude(
            target=inline.RuleLocator(sentence_id=row.when.sentence_ids[0]),
            evidence=legacy.SourceReason(
                sentence_ids=target.sentence_ids, reason="Excluded by source."
            ),
        )
        for row in draft.grants
    )
    revised = barrier.model_copy(
        update={
            "scope": inline.LocalScope(target=target.model_copy(update={"excludes": exclusions}))
        }
    )
    frame = inline.compile_inline(SOURCE, draft.model_copy(update={"barriers": (revised,)})).frame
    assert legacy.enumerate_readings(SOURCE, frame)["status"] == "empty"
    unresolved = inline.compile_inline(SOURCE, example(clear=False)).frame
    assert legacy.enumerate_readings(SOURCE, unresolved)["status"] == "incomplete"


def test_python_constructor_cannot_hide_global_evidence_on_a_waiver():
    draft = example()
    (original,) = draft.waivers
    clause = original.when.sentence_ids
    wrong_type = inline.GrantTarget(
        sentence_ids=clause,
        global_alternative=legacy.SourceReason(sentence_ids=clause, reason="Overbroad waiver."),
    )
    invalid = draft.model_copy(
        update={"waivers": (original.model_copy(update={"target": wrong_type}),)}
    )
    with pytest.raises(ValueError, match="global_alternative"):
        inline.compile_inline(SOURCE, invalid)


def test_unresolved_notes_bind_to_issued_sentences_and_keep_the_original_reason():
    draft = example(clear=False)
    (note,) = draft.unresolved
    duplicate = draft.model_copy(update={"unresolved": (note, note)})
    bound = inline.compile_inline(SOURCE, duplicate).frame
    assert bound.unresolved == {note.sentence_id: note.reason}
    assert legacy.enumerate_readings(SOURCE, bound)["status"] == "incomplete"

    unissued = note.model_copy(update={"sentence_id": "ambiguous_target"})
    with pytest.raises(ValueError, match="unknown source sentences"):
        inline.compile_inline(SOURCE, draft.model_copy(update={"unresolved": (unissued,)}))
    conflict = note.model_copy(update={"reason": "A different condition remains unresolved."})
    with pytest.raises(ValueError, match="conflicting unresolved notes"):
        inline.compile_inline(SOURCE, draft.model_copy(update={"unresolved": (note, conflict)}))
