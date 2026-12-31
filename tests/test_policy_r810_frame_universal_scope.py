import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_approval_prerequisite as prior
from bench.policy_disagreement import r810_frame_universal_scope as universal
from bench.policy_disagreement.witness import cedar_domain


def condition(action, sentence, **terms):
    return reader.Condition(action=action, terms=terms, sentence_ids=(sentence,))


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=condition(action, sentence, **terms))


def example(action, *, clearance=None, wording=None):
    other = "edit" if action == "read" else "read"
    action_name = {"read": "reading", "edit": "editing"}[action]
    sentence = (
        wording or f"When a requester is suspended, none of the {action_name} grants applies."
    )
    source = (
        f"Owners may {action} restricted documents. Members may read or edit unrestricted documents. "
        f"Active nonmember nonowners may {action} unrestricted documents. "
        f"Nonmember nonowners may {other} restricted documents. {sentence}"
    )
    if clearance == "unrelated":
        source += (
            f" Restricted documents are blocked for {other}ing. Approval clears that restriction."
        )
    if clearance == "suspension":
        source += f" Approval lifts the suspension restriction for {action_name}."
    owner, member, active, other_grant, suspension, *extra = reader.sentence_inventory(source)
    barriers = [
        targets.Barrier(
            key="suspension",
            when=condition(action, suspension, suspended=True),
            scope=targets.LocalScope(kind="reference", reference="scope"),
        )
    ]
    proof = targets.SourceReason(
        sentence_ids=(suspension,), reason="The clause names the action's grants."
    )
    refs = {
        "scope": targets.TargetReference(
            kind="grant", sentence_ids=(suspension,), excludes={targets.GLOBAL: proof}
        )
    }
    waivers = []
    if clearance:
        if clearance == "unrelated":
            block = extra[0]
            barriers.append(
                targets.Barrier(
                    key="document",
                    when=condition(other, block, restricted=True),
                    scope=reader.GlobalScope(kind="global", sentence_ids=(block,)),
                )
            )
        waivers.append(
            targets.Waiver(
                reference="clearance",
                when=condition(
                    other if clearance == "unrelated" else action, extra[-1], approved=True
                ),
            )
        )
        refs["clearance"] = targets.TargetReference(kind="barrier", sentence_ids=(extra[-1],))
    return source, targets.SourceFrame(
        grants=(
            grant("owner", action, owner, owner=True, restricted=True),
            grant("member", "any", member, member=True, restricted=False),
            grant(
                "active",
                action,
                active,
                owner=False,
                member=False,
                suspended=False,
                restricted=False,
            ),
            grant("other", other, other_grant, member=False, owner=False, restricted=True),
        ),
        barriers=tuple(barriers),
        waivers=tuple(waivers),
        references=refs,
    )


@pytest.mark.parametrize(
    ("action", "wording"),
    [
        ("read", None),
        ("edit", "None of the editing grants apply while the requester is suspended."),
    ],
)
def test_all_eligible_grants_including_mixed_action_are_bound(action, wording):
    source, frame = example(action, clearance="unrelated", wording=wording)
    before, _ = prior.recover(source, frame)
    assert len(before["enumeration"]["alternatives"]) == 3
    receipt, revised = universal.recover(source, frame)
    assert receipt["enumeration"]["status"] == "complete"
    assert receipt["changes"][0]["grants"] == ["member", "owner"]
    assert revised.grants == frame.grants
    assert revised.waivers == frame.waivers
    assert revised.references["clearance"] == frame.references["clearance"]
    assert revised.barriers[0] == frame.barriers[1]
    ((vector, result),) = receipt["enumeration"]["alternatives"].items()
    (row,) = result["readings"]
    assert row["bindings"]["clearance"] == ("document",)
    for profile, actual in zip(cedar_domain().rows, vector, strict=True):
        member, owner, restricted, suspended, edit, approved = (
            profile[key]
            for key in ("member", "owner", "restricted", "suspended", "edit", "approved")
        )
        if edit == (action == "edit"):
            expected = not suspended and (owner if restricted else member or not owner)
        else:
            expected = (not owner and not member and approved) if restricted else member
        assert (actual == "1") == expected


def test_citing_an_alternative_clause_does_not_infer_a_universal_target():
    source, frame = example(
        "read",
        wording="When a requester is suspended, none of the preceding reading grants applies.",
    )
    assert universal.recover(source, frame) == prior.recover(source, frame)


def test_existing_action_scoped_global_denial_preserves_the_same_total_condition():
    source, frame = example("read")
    (barrier,) = frame.barriers
    globally_scoped = frame.model_copy(
        update={
            "barriers": (
                barrier.model_copy(
                    update={
                        "scope": reader.GlobalScope(
                            kind="global", sentence_ids=barrier.when.sentence_ids
                        )
                    }
                ),
            ),
            "references": {},
        }
    )
    assert universal.recover(source, globally_scoped) == prior.recover(source, globally_scoped)


def test_potential_clearance_of_the_restricted_routes_requires_review():
    source, frame = example("read", clearance="suspension")
    receipt, unchanged = universal.recover(source, frame)
    assert unchanged == frame
    assert receipt["enumeration"]["status"] == "source_conflict"
    assert receipt["source_issues"][0]["status"] == "unresolved_scope_or_clearance"


def test_single_target_reply_without_any_whole_reading_is_withheld():
    source, frame = example("read")
    ref = frame.references["scope"]
    draft = frame.model_copy(
        update={
            "references": {
                "scope": ref.model_copy(
                    update={
                        "single_target": targets.SourceReason(
                            sentence_ids=ref.sentence_ids, reason="One target was submitted."
                        ),
                    }
                )
            }
        }
    )
    receipt, unchanged = universal.recover(source, draft)
    assert unchanged == draft
    assert receipt["enumeration"]["status"] == "source_conflict"
    assert receipt["source_issues"][0]["status"] == "missing_universal_binding"
