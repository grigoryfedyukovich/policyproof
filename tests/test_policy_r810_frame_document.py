import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_document as document
from bench.policy_disagreement.witness import cedar_domain


def condition(action, sentence, **terms):
    return reader.Condition(action=action, sentence_ids=(sentence,), terms=terms)


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=condition(action, sentence, **terms))


def decide(result, expected):
    assert result["enumeration"]["status"] == "complete"
    (vector,) = result["enumeration"]["alternatives"]
    assert vector == "".join("1" if expected(row) else "0" for row in cedar_domain().rows)


@pytest.mark.parametrize(
    ("source", "action", "restricted"),
    [
        ("Member-owners independently may edit restricted documents when active.", "edit", True),
        ("Member-owners may independently read unrestricted documents when active.", "read", False),
        ("Separately, member-owners can read restricted documents when active.", "read", True),
    ],
)
def test_literal_document_qualifier(source, action, restricted):
    (key,) = reader.sentence_inventory(source)
    original = targets.SourceFrame(
        grants=(grant("independent", action, key, member=True, owner=True, suspended=False),),
        barriers=(),
        waivers=(),
        references={},
    )
    result, frame = document.recover(source, original)
    assert result["before"] == "complete"
    assert frame.grants[0].when.terms == original.grants[0].when.terms | {"restricted": restricted}
    (change,) = result["changes"]
    assert change["sentence"] == key
    assert change["witness"]["restricted"] != restricted
    decide(
        result,
        lambda r: (
            r["edit"] == (action == "edit")
            and r["restricted"] == restricted
            and r["member"]
            and r["owner"]
            and not r["suspended"]
        ),
    )


def test_narrowing_an_independent_grant_preserves_another_route():
    source = "Owners independently may edit restricted documents. Members may edit unrestricted documents."
    owner, member = reader.sentence_inventory(source)
    original = targets.SourceFrame(
        grants=(
            grant("owner", "edit", owner, owner=True),
            grant("member", "edit", member, member=True, restricted=False),
        ),
        barriers=(),
        waivers=(),
        references={},
    )
    result, _ = document.recover(source, original)
    decide(result, lambda r: r["edit"] and (r["owner"] if r["restricted"] else r["member"]))


@pytest.mark.parametrize("waived", [False, True])
def test_category_enforced_by_barrier_or_cleared_by_approval(waived):
    source = (
        "Members independently may read unrestricted documents. Restricted documents are blocked."
    )
    if waived:
        source += " Temporary approval clears the restriction for reading only."
    member, block, *approval = reader.sentence_inventory(source)
    references = (
        {"waiver": targets.TargetReference(kind="barrier", sentence_ids=tuple(approval))}
        if approval
        else {}
    )
    original = targets.SourceFrame(
        grants=(grant("member", "read", member, member=True),),
        barriers=(
            targets.Barrier(
                key="document",
                when=condition("read", block, restricted=True),
                scope=reader.GlobalScope(kind="global", sentence_ids=(block,)),
            ),
        ),
        waivers=tuple(
            targets.Waiver(when=condition("read", key, approved=True), reference="waiver")
            for key in approval
        ),
        references=references,
    )
    result, frame = document.recover(source, original)
    assert frame == original
    assert not result["changes"]
    assert bool(result["document_qualifier_deferrals"]) == waived
    decide(
        result,
        lambda r: (
            not r["edit"] and r["member"] and (not r["restricted"] or waived and r["approved"])
        ),
    )


def test_earlier_two_grant_waiver_does_not_widen_later_independent_edit():
    source = (
        "An active nonowner member has a reading grant. A suspended nonmember owner has an editing grant. "
        "Restriction blocks both grants. Temporary approval waives the restriction for editing only. "
        "Member-owners independently may edit restricted documents when active."
    )
    member, owner, block, approval, later = reader.sentence_inventory(source)
    original = targets.SourceFrame(
        grants=(
            grant("member", "read", member, member=True, owner=False, suspended=False),
            grant("owner", "edit", owner, member=False, owner=True, suspended=True),
            grant("later", "edit", later, member=True, owner=True, suspended=False),
        ),
        barriers=(
            targets.Barrier(
                key="document",
                when=condition("any", block, restricted=True),
                scope=targets.LocalScope(kind="reference", reference="both"),
            ),
        ),
        waivers=(
            targets.Waiver(when=condition("edit", approval, approved=True), reference="waiver"),
        ),
        references={
            "both": targets.TargetReference(kind="grant", sentence_ids=(block,)),
            "waiver": targets.TargetReference(kind="barrier", sentence_ids=(approval,)),
        },
    )
    result, _ = document.recover(source, original)
    assert result["changes"][-1]["outside_category_profiles"] == [50, 51]
    decide(
        result,
        lambda r: (
            r["owner"]
            and (
                r["restricted"] and not r["suspended"]
                if r["member"]
                else r["suspended"] and (not r["restricted"] or r["approved"])
            )
            if r["edit"]
            else r["member"] and not r["owner"] and not r["suspended"] and not r["restricted"]
        ),
    )


def test_qualifier_does_not_silently_eliminate_a_compatible_local_binding():
    source = (
        "Members independently may read restricted documents. Owners may read unrestricted documents. "
        "One grant is blocked for suspended readers of unrestricted documents."
    )
    member, owner, block = reader.sentence_inventory(source)
    original = targets.SourceFrame(
        grants=(
            grant("member", "read", member, member=True),
            grant("owner", "read", owner, owner=True, restricted=False),
        ),
        barriers=(
            targets.Barrier(
                key="suspension",
                when=condition("read", block, restricted=False, suspended=True),
                scope=targets.LocalScope(kind="reference", reference="grant"),
            ),
        ),
        waivers=(),
        references={
            "grant": targets.TargetReference(
                kind="grant",
                sentence_ids=(block,),
                single_target=targets.SourceReason(
                    sentence_ids=(block,), reason="One grant is blocked."
                ),
                excludes={
                    targets.GLOBAL: targets.SourceReason(
                        sentence_ids=(block,), reason="One grant is blocked."
                    )
                },
            )
        },
    )
    result, frame = document.recover(source, original)
    assert result["enumeration"]["status"] == "source_conflict"
    assert (
        result["source_issues"][0]["operation"] == "document_qualifier_changes_compatible_bindings"
    )
    assert frame == original
