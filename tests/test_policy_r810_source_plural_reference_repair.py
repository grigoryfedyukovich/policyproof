import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_grounding as grounded
from bench.policy_disagreement import r810_source_plural_reference_repair as repair
from bench.policy_disagreement.witness import cedar_domain

LITERAL = (
    "An active nonmember owner has a reading grant. "
    "A suspended member has an editing grant. "
    "Restriction blocks both routes. "
    "Temporary approval lifts the restriction for reading only. "
    "Active member-owners may separately read restricted documents."
)
PARAPHRASE = (
    "An owner who is not a member can edit documents of either category while suspended. "
    "Membership permits a requester who is not an owner to read documents of either category while active. "
    "Both preceding grants each exclude unrestricted documents. "
    "Temporary approval lifts that category limit from the preceding editing route only. "
    "An active person who is both an owner and a member may also read an unrestricted document via an independent route."
)


def example(source, *, shared):
    inventory = reader.sentence_inventory(source)
    first, second, restriction, clearance, independent = inventory
    grant_action, other = ("read", "edit") if shared else ("edit", "read")
    grants = (
        reader.Grant(
            key="first",
            when=grounded.condition(
                grant_action, (first,), member=False, owner=True, suspended=not shared
            ),
        ),
        reader.Grant(
            key="second",
            when=grounded.condition(
                other,
                (second,),
                **(
                    {"member": True, "suspended": True}
                    if shared
                    else {"member": True, "owner": False, "suspended": False}
                ),
            ),
        ),
        reader.Grant(
            key="independent",
            when=grounded.condition(
                "read", (independent,), restricted=shared, member=True, owner=True, suspended=False
            ),
        ),
    )
    denial = targets.Barrier(
        key="category",
        when=grounded.condition("any", (restriction,), restricted=shared),
        scope=targets.LocalScope(kind="reference", reference="scope"),
    )
    waiver = targets.Waiver(
        when=grounded.condition(grant_action, (clearance,), approved=True),
        reference="scope" if shared else denial.key,
    )
    cardinality = targets.SourceReason(
        sentence_ids=(restriction,), reason="One grant was selected."
    )
    references = {
        "scope": targets.TargetReference(
            kind="grant",
            sentence_ids=(restriction, clearance) if shared else (restriction,),
            single_target=cardinality,
            excludes={targets.GLOBAL: cardinality},
        )
    }
    barriers = (denial,)
    if not shared:
        barriers += (
            targets.Barrier(
                key="misread_waiver",
                when=waiver.when,
                scope=targets.LocalScope(kind="reference", reference="first"),
            ),
        )
        references["first"] = targets.TargetReference(kind="grant", sentence_ids=(clearance,))
    return inventory, targets.SourceFrame(
        grants=grants, barriers=barriers, waivers=(waiver,), references=references
    )


@pytest.mark.parametrize(("source", "shared"), [(LITERAL, True), (PARAPHRASE, False)])
def test_repairs_scope_and_clearance_only_on_their_proved_sources(source, shared):
    inventory, frame = example(source, shared=shared)
    assert (
        grounded.frame_status(source, frame, targets.MAX_ASSIGNMENTS)["status"] == "invalid_frame"
    )
    revised, changes = repair.apply(frame, inventory)
    (change,) = changes
    assert change["operation"] == "repair_plural_scope_and_clearance_namespaces"
    assert revised.grants == frame.grants and len(revised.barriers) == 2
    assert revised.waivers[0].when == frame.waivers[0].when
    result = targets.enumerate_readings(source, revised)
    assert result["status"] == "complete"
    assert list(result["alternatives"]) == change["expected_classes"]
    (vector,) = change["expected_classes"]
    for profile, bit in zip(cedar_domain().rows, vector, strict=True):
        category = profile["restricted"] == shared
        editor = profile["edit"]
        member, owner = profile["member"], profile["owner"]
        suspended, approved = profile["suspended"], profile["approved"]
        independent = not editor and category and member and owner and not suspended
        if shared:
            first = not editor and owner and not member and not suspended
            second = editor and member and suspended
        else:
            first = editor and owner and not member and suspended
            second = not editor and member and not owner and not suspended
        expected = (
            independent or (first and (not category or approved)) or (second and not category)
        )
        assert (bit == "1") == expected


def test_does_not_choose_a_binding_for_an_ambiguous_waiver():
    inventory, frame = example(LITERAL.replace("for reading only", "for either grant"), shared=True)
    assert repair.apply(frame, inventory) == (frame, [])


def test_refuses_to_retype_an_unissued_alias_without_a_matching_barrier_identity():
    inventory, frame = example(PARAPHRASE, shared=False)
    waiver = frame.waivers[0].model_copy(update={"reference": "unknown"})
    ambiguous = frame.model_copy(update={"waivers": (waiver,)})
    assert repair.apply(ambiguous, inventory) == (ambiguous, [])


def test_preserves_a_different_prohibition_under_the_clearance_anchor():
    inventory, frame = example(PARAPHRASE, shared=False)
    barrier, duplicate = frame.barriers
    condition = duplicate.when.model_copy(update={"terms": {"approved": True, "owner": True}})
    revised = frame.model_copy(
        update={"barriers": (barrier, duplicate.model_copy(update={"when": condition}))}
    )
    assert repair.apply(revised, inventory) == (revised, [])


def test_refuses_an_unverified_grant_qualifier():
    inventory, frame = example(PARAPHRASE, shared=False)
    first, *other = frame.grants
    widened = first.model_copy(
        update={"when": first.when.model_copy(update={"terms": {"owner": True, "suspended": True}})}
    )
    revised = frame.model_copy(update={"grants": (widened, *other)})
    assert repair.apply(revised, inventory) == (revised, [])


def test_preserves_independently_anchored_exclusions():
    inventory, frame = example(LITERAL, shared=True)
    reference = frame.references["scope"]
    reason = targets.SourceReason(
        sentence_ids=(next(iter(inventory)),), reason="Separate evidence excludes a grant."
    )
    revised = frame.model_copy(
        update={
            "references": {
                "scope": reference.model_copy(
                    update={"excludes": reference.excludes | {"first": reason}}
                )
            }
        }
    )
    assert repair.apply(revised, inventory) == (revised, [])
