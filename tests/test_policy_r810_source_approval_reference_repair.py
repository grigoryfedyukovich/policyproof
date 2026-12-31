import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_grounding as grounded
from bench.policy_disagreement import r810_source_approval_reference_repair as repair
from bench.policy_disagreement.witness import cedar_domain


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=grounded.condition(action, (sentence,), **terms))


def block(key, action, sentence, **terms):
    return targets.Barrier(
        key=key,
        when=grounded.condition(action, (sentence,), **terms),
        scope=reader.GlobalScope(kind="global", sentence_ids=(sentence,)),
    )


def verify(source, submitted):
    proposed, changes = repair.apply(submitted, reader.sentence_inventory(source))
    (change,) = changes
    enumeration = targets.enumerate_readings(source, proposed)
    assert enumeration["status"] == "complete"
    assert sorted(enumeration["alternatives"]) == change["expected_classes"]
    assert repair.apply(proposed, reader.sentence_inventory(source)) == (proposed, [])
    return proposed, change, change["expected_classes"][0]


def prerequisite():
    source = (
        "Active members who are not owners may edit a restricted document. "
        "Suspended owners may edit an unrestricted document with approval. "
        "Owners may read restricted documents. "
        "The editing permission for nonowner members starts only once approval is granted."
    )
    edit, other, read, requirement = reader.sentence_inventory(source)
    ref = targets.TargetReference(
        kind="grant",
        sentence_ids=(requirement,),
        single_target=targets.SourceReason(
            sentence_ids=(requirement,), reason="The source names one grant."
        ),
    )
    frame = targets.SourceFrame(
        grants=(
            grant(
                "target", "edit", edit, owner=False, member=True, suspended=False, restricted=True
            ),
            grant(
                "other", "edit", other, owner=True, suspended=True, restricted=False, approved=True
            ),
            grant("read", "read", read, owner=True, restricted=True),
        ),
        barriers=(),
        waivers=(),
        references={"unattached grant alias": ref},
        unresolved={
            "not wired": f"{requirement} is an approval prerequisite. Does it modify {edit}?"
        },
    )
    return source, frame


def test_resolves_unused_typed_prerequisite_by_exact_grant():
    source, frame = prerequisite()
    revised, change, vector = verify(source, frame)
    assert not revised.references
    assert not revised.unresolved
    assert revised.grants[1:] == frame.grants[1:]
    assert change["removed_reference"] == "unattached grant alias"
    assert len(change["source_spans"]) == 2
    for row, vote in zip(cedar_domain().rows, vector, strict=True):
        allowed = (
            (
                row["member"]
                and not row["owner"]
                and not row["suspended"]
                and row["restricted"]
                and row["approved"]
                or row["owner"]
                and row["suspended"]
                and not row["restricted"]
                and row["approved"]
            )
            if row["edit"]
            else row["owner"] and row["restricted"]
        )
        assert (vote == "1") == allowed


def test_prerequisite_keeps_cross_clause_uncertainty():
    source, frame = prerequisite()
    required, other = (
        frame.references["unattached grant alias"].sentence_ids[0],
        (frame.grants[1].when.sentence_ids[0]),
    )
    frame = frame.model_copy(
        update={"unresolved": {"unsettled": f"{required} depends on how we interpret {other}."}}
    )
    assert repair.apply(frame, reader.sentence_inventory(source)) == (frame, [])


def test_prerequisite_keeps_an_unrelated_objection_on_the_same_clause():
    source, frame = prerequisite()
    (required,) = frame.references["unattached grant alias"].sentence_ids
    frame = frame.model_copy(
        update={"unresolved": {"unsettled": f"{required} does not resolve contractor eligibility."}}
    )
    assert repair.apply(frame, reader.sentence_inventory(source)) == (frame, [])


def waiver_draft(*, present=False, conflicting_scope=False):
    source = (
        "Owners may edit restricted documents. Nonmember owners may read unrestricted documents. "
        "Restricted edits require approval. The requirement is waived for member-owners. "
        "While suspended, owners cannot edit restricted documents even if the approval requirement is met or waived."
    )
    edit, read, requirement, exception, suspension = reader.sentence_inventory(source)
    deny = block("suspension", "edit", suspension, owner=True, suspended=True, restricted=True)
    gate = block("existing requirement", "edit", requirement, restricted=True, approved=False)
    frame = targets.SourceFrame(
        grants=(
            grant("target", "edit", edit, owner=True, restricted=True),
            grant("unrelated", "read", read, owner=True, member=False, restricted=False),
        ),
        barriers=(deny, gate) if present else (deny,),
        waivers=(
            targets.Waiver(
                reference="approval alias",
                when=grounded.condition(
                    "edit", (exception,), restricted=True, member=True, owner=True
                ),
            ),
        ),
        references={
            "approval alias": targets.TargetReference(
                kind="grant",
                sentence_ids=(requirement, suspension) if conflicting_scope else (requirement,),
            )
        },
        unresolved={"gate note": f"{requirement} is a requirement, but its target is unclear."},
    )
    return source, frame


