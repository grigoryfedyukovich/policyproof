import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_literal_grant as literal
from bench.policy_disagreement import r810_frame_universal_scope as prior
from bench.policy_disagreement.witness import cedar_domain


def condition(action, sentence, **terms):
    return reader.Condition(action=action, sentence_ids=(sentence,), terms=terms)


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=condition(action, sentence, **terms))


def document_barrier(key, action, sentence, **terms):
    return targets.Barrier(
        key=key,
        when=condition(action, sentence, **terms),
        scope=reader.GlobalScope(kind="global", sentence_ids=(sentence,)),
    )


def separate_actions(action, terms):
    other = "read" if action == "edit" else "edit"
    source = (
        f"Active nonmember owners may {other} documents of either category. "
        f"Nonowner members may {action} unrestricted documents. "
        f"Restricted documents are blocked for {other}ing. "
        f"Temporary approval clears the {other}ing restriction for nonmember owners."
    )
    owner, member, block, clearance = reader.sentence_inventory(source)
    return source, targets.SourceFrame(
        grants=(
            grant("owner", other, owner, owner=True, member=False, suspended=False),
            grant("member", action, member, owner=False, member=True, **terms),
        ),
        barriers=(document_barrier("document", other, block, restricted=True),),
        waivers=(
            targets.Waiver(
                reference="document clearance",
                when=condition(other, clearance, approved=True, owner=True, member=False),
            ),
        ),
        references={
            "document clearance": targets.TargetReference(kind="barrier", sentence_ids=(clearance,))
        },
    )


@pytest.mark.parametrize(
    ("action", "terms"),
    [
        ("edit", {"restricted": False, "suspended": False}),
        ("edit", {}),
        ("read", {"suspended": True}),
    ],
)
def test_corrects_literal_grant_without_changing_the_other_action(action, terms):
    source, frame = separate_actions(action, terms)
    before, _ = prior.recover(source, frame)
    (old,) = before["enumeration"]["alternatives"]
    result, revised = literal.recover(source, frame)
    status = result["enumeration"]["status"]
    assert status == "complete"
    assert revised.grants[0] == frame.grants[0]
    assert revised.grants[1].when.terms == {"owner": False, "member": True, "restricted": False}
    assert revised.barriers == frame.barriers
    assert revised.waivers == frame.waivers
    assert revised.references == frame.references
    (new,) = result["enumeration"]["alternatives"]
    (change,) = result["changes"]
    assert change["status"] == "verified"
    assert bool(change["added_profiles"]) == ("suspended" in terms)
    assert bool(change["withdrawn_profiles"]) == ("restricted" not in terms)
    for i, row in enumerate(cedar_domain().rows):
        if row["edit"] == (action == "edit"):
            expected = row["member"] and not row["owner"] and not row["restricted"]
        else:
            expected = (
                row["owner"]
                and not row["member"]
                and not row["suspended"]
                and (not row["restricted"] or row["approved"])
            )
            assert old[i] == new[i]
        assert (new[i] == "1") == expected


def test_contextual_clearance_for_the_same_action_is_not_narrowed():
    source = (
        "Members may edit unrestricted documents. Restricted documents are blocked for editing. "
        "Approval clears the editing restriction."
    )
    member, block, clearance = reader.sentence_inventory(source)
    frame = targets.SourceFrame(
        grants=(grant("member", "edit", member, member=True),),
        barriers=(document_barrier("document", "edit", block, restricted=True),),
        waivers=(
            targets.Waiver(reference="clearance", when=condition("edit", clearance, approved=True)),
        ),
        references={
            "clearance": targets.TargetReference(kind="barrier", sentence_ids=(clearance,))
        },
    )
    result, unchanged = literal.recover(source, frame)
    assert unchanged == frame
    assert result["enumeration"]["status"] == "complete"
    assert result["literal_grant_deferrals"][0]["blocking_sentences"] == [block, clearance]


def test_unknown_activity_context_is_not_removed():
    source = "Members may edit unrestricted documents. Suspended requesters are ineligible for this permission."
    member, block = reader.sentence_inventory(source)
    frame = targets.SourceFrame(
        grants=(grant("member", "edit", member, member=True, restricted=False, suspended=False),),
        barriers=(document_barrier("suspension", "edit", block, suspended=True),),
        waivers=(),
        references={},
    )
    result, unchanged = literal.recover(source, frame)
    assert unchanged == frame
    assert result["literal_grant_deferrals"][0]["blocking_sentences"] == [block]


def test_explicit_activity_condition_survives_document_repair():
    source = "Active members may edit unrestricted documents."
    (member,) = reader.sentence_inventory(source)
    frame = targets.SourceFrame(
        grants=(grant("member", "edit", member, member=True, suspended=False),),
        barriers=(),
        waivers=(),
        references={},
    )
    result, corrected = literal.recover(source, frame)
    assert result["enumeration"]["status"] == "complete"
    assert corrected.grants[0].when.terms == {
        "member": True,
        "suspended": False,
        "restricted": False,
    }
    assert result["changes"][0]["added_profiles"] == []


def test_separate_source_for_a_grant_condition_is_preserved():
    source = "Members may edit unrestricted documents. That grant is available only while active."
    member, active = reader.sentence_inventory(source)
    frame = targets.SourceFrame(
        grants=(
            reader.Grant(
                key="member",
                when=reader.Condition(
                    action="edit",
                    sentence_ids=(member, active),
                    terms={"member": True, "suspended": False, "restricted": False},
                ),
            ),
        ),
        barriers=(),
        waivers=(),
        references={},
    )
    assert literal.recover(source, frame) == prior.recover(source, frame)
