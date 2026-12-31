from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_source_quantified_groups as groups
from bench.policy_disagreement.witness import cedar_domain


def condition(action, sentence, **terms):
    return reader.Condition(action=action, terms=terms, sentence_ids=(sentence,))


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=condition(action, sentence, **terms))


def barrier(key, action, sentence, **terms):
    return targets.Barrier(
        key=key,
        when=condition(action, sentence, **terms),
        scope=targets.LocalScope(kind="reference", reference=f"scope/{key}"),
    )


def reference(sentence, kind="grant", *, single=False):
    reason = targets.SourceReason(sentence_ids=(sentence,), reason="The author asserts one target.")
    return targets.TargetReference(
        kind=kind, sentence_ids=(sentence,), single_target=reason if single else None
    )


def enumerated(source, frame):
    result = targets.enumerate_readings(source, frame)
    assert result["status"] == "complete"
    return result["alternatives"]


def test_preceding_group_leaves_later_grant_and_reading_waiver_intact():
    source = (
        "Owners may read documents. Nonowner members may edit documents. "
        "Both preceding grants do not cover restricted documents. "
        "Approval lifts the reading limit. Independently, owners may edit restricted documents."
    )
    inventory = reader.sentence_inventory(source)
    owner, member, blocker, clearing, later = inventory
    frame = targets.SourceFrame(
        grants=(
            grant("owner", "read", owner, owner=True),
            grant("member", "edit", member, owner=False, member=True),
            grant("later", "edit", later, owner=True, restricted=True),
        ),
        barriers=(
            barrier("reading", "read", blocker, restricted=True),
            barrier("editing", "edit", blocker, restricted=True),
        ),
        waivers=(
            targets.Waiver(when=condition("read", clearing, approved=True), reference="lift"),
        ),
        references={
            "scope/reading": reference(blocker),
            "scope/editing": reference(blocker),
            "lift": reference(clearing, "barrier"),
        },
    )
    assert len(enumerated(source, frame)) > 1
    revised, changes = groups.apply(frame, inventory)
    (change,) = changes
    assert change["operation"] == "bind_preceding_grant_group"
    assert change["sentence"] == blocker
    assert change["text"] == inventory[blocker]["text"]
    assert change["grant_keys"] == ["member", "owner"]
    assert revised.waivers == frame.waivers and revised.grants == frame.grants
    assert revised.references["lift"] == frame.references["lift"]
    ((vector, interpretation),) = enumerated(source, revised).items()
    reading = interpretation["readings"][0]
    assert reading["bindings"] == {
        "scope/editing": ("member",),
        "scope/reading": ("owner",),
        "lift": ("reading",),
    }
    for profile, result in zip(cedar_domain().rows, vector, strict=True):
        if profile["edit"]:
            expected = (
                profile["owner"]
                and profile["restricted"]
                or not profile["owner"]
                and profile["member"]
                and not profile["restricted"]
            )
        else:
            expected = profile["owner"] and (not profile["restricted"] or profile["approved"])
        assert (result == "1") == expected


def suspension_example(wording, *, clearance_action=None, mixed=False):
    source = (
        "Owners may read documents. Nonowners may read documents if they have approval. "
        "Members may edit documents. " + wording
    )
    if clearance_action:
        source += " Membership lifts the suspension restriction."
    inventory = reader.sentence_inventory(source)
    owner, nonowner, member, suspension, *clearing = inventory
    references = {"scope/suspension": reference(suspension, single=True)}
    waivers = ()
    if clearance_action:
        (clearance,) = clearing
        waivers = (
            targets.Waiver(
                when=condition(clearance_action, clearance, member=True), reference="clearance"
            ),
        )
        references["clearance"] = reference(clearance, "barrier")
    frame = targets.SourceFrame(
        grants=(
            grant("owner", "read", owner, owner=True),
            grant("nonowner", "any" if mixed else "read", nonowner, owner=False, approved=True),
            grant("editor", "edit", member, member=True),
        ),
        barriers=(barrier("suspension", "read", suspension, suspended=True),),
        waivers=waivers,
        references=references,
    )
    return source, inventory, frame


def test_universal_group_replaces_same_sentence_singleton_and_excludes_other_action():
    source, inventory, frame = suspension_example(
        "If a requester is suspended, both reading grants cannot be used, "
        "but the editing grant is unaffected."
    )
    assert len(enumerated(source, frame)) == 3
    revised, changes = groups.apply(frame, inventory)
    assert changes[0]["operation"] == "bind_all_named_grants"
    assert changes[0]["grant_keys"] == ["nonowner", "owner"]
    ((vector, interpretation),) = enumerated(source, revised).items()
    (reading,) = interpretation["readings"]
    assert set(reading["bindings"].values()) == {("owner",), ("nonowner",)}
    for profile, result in zip(cedar_domain().rows, vector, strict=True):
        if profile["edit"]:
            expected = profile["member"]
        else:
            expected = (profile["owner"] or profile["approved"]) and not profile["suspended"]
        assert (result == "1") == expected


def test_universal_group_can_include_a_grant_for_either_action():
    source, inventory, frame = suspension_example(
        "All reading routes become unavailable while the requester is suspended.", mixed=True
    )
    revised, _ = groups.apply(frame, inventory)
    ((vector, _),) = enumerated(source, revised).items()
    for profile, result in zip(cedar_domain().rows, vector, strict=True):
        if profile["edit"]:
            expected = profile["member"] or not profile["owner"] and profile["approved"]
        else:
            expected = (profile["owner"] or profile["approved"]) and not profile["suspended"]
        assert (result == "1") == expected


def test_ambiguous_group_keeps_each_singleton_but_excludes_global():
    source = (
        "Owners may edit unrestricted documents. Members who are not owners may edit "
        "unrestricted documents. Anyone may read documents. Suspension blocks exactly one "
        "of the two grants to edit an unrestricted document."
    )
    inventory = reader.sentence_inventory(source)
    owner, member, reader_id, suspension = inventory
    frame = targets.SourceFrame(
        grants=(
            grant("owner", "edit", owner, owner=True, restricted=False),
            grant("member", "edit", member, owner=False, member=True, restricted=False),
            grant("reader", "read", reader_id),
        ),
        barriers=(barrier("suspension", "edit", suspension, suspended=True, restricted=False),),
        waivers=(),
        references={"scope/suspension": reference(suspension)},
    )
    assert len(enumerated(source, frame)) == 3
    revised, changes = groups.apply(frame, inventory)
    assert changes[0]["operation"] == "bind_exactly_one_named_grant"
    alternatives = enumerated(source, revised)
    assert len(alternatives) == 2
    assert {
        item["bindings"]["scope/suspension"]
        for entry in alternatives.values()
        for item in entry["readings"]
    } == {("member",), ("owner",)}


def test_does_not_split_whole_group_if_waiver_can_target_it():
    _, inventory, frame = suspension_example(
        "Both reading permissions are unavailable when the requester is suspended.",
        clearance_action="read",
    )
    assert groups.apply(frame, inventory) == (frame, [])


def test_does_not_read_a_vague_group_as_exactly_one():
    _, inventory, frame = suspension_example(
        "At least one of the reading permissions is unavailable when the requester is suspended."
    )
    assert groups.apply(frame, inventory) == (frame, [])
