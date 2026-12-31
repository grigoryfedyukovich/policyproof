import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_grounding as grounded
from bench.policy_disagreement import r810_frame_source_constraints as frozen
from bench.policy_disagreement import r810_frame_typed_reference_repair as repair
from bench.policy_disagreement.witness import cedar_domain


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=grounded.condition(action, (sentence,), **terms))


def missing_barrier():
    source = (
        "One permission gives members who own a document the right to edit it when it is unrestricted. "
        "Another permission gives nonowner members the right to edit an unrestricted document "
        "after receiving temporary approval. "
        "Nonmember owners may read restricted documents. "
        "Suspension blocks exactly one of the two grants to edit an unrestricted document."
    )
    first, second, unrelated, restriction = reader.sentence_inventory(source)
    frame = targets.SourceFrame(
        grants=(
            grant("owner edit", "edit", first, member=True, owner=True, restricted=False),
            grant(
                "nonowner edit",
                "edit",
                second,
                member=True,
                owner=False,
                restricted=False,
                approved=True,
            ),
            grant("read", "read", unrelated, owner=True, member=False, restricted=True),
        ),
        barriers=(),
        waivers=(),
        references={
            "unattached": targets.TargetReference(kind="grant", sentence_ids=(restriction,))
        },
    )
    return source, frame


def test_restores_missing_restriction_without_choosing_between_two_grants():
    source, frame = missing_barrier()
    assert frozen.recover(source, frame)[0]["enumeration"]["status"] == "invalid_frame"
    receipt, revised = repair.recover(source, frame)
    assert revised.grants == frame.grants
    assert receipt["typed_reference_repair"]["status"] == "verified"
    assert receipt["enumeration"]["status"] == "complete"
    assert len(receipt["enumeration"]["alternatives"]) == 2
    for vector, result in receipt["enumeration"]["alternatives"].items():
        (reading,) = result["readings"]
        (target,) = reading["bindings"]["unattached"]
        assert target in {"owner edit", "nonowner edit"}
        for row, vote in zip(cedar_domain().rows, vector, strict=True):
            if row["edit"]:
                route = "owner edit" if row["owner"] else "nonowner edit"
                allowed = (
                    row["member"]
                    and not row["restricted"]
                    and (row["owner"] or row["approved"])
                    and not (row["suspended"] and target == route)
                )
            else:
                allowed = row["owner"] and not row["member"] and row["restricted"]
            assert (vote == "1") == allowed
    assert repair.recover(source, revised) == frozen.recover(source, revised)


@pytest.mark.parametrize("bad", ["another_document", "wrong_kind", "exclude_one", "budget"])
def test_keeps_the_missing_barrier_unavailable_without_proof_of_both_choices(bad):
    source, frame = missing_barrier()
    key = "unattached"
    ref = frame.references[key]
    limit = targets.MAX_ASSIGNMENTS
    if bad == "another_document":
        source = source.replace("grants to edit an unrestricted", "grants to edit a restricted")
    elif bad == "wrong_kind":
        ref = ref.model_copy(update={"kind": "barrier"})
    elif bad == "exclude_one":
        ref = ref.model_copy(
            update={
                "excludes": {
                    "owner edit": targets.SourceReason(
                        sentence_ids=ref.sentence_ids,
                        reason="The reviewer excludes a source-backed choice.",
                    )
                }
            }
        )
    else:
        limit = 1
    submitted = frame.model_copy(update={"references": {key: ref}})
    receipt, unchanged = repair.recover(source, submitted, limit=limit)
    assert receipt["enumeration"]["status"] == "invalid_frame"
    assert unchanged == submitted


def misplaced_waiver():
    source = (
        "Reading a restricted document is available when the requester is an owner without membership. "
        "For a member who is also an owner, editing an unrestricted document is available only "
        "while suspended and only with temporary approval. "
        "Separately, someone who is neither an owner nor a member may read an unrestricted document while active."
    )
    first, second, third = reader.sentence_inventory(source)
    condition = {"member": True, "owner": True, "restricted": False, "suspended": True}
    frame = targets.SourceFrame(
        grants=(
            grant("read owner", "read", first, owner=True, member=False, restricted=True),
            grant("edit both", "edit", second, **condition),
            grant(
                "read nonowner",
                "read",
                third,
                owner=False,
                member=False,
                restricted=False,
                suspended=False,
            ),
        ),
        barriers=(),
        waivers=(
            targets.Waiver(
                when=grounded.condition("edit", (second,), **condition, approved=False),
                reference="orphaned approval",
            ),
        ),
        references={
            "orphaned approval": targets.TargetReference(kind="barrier", sentence_ids=(second,))
        },
    )
    return source, frame


def test_conjoins_approval_to_the_stated_route_and_preserves_both_other_routes():
    source, frame = misplaced_waiver()
    assert frozen.recover(source, frame)[0]["enumeration"]["status"] == "empty"
    receipt, revised = repair.recover(source, frame)
    assert not revised.waivers and not revised.references
    assert revised.grants[0] == frame.grants[0] and revised.grants[2] == frame.grants[2]
    assert revised.grants[1].when.terms == frame.grants[1].when.terms | {"approved": True}
    (vector,) = receipt["enumeration"]["alternatives"]
    for row, vote in zip(cedar_domain().rows, vector, strict=True):
        if row["edit"]:
            expected = row["member"] and row["owner"] and row["suspended"] and row["approved"]
            expected = expected and not row["restricted"]
        else:
            expected = not row["member"] and (
                (row["owner"] and row["restricted"])
                or (not row["owner"] and not row["restricted"] and not row["suspended"])
            )
        assert (vote == "1") == expected


def test_preserves_an_unresolved_conjunct_and_does_not_convert_discretionary_approval():
    source, frame = misplaced_waiver()
    source = source.replace("only with temporary approval", "normally with temporary approval")
    receipt, unchanged = repair.recover(source, frame)
    assert receipt["enumeration"]["status"] == "empty"
    assert unchanged == frame
