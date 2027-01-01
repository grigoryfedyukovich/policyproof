import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as legacy
from bench.policy_disagreement import r812_frame_inline as prior
from bench.policy_disagreement import r812_frame_inline_targets as targets
from bench.policy_disagreement.study import stable

SOURCE = (
    "Members may edit any document. "
    "Owners may edit any document. "
    "The restriction on restricted edits attaches to the stated permissions. "
    "Temporary approval clears the restriction."
)


def example(kind, *, clearance=True, qualified=False):
    left, right, restriction, waiver = reader.sentence_inventory(SOURCE)
    reason = legacy.SourceReason(
        sentence_ids=(restriction,), reason="The restriction identifies its own scope."
    )
    ref = kind(
        rules=(prior.RuleLocator(sentence_id=left), prior.RuleLocator(sentence_id=right)),
        evidence=reason,
    )
    conditions = {"owner": True, "restricted": False} if qualified else {"owner": True}
    return targets.InlineFrame(
        grants=(
            targets.InlineGrant(
                when=reader.Condition(action="edit", terms={"member": True}, sentence_ids=(left,))
            ),
            targets.InlineGrant(
                when=reader.Condition(action="edit", terms=conditions, sentence_ids=(right,))
            ),
        ),
        barriers=(
            targets.InlineBarrier(
                when=reader.Condition(
                    action="edit", terms={"restricted": True}, sentence_ids=(restriction,)
                ),
                scope=targets.LocalScope(target=ref),
            ),
        ),
        waivers=(
            targets.InlineWaiver(
                when=reader.Condition(
                    action="edit", terms={"approved": True}, sentence_ids=(waiver,)
                ),
                target=targets.RuleTarget(
                    rules=(prior.RuleLocator(sentence_id=restriction),),
                    evidence=legacy.SourceReason(
                        sentence_ids=(waiver,), reason="The source clears its only restriction."
                    ),
                ),
            ),
        )
        if clearance
        else (),
        unresolved=()
        if clearance
        else (prior.UnresolvedClause(sentence_id=waiver, reason="Approval clause unresolved."),),
    )


def test_direct_group_and_waiver_are_admitted_through_the_versioned_packet():
    inline = example(targets.RuleTarget)
    packet = targets.packet(SOURCE, "reviewer-1", "0" * 32)
    result, compiled = targets.admit(
        stable({"status": "reviewed", "frame": inline.model_dump(mode="json")}), packet, limit=1
    )
    assert packet["protocol"] == targets.PROTOCOL
    assert result["status"] == "complete"
    assert len(result["enumeration"]["alternatives"]) == 1
    assert result["enumeration"]["searched"] == 1
    assert set(compiled.required_targets.values()) == {("grant/1", "grant/2"), ("barrier/1",)}
    (alternative,) = result["enumeration"]["alternatives"].values()
    assert alternative["readings"][0]["bindings"] == compiled.required_targets


def test_one_of_keeps_both_candidates_and_every_compatible_binding():
    compiled = targets.compile_inline(SOURCE, example(targets.OneOfTargets))
    result = targets.enumerate_compiled(SOURCE, compiled)
    (alias,) = compiled.scope_references
    assert result["status"] == "complete"
    assert len(result["alternatives"]) == 2
    assert {
        row["bindings"][alias]
        for alternative in result["alternatives"].values()
        for row in alternative["readings"]
    } == {("grant/1",), ("grant/2",)}
    assert alias not in compiled.required_targets


def test_explicit_choice_with_an_unmaterialized_member_remains_held():
    compiled = targets.compile_inline(SOURCE, example(targets.OneOfTargets, qualified=True))
    result = targets.enumerate_compiled(SOURCE, compiled)
    (alias,) = compiled.scope_references
    assert result["status"] == "incomplete"
    assert result["alternatives"] == {}
    assert result["unmaterialized_target_choices"] == {alias: ["grant/2"]}
    assert len(result["provisional_alternatives"]) == 1


def test_shared_use_inherits_a_direct_scope_without_selecting_another_rule():
    inline = example(targets.RuleTarget, clearance=False)
    _, _, initial, following = reader.sentence_inventory(SOURCE)
    peer = targets.InlineBarrier(
        when=reader.Condition(action="edit", terms={"approved": False}, sentence_ids=(following,)),
        scope=targets.LocalScope(
            target=targets.SharedUse(
                use=prior.RuleLocator(sentence_id=initial),
                evidence=legacy.SourceReason(
                    sentence_ids=(following,), reason="Both restrictions use the same scope."
                ),
            )
        ),
    )
    revised = inline.model_copy(update={"barriers": (*inline.barriers, peer), "unresolved": ()})
    compiled = targets.compile_inline(SOURCE, revised)
    assert compiled.scope_references[0] == compiled.scope_references[1]
    assert len(compiled.required_targets) == 1
    assert targets.enumerate_compiled(SOURCE, compiled, limit=1)["status"] == "complete"


@pytest.mark.parametrize("defect", ["cross_type", "duplicate", "unissued"])
def test_explicit_locators_cannot_relax_into_global_scope(defect):
    inline = example(targets.RuleTarget)
    left, _, restriction, _ = reader.sentence_inventory(SOURCE)
    (barrier,) = inline.barriers
    target = barrier.scope.target
    locators = {
        "cross_type": (prior.RuleLocator(sentence_id=restriction),),
        "duplicate": (
            prior.RuleLocator(sentence_id=left),
            prior.RuleLocator(sentence_id=left, occurrence=1),
        ),
        "unissued": (prior.RuleLocator(sentence_id="unissued"),),
    }
    revised = target.model_copy(update={"rules": locators[defect]})
    barrier = barrier.model_copy(update={"scope": targets.LocalScope(target=revised)})
    invalid = inline.model_copy(update={"barriers": (barrier,)})
    with pytest.raises(ValueError):
        targets.compile_inline(SOURCE, invalid)


def test_unknown_source_meaning_still_produces_a_hold():
    compiled = targets.compile_inline(SOURCE, example(targets.OneOfTargets, clearance=False))
    result = targets.enumerate_compiled(SOURCE, compiled)
    assert result["status"] == "incomplete"
    assert not result["alternatives"]
    assert result["unresolved"]
