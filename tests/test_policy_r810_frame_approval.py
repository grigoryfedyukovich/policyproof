import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_approval as approval
from bench.policy_disagreement import r810_frame_document as previous
from bench.policy_disagreement.witness import cedar_domain


def condition(action, sentence, **terms):
    return reader.Condition(action=action, sentence_ids=(sentence,), terms=terms)


def barrier(key, action, sentence, **terms):
    return targets.Barrier(
        key=key,
        when=condition(action, sentence, **terms),
        scope=reader.GlobalScope(kind="global", sentence_ids=(sentence,)),
    )


def vector(result):
    assert result["enumeration"]["status"] == "complete"
    (only,) = result["enumeration"]["alternatives"]
    return only


def suspension_frame():
    source = (
        "A suspended owner with approval may read unrestricted documents. "
        "An active nonowner member may edit restricted documents even without approval. "
        "Every grant is overridden when a suspended requester tries to edit."
    )
    read, edit, suspended = reader.sentence_inventory(source)
    return source, targets.SourceFrame(
        grants=(
            reader.Grant(
                key="owner",
                when=condition(
                    "read", read, owner=True, approved=True, restricted=False, suspended=True
                ),
            ),
            reader.Grant(
                key="member",
                when=condition(
                    "edit", edit, member=True, owner=False, restricted=True, suspended=False
                ),
            ),
        ),
        barriers=(barrier("suspension", "edit", suspended, suspended=True),),
        waivers=(
            targets.Waiver(
                reference="unapproved",
                when=condition(
                    "edit",
                    edit,
                    member=True,
                    owner=False,
                    restricted=True,
                    suspended=False,
                    approved=False,
                ),
            ),
        ),
        references={
            "unapproved": targets.TargetReference(
                kind="barrier",
                sentence_ids=(edit,),
                excludes={
                    "owner": targets.SourceReason(
                        sentence_ids=(edit,), reason="Refers to the editing grant."
                    )
                },
            )
        },
    )


def test_spurious_waiver_with_grant_exclusions_is_removed():
    source, original = suspension_frame()
    result, frame = approval.recover(source, original)
    assert result["before"] == "invalid_frame"
    assert frame == original.model_copy(update={"waivers": (), "references": {}})
    assert result["changes"][0]["removed_reference"] == "unapproved"

    def permitted(row):
        if row["edit"]:
            return row["member"] and not row["owner"] and row["restricted"] and not row["suspended"]
        return row["owner"] and row["restricted"] is False and row["suspended"] and row["approved"]

    assert vector(result) == "".join("1" if permitted(row) else "0" for row in cedar_domain().rows)


def test_genuine_clearance_and_independent_edit_denial_stay_in_force():
    source = (
        "Owners may edit restricted documents even without temporary approval. "
        "Restricted documents are blocked for editing. Owners may read documents. "
        "Restricted documents are blocked for reading. Temporary approval clears the restriction for reading only."
    )
    edit, edit_block, read, read_block, read_approval = reader.sentence_inventory(source)
    legitimate = targets.Waiver(
        reference="approval", when=condition("read", read_approval, approved=True)
    )
    legitimate_ref = targets.TargetReference(kind="barrier", sentence_ids=(read_approval,))
    frame = targets.SourceFrame(
        grants=(
            reader.Grant(key="edit", when=condition("edit", edit, owner=True, restricted=True)),
            reader.Grant(key="read", when=condition("read", read, owner=True)),
        ),
        barriers=(
            barrier("edit block", "edit", edit_block, restricted=True),
            barrier("read block", "read", read_block, restricted=True),
        ),
        waivers=(
            targets.Waiver(
                reference="unapproved",
                when=condition("edit", edit, owner=True, restricted=True, approved=False),
            ),
            legitimate,
        ),
        references={
            "unapproved": targets.TargetReference(kind="barrier", sentence_ids=(edit,)),
            "approval": legitimate_ref,
        },
    )
    (bad,) = targets.enumerate_readings(source, frame)["alternatives"]
    result, corrected = approval.recover(source, frame)
    good = vector(result)
    assert corrected == frame.model_copy(
        update={"waivers": (legitimate,), "references": {"approval": legitimate_ref}}
    )
    for i, row in enumerate(cedar_domain().rows):
        if row["edit"]:
            assert (bad[i] == "1") == (row["owner"] and row["restricted"] and not row["approved"])
            assert good[i] == "0"
        else:
            assert (bad[i] == good[i] == "1") == (
                row["owner"] and (not row["restricted"] or row["approved"])
            )
            assert good[i] == bad[i]


def test_possible_exception_to_an_explicit_approval_requirement_is_preserved():
    source = (
        "Editing restricted documents requires approval. "
        "Owners may edit restricted documents even without approval."
    )
    rule, grant = reader.sentence_inventory(source)
    frame = targets.SourceFrame(
        grants=(
            reader.Grant(key="owner", when=condition("edit", grant, owner=True, restricted=True)),
        ),
        barriers=(barrier("approval required", "edit", rule, restricted=True, approved=False),),
        waivers=(
            targets.Waiver(
                reference="exception",
                when=condition("edit", grant, owner=True, restricted=True, approved=False),
            ),
        ),
        references={"exception": targets.TargetReference(kind="barrier", sentence_ids=(grant,))},
    )
    assert targets.enumerate_readings(source, frame)["status"] == "complete"
    result, unchanged = approval.recover(source, frame)
    assert unchanged == frame
    assert result["enumeration"]["status"] == "source_conflict"


@pytest.mark.parametrize(
    "conflict", ["shared", "external_evidence", "missing_grant", "approval_required"]
)
def test_conflicting_evidence_keeps_the_previous_disposition(conflict):
    source, frame = suspension_frame()
    read, edit, _ = reader.sentence_inventory(source)
    match conflict:
        case "shared":
            frame = frame.model_copy(
                update={
                    "waivers": (
                        *frame.waivers,
                        targets.Waiver(
                            reference="unapproved",
                            when=condition("read", read, approved=True),
                        ),
                    )
                }
            )
        case "external_evidence":
            reference = frame.references["unapproved"].model_copy(
                update={
                    "single_target": targets.SourceReason(
                        sentence_ids=(edit, read), reason="Cites separate evidence."
                    ),
                }
            )
            frame = frame.model_copy(update={"references": {"unapproved": reference}})
        case "missing_grant":
            frame = frame.model_copy(update={"grants": frame.grants[:1]})
        case "approval_required":
            read_grant, edit_grant = frame.grants
            coupled = edit_grant.model_copy(
                update={
                    "when": edit_grant.when.model_copy(
                        update={
                            "terms": edit_grant.when.terms | {"approved": True},
                        }
                    )
                }
            )
            frame = frame.model_copy(update={"grants": (read_grant, coupled)})
    result = approval.recover(source, frame)
    assert result == previous.recover(source, frame)
    assert result[0]["enumeration"]["status"] == "source_conflict"
