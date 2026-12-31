"""Compatibility checks for source-linked inline migration."""

import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as legacy
from bench.policy_disagreement import r812_frame_inline as inline
from bench.policy_disagreement import r812_frame_inline_replay as replay

CLAUSES = (
    "Members may read.",
    "Owners may read.",
    "Approved requesters may edit.",
    "Suspension disables exactly one reading permission.",
    "Restriction also disables that same permission.",
    "Active approved readers may lift exactly one denial.",
    "Ownership lifts that same denial.",
)


def _source_frame(
    clauses=CLAUSES,
    *,
    shared=True,
    global_alternative=False,
    empty=False,
):
    source = " ".join(clauses)
    inventory = reader.sentence_inventory(source)
    anchors = {row["text"]: key for key, row in inventory.items()}
    member, owner, edit, suspension, restriction, approval, ownership = (
        anchors[text] for text in CLAUSES
    )

    grants = (
        reader.Grant(
            key="z_member",
            when=reader.Condition(action="read", terms={"member": True}, sentence_ids=(member,)),
        ),
        reader.Grant(
            key="a_owner",
            when=reader.Condition(action="read", terms={"owner": True}, sentence_ids=(owner,)),
        ),
        reader.Grant(
            key="m_edit",
            when=reader.Condition(action="edit", terms={"approved": True}, sentence_ids=(edit,)),
        ),
    )
    grant_reason = legacy.SourceReason(
        sentence_ids=(suspension, restriction),
        reason="The restrictions name one permission.",
    )
    exclusions = {
        "m_edit": legacy.SourceReason(
            sentence_ids=(suspension,), reason="The restriction names reading."
        )
    }
    if not global_alternative:
        exclusions[legacy.GLOBAL] = grant_reason
    if empty:
        exclusions.update({"z_member": grant_reason, "a_owner": grant_reason})
    grant_target = legacy.TargetReference(
        kind="grant",
        sentence_ids=(suspension, restriction),
        single_target=grant_reason,
        excludes=exclusions,
    )
    first_ref = "z_scope"
    second_ref = first_ref if shared else "a_scope"
    barriers = (
        legacy.Barrier(
            key="z_suspension",
            when=reader.Condition(
                action="read", terms={"suspended": True}, sentence_ids=(suspension,)
            ),
            scope=legacy.LocalScope(kind="reference", reference=first_ref),
        ),
        legacy.Barrier(
            key="a_restriction",
            when=reader.Condition(
                action="read", terms={"restricted": True}, sentence_ids=(restriction,)
            ),
            scope=legacy.LocalScope(kind="reference", reference=second_ref),
        ),
    )
    waiver_target = legacy.TargetReference(
        kind="barrier",
        sentence_ids=(approval, ownership),
        single_target=legacy.SourceReason(
            sentence_ids=(approval, ownership), reason="The clearances lift one shared denial."
        ),
    )
    waivers = (
        legacy.Waiver(
            when=reader.Condition(
                action="read",
                terms={"approved": True, "suspended": False},
                sentence_ids=(approval,),
            ),
            reference="shared_denial",
        ),
        legacy.Waiver(
            when=reader.Condition(action="read", terms={"owner": True}, sentence_ids=(ownership,)),
            reference="shared_denial",
        ),
    )
    return source, legacy.SourceFrame(
        grants=grants,
        barriers=barriers,
        waivers=waivers,
        references={
            first_ref: grant_target,
            second_ref: grant_target,
            "shared_denial": waiver_target,
        },
    )


def test_migration_preserves_ambiguous_bindings_and_type_specific_sharing():
    source, archived = _source_frame()
    frame = replay.from_legacy(source, archived)
    assert isinstance(frame.barriers[0].scope.target, inline.GrantTarget)
    assert isinstance(frame.barriers[1].scope.target, inline.SharedTarget)
    assert isinstance(frame.waivers[0].target, inline.BarrierTarget)
    assert isinstance(frame.waivers[1].target, inline.SharedTarget)

    translated = inline.compile_inline(source, frame)
    receipt = replay.verify_equivalence(source, archived, translated)
    assert receipt["enumeration_status"] == "complete"
    assert receipt["decision_classes"] == 2
    assert receipt["executable_bindings"] == 2
    assert receipt["incompatible_bindings"] == 2
    assert translated.scope_references[0] == translated.scope_references[1]
    assert translated.waiver_references[0] == translated.waiver_references[1]
    assert translated.scope_references[0] != translated.waiver_references[0]
    assert not set(translated.grant_ids) & {row.key for row in archived.grants}


def test_identical_legacy_reference_content_does_not_imply_shared_identity():
    source, archived = _source_frame(shared=False)
    frame = replay.from_legacy(source, archived)
    translated = inline.compile_inline(source, frame)
    assert isinstance(frame.barriers[0].scope.target, inline.GrantTarget)
    assert isinstance(frame.barriers[1].scope.target, inline.GrantTarget)
    assert translated.scope_references[0] != translated.scope_references[1]
    assert replay.verify_equivalence(source, archived, translated)["executable_bindings"] == 4


