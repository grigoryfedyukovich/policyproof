import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_literal_grant as prior
from bench.policy_disagreement import r810_frame_reference_recovery as references
from bench.policy_disagreement.witness import cedar_domain

SOURCE = (
    "A suspended nonowner member has a reading grant. An active nonmember owner has an editing grant. "
    "Restriction blocks both routes. Temporary approval lifts the restriction for editing only. "
    "Separately, suspended member-owners may edit restricted documents."
)


def condition(action, sentence, **terms):
    return reader.Condition(action=action, sentence_ids=(sentence,), terms=terms)


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=condition(action, sentence, **terms))


def frame_for(shape):
    read, edit, block, approval, separate = reader.sentence_inventory(SOURCE)
    refs = {
        "scope alias": targets.TargetReference(kind="grant", sentence_ids=(block,)),
        "waiver alias": targets.TargetReference(kind="barrier", sentence_ids=(approval,)),
    }
    if shape == "shared":
        refs = {"both roles": targets.TargetReference(kind="grant", sentence_ids=(block, approval))}
        scope = targets.LocalScope(kind="reference", reference="both roles")
        waiver_ref = "both roles"
    else:
        scope = reader.GlobalScope(kind="global", sentence_ids=(block,))
        waiver_ref = "unissued alias" if shape == "unissued_waiver" else "waiver alias"
    return targets.SourceFrame(
        grants=(
            grant("read", "read", read, suspended=True, member=True, owner=False),
            grant("edit", "edit", edit, suspended=False, member=False, owner=True),
            grant(
                "separate",
                "edit",
                separate,
                suspended=True,
                member=True,
                owner=True,
                restricted=True,
            ),
        ),
        barriers=(
            targets.Barrier(
                key="restriction", when=condition("any", block, restricted=True), scope=scope
            ),
        ),
        waivers=(
            targets.Waiver(reference=waiver_ref, when=condition("edit", approval, approved=True)),
        ),
        references=refs,
    )


@pytest.mark.parametrize(
    ("shape", "operations"),
    [
        ("unused_scope", ["attach_cited_plural_scope_reference"]),
        (
            "unissued_waiver",
            ["attach_cited_plural_scope_reference", "attach_cited_plural_clearance_reference"],
        ),
        ("shared", ["separate_plural_scope_and_clearance_references"]),
    ],
)
def test_cited_roles_recover_invalid_frame_without_changing_grants(shape, operations):
    frame = frame_for(shape)
    old, _ = prior.recover(SOURCE, frame)
    assert old["enumeration"]["status"] == "invalid_frame"
    receipt, repaired = references.recover(SOURCE, frame)
    assert receipt["before"] == "invalid_frame"
    assert receipt["enumeration"]["status"] == "complete"
    assert receipt["original_reference_error"] == old["enumeration"]["error"]
    assert [row["operation"] for row in receipt["changes"]] == [
        *operations,
        "bind_both_preceding_grants",
    ]
    assert repaired.grants == frame.grants
    ((vector, entry),) = receipt["enumeration"]["alternatives"].items()
    (row,) = entry["readings"]
    for barrier in row["reading"]["barriers"]:
        action = barrier["when"]["action"]
        assert barrier["scope"]["grant_keys"] == [action]
        assert bool(barrier["clearances"]) == (action == "edit")
    for facts, vote in zip(cedar_domain().rows, vector, strict=True):
        member, owner, suspended, restricted, approved = (
            facts[field] for field in ("member", "owner", "suspended", "restricted", "approved")
        )
        if facts["edit"]:
            expected = owner and (
                member
                and suspended
                and restricted
                or not member
                and not suspended
                and (not restricted or approved)
            )
        else:
            expected = member and not owner and suspended and not restricted
        assert (vote == "1") == expected


@pytest.mark.parametrize(
    "defect", ["two_waiver_aliases", "separate_evidence", "uncertain_source", "missing_qualifier"]
)
def test_inadequate_source_evidence_preserves_existing_hold(defect):
    frame = frame_for("unissued_waiver")
    _, _, block, approval, separate = reader.sentence_inventory(SOURCE)
    match defect:
        case "two_waiver_aliases":
            frame = frame.model_copy(
                update={
                    "references": frame.references
                    | {"other alias": frame.references["waiver alias"]}
                }
            )
        case "separate_evidence":
            scope_ref = frame.references["scope alias"].model_copy(
                update={
                    "single_target": targets.SourceReason(
                        sentence_ids=(block, separate),
                        reason="Uses another sentence to resolve the target.",
                    )
                }
            )
            frame = frame.model_copy(
                update={"references": frame.references | {"scope alias": scope_ref}}
            )
        case "uncertain_source":
            frame = frame.model_copy(
                update={"unresolved": {approval: "Who the clearance applies to is unclear."}}
            )
        case "missing_qualifier":
            frame = frame.model_copy(
                update={
                    "grants": (
                        *frame.grants[:2],
                        grant(
                            "separate", "edit", separate, suspended=True, member=True, owner=True
                        ),
                    )
                }
            )
    baseline = prior.recover(SOURCE, frame)
    assert baseline[0]["enumeration"]["status"] == "invalid_frame"
    assert references.recover(SOURCE, frame) == baseline


def test_unrelated_unused_reference_is_retained_and_blocks_admission():
    frame = frame_for("unused_scope")
    (separate,) = frame.grants[-1].when.sentence_ids
    frame = frame.model_copy(
        update={
            "references": frame.references
            | {
                "unused outside reference": targets.TargetReference(
                    kind="grant", sentence_ids=(separate,)
                )
            }
        }
    )
    receipt, retained = references.recover(SOURCE, frame)
    assert retained == frame
    assert receipt["enumeration"]["status"] == "invalid_frame"
    assert receipt["reference_repair_attempt"]["status"] == "invalid_frame"
