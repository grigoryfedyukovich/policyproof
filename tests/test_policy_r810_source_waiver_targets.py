import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_source_waiver_targets as waiver_targets
from bench.policy_disagreement.witness import cedar_domain


def condition(action, sentence, **terms):
    return reader.Condition(action=action, sentence_ids=(sentence,), terms=terms)


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=condition(action, sentence, **terms))


def global_scope(sentence):
    return reader.GlobalScope(kind="global", sentence_ids=(sentence,))


def global_barrier(key, action, sentence, **terms):
    return targets.Barrier(
        key=key, when=condition(action, sentence, **terms), scope=global_scope(sentence)
    )


def source_proof(sentence):
    return targets.SourceReason(sentence_ids=(sentence,), reason="The source names one referent.")


def reference(kind, sentence, **excludes):
    return targets.TargetReference(
        kind=kind, sentence_ids=(sentence,), single_target=source_proof(sentence), excludes=excludes
    )


def assert_decisions(source, frame, predicate):
    result = targets.enumerate_readings(source, frame)
    assert result["status"] == "complete"
    (vector,) = result["alternatives"]
    for row, bit in zip(cedar_domain().rows, vector, strict=True):
        assert (bit == "1") == predicate(row), row


def local_draft(*, globalized=False):
    source = (
        "Nonmember owners may edit documents of either category. "
        "Nonowner members may edit restricted documents. "
        "The editing grant for nonmember owners is blocked for restricted documents. "
        "Approval lifts that barrier for that grant. "
        "Suspension overrides every editing grant."
    )
    named, overlapping, category, waiver, suspension = reader.sentence_inventory(source)
    if globalized:
        scope = global_scope(category)
        refs = {}
    else:
        scope = targets.LocalScope(kind="reference", reference="limited-route")
        refs = {
            "limited-route": reference(
                "grant",
                category,
                **{key: source_proof(category) for key in (targets.GLOBAL, "member-route")},
            )
        }
    return source, targets.SourceFrame(
        grants=(
            grant("owner-route", "edit", named, member=False, owner=True),
            grant("member-route", "edit", overlapping, member=True, owner=False, restricted=True),
        ),
        barriers=(
            global_barrier("suspension", "edit", suspension, suspended=True),
            targets.Barrier(
                key="category", when=condition("edit", category, restricted=True), scope=scope
            ),
        ),
        waivers=(targets.Waiver(when=condition("edit", waiver, approved=True), reference="lift"),),
        references=refs | {"lift": reference("barrier", waiver)},
    )


@pytest.mark.parametrize("globalized", [False, True])
def test_identifies_the_named_grant_and_category_barrier_independently(globalized):
    source, frame = local_draft(globalized=globalized)
    inventory = reader.sentence_inventory(source)
    named, _, category, waiver, suspension = inventory
    before = targets.enumerate_readings(source, frame)
    assert before["status"] == "complete"
    assert len(before["alternatives"]) > 1

    revised, changes = waiver_targets.apply(frame, inventory)
    (change,) = changes
    assert change["sentence"] == waiver
    assert change["target"] == "category"
    assert change["target_sentence"] == category
    assert change["target_proof"]["affected_grants"] == [
        {"key": "owner-route", "sentence": named, **inventory[named]}
    ]
    assert change["target_proof"]["barrier_span"] == inventory[category]
    assert revised.references["lift"].excludes["suspension"].sentence_ids == (waiver, category)
    assert revised.barriers == frame.barriers
    assert revised.grants == frame.grants
    assert revised.waivers == frame.waivers
    assert inventory[suspension]["start"] > inventory[waiver]["end"]
    assert waiver_targets.apply(revised, inventory) == (revised, [])

    def permits(row):
        owner_route = (
            row["owner"] and not row["member"] and (row["approved"] or not row["restricted"])
        )
        member_route = row["member"] and not row["owner"] and row["restricted"]
        if globalized:
            member_route = member_route and row["approved"]
        return row["edit"] and not row["suspended"] and (owner_route or member_route)

    assert_decisions(source, revised, permits)