def test_archived_global_candidate_survives_as_an_explicit_compatibility_alternative():
    source, archived = _source_frame(global_alternative=True)
    frame = replay.from_legacy(source, archived)
    proof = frame.barriers[0].scope.target.global_alternative
    assert proof.sentence_ids == archived.references["z_scope"].sentence_ids
    translated = inline.compile_inline(source, frame)
    receipt = replay.verify_equivalence(source, archived, translated)
    assert receipt["executable_bindings"] == 3


def test_reordered_source_and_updated_citations_keep_the_decision_classes():
    source, archived = _source_frame()
    reordered_source, reordered = _source_frame(tuple(reversed(CLAUSES)))
    translated = inline.compile_inline(
        reordered_source, replay.from_legacy(reordered_source, reordered)
    )
    receipt = replay.verify_equivalence(reordered_source, reordered, translated)
    original_vectors = set(legacy.enumerate_readings(source, archived)["alternatives"])
    new_vectors = set(legacy.enumerate_readings(reordered_source, translated.frame)["alternatives"])
    assert receipt["decision_classes"] == 2
    assert new_vectors == original_vectors


def test_exclusion_identifies_one_rule_from_a_shared_source_sentence():
    source = "Members may read and edit. Suspension disables reading."
    grant_anchor, denial_anchor = reader.sentence_inventory(source)
    grants = tuple(
        reader.Grant(
            key=action,
            when=reader.Condition(
                action=action, terms={"member": True}, sentence_ids=(grant_anchor,)
            ),
        )
        for action in ("read", "edit")
    )
    proof = legacy.SourceReason(sentence_ids=(denial_anchor,), reason="Reading only.")
    archived = legacy.SourceFrame(
        grants=grants,
        barriers=(
            legacy.Barrier(
                key="denial",
                when=reader.Condition(
                    action="read", terms={"suspended": True}, sentence_ids=(denial_anchor,)
                ),
                scope=legacy.LocalScope(kind="reference", reference="local"),
            ),
        ),
        waivers=(),
        references={
            "local": legacy.TargetReference(
                kind="grant",
                sentence_ids=(denial_anchor,),
                excludes={"edit": proof, legacy.GLOBAL: proof},
            )
        },
    )
    frame = replay.from_legacy(source, archived)
    assert frame.barriers[0].scope.target.excludes[0].target == inline.RuleLocator(
        sentence_id=grant_anchor, occurrence=2
    )
    assert (
        replay.verify_equivalence(source, archived, inline.compile_inline(source, frame))[
            "executable_bindings"
        ]
        == 1
    )


def test_unresolved_source_meaning_stays_held():
    source, archived = _source_frame()
    source += "Whether there is a further exception remains unresolved."
    anchor = next(reversed(reader.sentence_inventory(source)))
    unresolved = {anchor: "The source leaves the exception open."}
    archived = archived.model_copy(update={"unresolved": unresolved})
    translated = inline.compile_inline(source, replay.from_legacy(source, archived))
    result = replay.verify_equivalence(source, archived, translated)
    assert translated.frame.unresolved == unresolved
    assert result["enumeration_status"] == "incomplete"
    assert result["decision_classes"] == 0


def test_empty_target_set_is_preserved_without_adding_global_scope():
    source, archived = _source_frame(empty=True)
    translated = inline.compile_inline(source, replay.from_legacy(source, archived))
    receipt = replay.verify_equivalence(source, archived, translated)
    assert receipt["enumeration_status"] == "empty"
    assert receipt["decision_classes"] == 0
    assert receipt["searched_bindings"] == 0


def test_migration_rejects_a_legacy_reference_with_cross_type_uses():
    source, archived = _source_frame()
    first, second = archived.waivers
    broken = archived.model_copy(
        update={"waivers": (first.model_copy(update={"reference": "z_scope"}), second)}
    )
    with pytest.raises(ValueError, match="different target types"):
        replay.from_legacy(source, broken)


def test_verifier_rejects_lost_source_evidence_even_when_decision_bits_match():
    source, archived = _source_frame()
    frame = replay.from_legacy(source, archived)
    first, second = frame.barriers
    target = first.scope.target
    changed_target = target.model_copy(
        update={
            "single_target": target.single_target.model_copy(update={"reason": "Changed proof."})
        }
    )
    changed_first = first.model_copy(
        update={"scope": first.scope.model_copy(update={"target": changed_target})}
    )
    changed = frame.model_copy(update={"barriers": (changed_first, second)})
    with pytest.raises(ValueError, match="source evidence"):
        replay.verify_equivalence(source, archived, inline.compile_inline(source, changed))