@pytest.mark.parametrize("present", [True, False])
def test_reissues_clearance_for_only_the_named_gate(present):
    source, frame = waiver_draft(present=present)
    revised, change, vector = verify(source, frame)
    assert revised.grants == frame.grants
    assert revised.barriers[0] == frame.barriers[0]
    assert len(revised.barriers) == 2
    assert revised.references[change["clearance_reference"]].excludes.keys() == {"suspension"}
    assert [span["sentence"] for span in change["source_spans"]] == [
        revised.barriers[1].when.sentence_ids[0],
        revised.waivers[0].when.sentence_ids[0],
    ]
    for row, vote in zip(cedar_domain().rows, vector, strict=True):
        allowed = (
            (
                row["owner"]
                and row["restricted"]
                and not row["suspended"]
                and (row["member"] or row["approved"])
            )
            if row["edit"]
            else row["owner"] and not row["member"] and not row["restricted"]
        )
        assert (vote == "1") == allowed


def test_waiver_with_competing_anchor_stays_unavailable():
    source, frame = waiver_draft(conflicting_scope=True)
    assert repair.apply(frame, reader.sentence_inventory(source)) == (frame, [])


def test_waiver_keeps_an_unresolved_issue_other_than_the_referent():
    source, frame = waiver_draft()
    (required,) = frame.references["approval alias"].sentence_ids
    frame = frame.model_copy(
        update={"unresolved": {"unsettled": f"{required} does not define who may issue approval."}}
    )
    assert repair.apply(frame, reader.sentence_inventory(source)) == (frame, [])


def test_waiver_does_not_complete_an_inaccurately_scoped_independent_denial():
    source, frame = waiver_draft()
    (denial,) = frame.barriers
    narrowed = denial.model_copy(
        update={
            "when": denial.when.model_copy(update={"terms": denial.when.terms | {"member": True}})
        }
    )
    frame = frame.model_copy(update={"barriers": (narrowed,)})
    assert repair.apply(frame, reader.sentence_inventory(source)) == (frame, [])


def exception_draft(*, missing_activity, contradiction=False):
    role = "member-owners" if contradiction else "nonowner members"
    source = (
        "Suspended nonmember owners may edit restricted documents. "
        "Active owners may read unrestricted documents. "
        f"Restricted edits require approval. The requirement is waived for {role}. "
        "An active nonowner member may edit restricted documents even without approval."
    )
    owner, read, requirement, exception, independent = reader.sentence_inventory(source)
    independent_terms = {"member": True, "owner": False, "restricted": True}
    if not missing_activity:
        independent_terms |= {"suspended": False, "approved": False}
    related = (requirement, exception)
    explicit = block("gate", "edit", requirement, restricted=True, approved=False)
    unsupported = grant(
        "invented approval grant", "edit", requirement, restricted=True, approved=True
    )
    frame = targets.SourceFrame(
        grants=(
            grant(
                "owner", "edit", owner, owner=True, member=False, suspended=True, restricted=True
            ),
            grant("read", "read", read, owner=True, suspended=False, restricted=False),
            grant("active member", "edit", independent, **independent_terms),
            *(() if missing_activity else (unsupported,)),
        ),
        barriers=(explicit,) if missing_activity else (),
        waivers=(
            targets.Waiver(
                reference="incoming alias",
                when=grounded.condition("edit", (exception,), member=True, owner=contradiction),
            ),
        ),
        references={
            "incoming alias": targets.TargetReference(
                kind="barrier" if missing_activity else "grant",
                sentence_ids=related,
                single_target=targets.SourceReason(
                    sentence_ids=related, reason="The adjacent exception identifies a single gate."
                ),
            )
        },
    )
    return source, frame


@pytest.mark.parametrize("missing_activity", [True, False])
def test_approval_independent_grant_uses_full_source_eligibility(missing_activity):
    source, frame = exception_draft(missing_activity=missing_activity)
    revised, change, vector = verify(source, frame)
    assert len(revised.grants) == 3
    assert change["unsupported_grant"] == (None if missing_activity else "invented approval grant")
    (restored,) = change["restored_grants"]
    assert restored["key"] == "active member"
    for row, vote in zip(cedar_domain().rows, vector, strict=True):
        permitted = row["owner"] and not row["suspended"] and not row["restricted"]
        if row["edit"]:
            permitted = row["restricted"] and (
                row["owner"]
                and not row["member"]
                and row["suspended"]
                and row["approved"]
                or not row["owner"]
                and row["member"]
                and not row["suspended"]
            )
        assert (vote == "1") == permitted


def test_independent_approval_grant_outside_exception_retains_conflict():
    source, frame = exception_draft(missing_activity=True, contradiction=True)
    assert repair.apply(frame, reader.sentence_inventory(source)) == (frame, [])
