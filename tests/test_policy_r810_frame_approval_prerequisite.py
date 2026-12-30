import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_approval_prerequisite as prerequisite
from bench.policy_disagreement import r810_frame_scope_preservation as prior
from bench.policy_disagreement.witness import cedar_domain


def condition(action, sentence, **terms):
    return reader.Condition(action=action, sentence_ids=(sentence,), terms=terms)


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=condition(action, sentence, **terms))


def barrier(key, action, sentence, **terms):
    return targets.Barrier(
        key=key,
        when=condition(action, sentence, **terms),
        scope=reader.GlobalScope(kind="global", sentence_ids=(sentence,)),
    )


def waiver(key, action, sentence, **terms):
    return targets.Waiver(reference=key, when=condition(action, sentence, **terms))


def reference(sentence):
    return targets.TargetReference(kind="barrier", sentence_ids=(sentence,))


def read_and_edit(waiver_approved):
    source = (
        "Nonowner members may read restricted documents with approval. Owners may edit restricted documents. "
        "Suspension overrides every reading grant. Restricted documents are blocked for editing. "
        "Temporary approval clears the restriction for editing only."
    )
    read, edit, suspension, document, clearance = reader.sentence_inventory(source)
    return source, targets.SourceFrame(
        grants=(
            grant("member", "read", read, owner=False, member=True, restricted=True),
            grant("owner", "edit", edit, owner=True, restricted=True),
        ),
        barriers=(
            barrier("suspension", "read", suspension, suspended=True),
            barrier("document", "edit", document, restricted=True),
        ),
        waivers=(
            waiver("spurious", "read", read, approved=waiver_approved),
            waiver("real", "edit", clearance, approved=True),
        ),
        references={"spurious": reference(read), "real": reference(clearance)},
    )


@pytest.mark.parametrize("waiver_approved", [True, False])
def test_restores_prerequisite_while_retaining_genuine_clearance_and_suspension(waiver_approved):
    source, frame = read_and_edit(waiver_approved)
    original = targets.enumerate_readings(source, frame)
    (before,) = original["alternatives"]
    result, recovered = prerequisite.recover(source, frame)
    assert result["before"] == "complete"
    assert result["enumeration"]["status"] == "complete"
    assert result["approval_prerequisite_check"] == {
        "status": "non_expanding",
        "added_profiles": [],
    }
    assert recovered.barriers == frame.barriers
    assert recovered.references == {"real": frame.references["real"]}
    assert recovered.waivers == frame.waivers[1:]
    (receipt,) = result["changes"]
    assert receipt["waiver_approved"] == waiver_approved
    (after,) = result["enumeration"]["alternatives"]
    for index, row in enumerate(cedar_domain().rows):
        if row["edit"]:
            expected = row["owner"] and row["restricted"] and row["approved"]
            assert before[index] == after[index]
        else:
            expected = (
                row["member"]
                and not row["owner"]
                and row["restricted"]
                and row["approved"]
                and not row["suspended"]
            )
        assert (after[index] == "1") == expected


def test_repairs_empty_frame_when_waiver_was_for_the_wrong_action():
    source = (
        "Active nonmember owners may read unrestricted documents with approval. "
        "Nonowner members may edit unrestricted documents. An editing request always fails while the requester is suspended."
    )
    read, edit, suspension = reader.sentence_inventory(source)
    frame = targets.SourceFrame(
        grants=(
            grant(
                "owner", "read", read, member=False, owner=True, restricted=False, suspended=False
            ),
            grant("member", "edit", edit, member=True, owner=False, restricted=False),
        ),
        barriers=(barrier("suspension", "edit", suspension, suspended=True),),
        waivers=(waiver("wrong action", "read", read, approved=True),),
        references={"wrong action": reference(read)},
    )
    assert targets.enumerate_readings(source, frame)["status"] == "empty"
    result, recovered = prerequisite.recover(source, frame)
    assert result["approval_prerequisite_check"] == {
        "status": "source_repair",
        "original_status": "empty",
    }
    assert result["enumeration"]["status"] == "complete"
    assert recovered.grants[0].when.terms == frame.grants[0].when.terms | {"approved": True}
    assert recovered.grants[1:] == frame.grants[1:]
    assert recovered.barriers == frame.barriers
    assert not recovered.waivers and not recovered.references


@pytest.mark.parametrize(
    "issue", ["mixed_evidence", "shared_reference", "different_role", "unresolved"]
)
def test_uncertain_grant_or_waiver_keeps_its_previous_disposition(issue):
    source, frame = read_and_edit(True)
    read, edit, *_ = reader.sentence_inventory(source)
    match issue:
        case "mixed_evidence":
            ref = frame.references["spurious"].model_copy(
                update={
                    "single_target": targets.SourceReason(
                        sentence_ids=(read, edit),
                        reason="Cites separate evidence for the clearance.",
                    )
                }
            )
            frame = frame.model_copy(update={"references": frame.references | {"spurious": ref}})
        case "shared_reference":
            frame = frame.model_copy(
                update={
                    "waivers": (*frame.waivers, waiver("spurious", "edit", edit, approved=True))
                }
            )
        case "different_role":
            mistaken = grant("member", "read", read, owner=True, member=True, restricted=True)
            frame = frame.model_copy(update={"grants": (mistaken, *frame.grants[1:])})
        case "unresolved":
            frame = frame.model_copy(
                update={"unresolved": {read: "The approval condition remains unresolved."}}
            )
    assert prerequisite.recover(source, frame) == prior.recover(source, frame)


def test_rewrite_that_breaks_a_separate_clearance_binding_keeps_the_hold():
    source = (
        "Nonowner members may read restricted documents with approval. Suspension overrides every reading grant. "
        "Suspended nonowners with no approval have an exception to the suspension restriction."
    )
    read, suspension, exception = reader.sentence_inventory(source)
    frame = targets.SourceFrame(
        grants=(grant("member", "read", read, owner=False, member=True, restricted=True),),
        barriers=(barrier("suspension", "read", suspension, suspended=True),),
        waivers=(
            waiver("spurious", "read", read, approved=True),
            waiver("real", "read", exception, approved=False, owner=False, suspended=True),
        ),
        references={"spurious": reference(read), "real": reference(exception)},
    )
    assert targets.enumerate_readings(source, frame)["status"] == "complete"
    receipt, kept = prerequisite.recover(source, frame)
    assert kept == frame
    assert receipt["enumeration"]["status"] == "source_conflict"
    assert receipt["approval_prerequisite_check"] == {
        "status": "unverified_rewrite",
        "rewrite_status": "empty",
    }
