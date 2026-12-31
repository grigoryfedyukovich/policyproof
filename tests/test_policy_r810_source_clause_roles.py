import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_grounding as grounded
from bench.policy_disagreement import r810_frame_source_constraints as checker
from bench.policy_disagreement import r810_source_clause_roles as roles
from bench.policy_disagreement.witness import cedar_domain


def draft(action="edit", category="unrestricted", *, owner_grant=False):
    other = "read" if action == "edit" else "edit"
    other_category = "restricted" if category == "unrestricted" else "unrestricted"
    source = (
        f"Any member may {action} {category} documents. "
        f"A suspended nonmember owner may {other} {other_category} documents "
        "without regard to approval. "
        f"An {action} of a {category} document requires approval, with the sole exception "
        f"of a {action} requested by the owner. "
        f"Suspended members are prohibited from {action}ing {category} documents."
    )
    if owner_grant:
        source += f" Separately, active owners may {action} {category} documents."
    member, independent, requirement, denial, *later = reader.sentence_inventory(source)
    restricted = category == "restricted"

    def grant(key, anchor, grant_action, **terms):
        return reader.Grant(key=key, when=grounded.condition(grant_action, (anchor,), **terms))

    grants = [
        grant("member", member, action, member=True, restricted=restricted),
        grant(
            "other route",
            independent,
            other,
            suspended=True,
            member=False,
            owner=True,
            restricted=not restricted,
        ),
        grant("approval as grant", requirement, action, approved=True, restricted=restricted),
        grant("exception as grant", requirement, action, owner=True, restricted=restricted),
    ]
    if owner_grant:
        grants.append(
            grant(
                "source-backed owner",
                later[0],
                action,
                owner=True,
                suspended=False,
                restricted=restricted,
            )
        )
    barrier = targets.Barrier(
        key="suspension",
        when=grounded.condition(
            action, (denial,), suspended=True, member=True, restricted=restricted
        ),
        scope=reader.GlobalScope(kind="global", sentence_ids=(denial,)),
    )
    return source, targets.SourceFrame(
        grants=tuple(grants), barriers=(barrier,), waivers=(), references={}
    )


@pytest.mark.parametrize(
    ("action", "category", "owner_grant"),
    [("edit", "unrestricted", False), ("read", "restricted", False), ("edit", "restricted", True)],
)
def test_requires_eligibility_before_checking_approval_or_its_exception(
    action, category, owner_grant
):
    source, original = draft(action, category, owner_grant=owner_grant)
    receipt, frame = checker.recover(source, original, stages=("roles",))
    assert receipt["enumeration"]["status"] == "complete"
    detail = receipt["source_constraints"]["roles"]
    assert detail["check"]["status"] == "verified"
    assert frame.barriers[0] == original.barriers[0]
    assert tuple(row for row in original.grants if "as grant" not in row.key) == frame.grants
    assert {row["reason"] for row in detail["check"]["readings"][0]["withdrawn"]} == {
        "approval_required",
        "unsupported_grant",
    }
    (vector,) = receipt["enumeration"]["alternatives"]
    restricted = category == "restricted"
    for row, bit in zip(cedar_domain().rows, vector, strict=True):
        if row["edit"] == (action == "edit"):
            expected = (
                row["restricted"] == restricted
                and not row["suspended"]
                and (row["member"] or (owner_grant and row["owner"]))
                and (row["approved"] or row["owner"])
            )
        else:
            expected = (
                row["restricted"] != restricted
                and row["owner"]
                and row["suspended"]
                and not row["member"]
            )
        assert (bit == "1") == expected
    assert checker.recover(source, frame, stages=("roles",))[1] == frame


def test_existing_waiver_keeps_its_own_barrier():
    source, frame = draft()
    source += " A member-owner's suspension restriction is waived."
    suspension, waiver = list(reader.sentence_inventory(source))[-2:]
    original = frame.model_copy(
        update={
            "waivers": (
                targets.Waiver(
                    reference="existing",
                    when=grounded.condition(
                        "edit", (waiver,), suspended=True, member=True, owner=True
                    ),
                ),
            ),
            "references": {
                "existing": targets.TargetReference(kind="barrier", sentence_ids=(waiver,))
            },
        }
    )
    receipt, revised = checker.recover(source, original, stages=("roles",))
    assert receipt["source_constraints"]["roles"]["check"]["status"] == "verified"
    assert revised.waivers[0] == original.waivers[0]
    assert revised.barriers[0].when.sentence_ids == (suspension,)
    assert revised.barriers[1].key in revised.references["existing"].excludes
    assert revised.barriers[0].key in revised.references[revised.waivers[1].reference].excludes


def test_withholds_repair_when_source_contains_an_independent_approval_conflict():
    source, original = draft()
    source = source.replace(
        "Any member may edit unrestricted documents.",
        "Any member may edit unrestricted documents even without approval.",
    )
    receipt, frame = checker.recover(source, original, stages=("roles",))
    assert frame == original
    assert receipt["source_constraints"]["roles"]["check"]["status"] == "withheld"
    assert receipt["enumeration"]["status"] == "source_conflict"
    assert receipt["enumeration"]["alternatives"] == {}


def test_multiple_or_mixed_action_exception_clauses_do_not_get_guessed():
    assert roles.clause(
        "An edit of an unrestricted document requires approval unless the requester is an owner."
    ) == ("edit", False, {"owner": True})
    assert (
        roles.clause(
            "An edit of an unrestricted document requires approval, with the sole exception "
            "of a read requested by the owner."
        )
        is None
    )
    source, original = draft()
    source += " A read of a restricted document requires approval unless requested by the owner."
    assert roles.apply(original, reader.sentence_inventory(source)) == (original, [])