def approval_draft(*, forward=False):
    requirement = "Unrestricted edits require temporary approval."
    suspension = "Suspension overrides every editing grant."
    if forward:
        exception = (
            "The approval requirement for editing unrestricted documents "
            "is waived for nonowner members."
        )
        clauses = [exception, suspension, requirement]
    else:
        exception = "The requirement is waived for nonowner members."
        clauses = [requirement, exception, suspension]
    source = "Members may edit unrestricted documents. " + " ".join(clauses)
    member = next(iter(reader.sentence_inventory(source)))
    ids = {item["text"]: key for key, item in reader.sentence_inventory(source).items()}
    return source, targets.SourceFrame(
        grants=(grant("member", "edit", member, member=True, restricted=False),),
        barriers=(
            global_barrier("approval", "edit", ids[requirement], restricted=False, approved=False),
            global_barrier("suspension", "edit", ids[suspension], suspended=True),
        ),
        waivers=(
            targets.Waiver(
                when=condition("edit", ids[exception], member=True, owner=False),
                reference="exception",
            ),
        ),
        references={"exception": reference("barrier", ids[exception])},
    )


@pytest.mark.parametrize("forward", [False, True])
def test_approval_waiver_resolves_the_requirement_and_preserves_suspension(forward):
    source, frame = approval_draft(forward=forward)
    inventory = reader.sentence_inventory(source)
    revised, changes = waiver_targets.apply(frame, inventory)
    (change,) = changes
    assert change["target"] == "approval"
    if forward:
        proof = change["target_proof"]
        assert proof["waiver_span"]["start"] < proof["barrier_span"]["start"]

    def permits(row):
        return (
            row["edit"]
            and row["member"]
            and not row["restricted"]
            and not row["suspended"]
            and (row["approved"] or not row["owner"])
        )

    assert_decisions(source, revised, permits)


def test_explicit_category_clearance_can_name_a_later_barrier():
    source = (
        "Owners may read restricted documents. "
        "Temporary approval lifts the reading barrier on restricted documents. "
        "Suspension overrides every reading grant.\n\n"
        "Restricted documents are blocked for reading."
    )
    inventory = reader.sentence_inventory(source)
    owner, waiver, suspension, block = inventory
    frame = targets.SourceFrame(
        grants=(grant("owner", "read", owner, owner=True, restricted=True),),
        barriers=(
            global_barrier("suspension", "read", suspension, suspended=True),
            global_barrier("category", "read", block, restricted=True),
        ),
        waivers=(targets.Waiver(when=condition("read", waiver, approved=True), reference="lift"),),
        references={"lift": reference("barrier", waiver)},
    )
    revised, changes = waiver_targets.apply(frame, inventory)
    assert [change["target_sentence"] for change in changes] == [block]
    assert_decisions(
        source,
        revised,
        lambda row: (
            not row["edit"]
            and row["owner"]
            and row["restricted"]
            and row["approved"]
            and not row["suspended"]
        ),
    )


def test_preserves_the_reference_when_two_source_barriers_match():
    source = (
        "Owners may read restricted documents. "
        "Approval lifts the reading restriction for restricted documents. "
        "Restricted documents are blocked for reading. "
        "The reading grant for owners is barred for restricted documents."
    )
    inventory = reader.sentence_inventory(source)
    owner, waiver, block, owner_block = inventory
    frame = targets.SourceFrame(
        grants=(grant("owner", "read", owner, owner=True, restricted=True),),
        barriers=(
            global_barrier("category", "read", block, restricted=True),
            global_barrier("owner-barrier", "read", owner_block, restricted=True),
        ),
        waivers=(targets.Waiver(when=condition("read", waiver, approved=True), reference="lift"),),
        references={"lift": reference("barrier", waiver)},
    )
    assert waiver_targets.apply(frame, inventory) == (frame, [])


def test_preserves_an_existing_exclusion_of_the_source_barrier():
    source, frame = local_draft()
    inventory = reader.sentence_inventory(source)
    original = frame.references["lift"]
    conflicting = original.model_copy(
        update={"excludes": {"category": source_proof(original.sentence_ids[0])}}
    )
    frame = frame.model_copy(update={"references": frame.references | {"lift": conflicting}})
    assert waiver_targets.apply(frame, inventory) == (frame, [])
