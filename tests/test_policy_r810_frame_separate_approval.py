import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_reference_recovery as prior
from bench.policy_disagreement import r810_frame_separate_approval as separate
from bench.policy_disagreement.witness import cedar_domain

GRANT = "An active owner who is not a member can edit an unrestricted document."
NOTE = "The editing permission for nonmember owners starts only once approval is granted."


def condition(action, sentence, **terms):
    return reader.Condition(action=action, sentence_ids=(sentence,), terms=terms)


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=condition(action, sentence, **terms))


def scope_barrier(key, action, sentence):
    return targets.Barrier(
        key=key,
        when=condition(action, sentence, restricted=True),
        scope=reader.GlobalScope(kind="global", sentence_ids=(sentence,)),
    )


def draft(mode, *, other="", broad=False):
    opening = "An active owner can edit an unrestricted document." if broad else GRANT
    source = (
        f"{opening} Suspended nonowner members may edit restricted documents. "
        f"Active members may read restricted documents. {other}{NOTE}"
    )
    owner, member, reader_id, *extra, gate = reader.sentence_inventory(source)
    owner_terms = {"owner": True, "suspended": False, "restricted": False}
    if not broad:
        owner_terms["member"] = False
    grants = (
        grant("owner", "edit", owner, **owner_terms),
        grant("member", "edit", member, owner=False, member=True, suspended=True, restricted=True),
        grant("read", "read", reader_id, member=True, suspended=False, restricted=True),
        *(
            grant("other owner", "edit", key, owner=True, member=False, restricted=True)
            for key in extra
        ),
    )
    waivers, refs, unresolved = (), {}, {}
    if mode == "alias":
        unresolved = {"approval_for_owner_edit": f"The separate clause may be a waiver. ({gate})"}
    elif mode == "waiver":
        waivers = (
            targets.Waiver(
                reference="approval",
                when=condition("edit", gate, member=False, owner=True, approved=True),
            ),
        )
        refs = {"approval": targets.TargetReference(kind="grant", sentence_ids=(gate,))}
    return source, targets.SourceFrame(
        grants=grants,
        barriers=(),
        waivers=waivers,
        references=refs,
        unresolved=unresolved,
    )


@pytest.mark.parametrize(
    ("mode", "status"),
    [("alias", "invalid_frame"), ("waiver", "invalid_frame"), ("unrepresented", "incomplete")],
)
def test_recovers_separate_approval_clause(mode, status):
    source, frame = draft(mode)
    result, repaired = separate.recover(source, frame)
    assert result["before"] == status
    assert result["enumeration"]["status"] == "complete"
    (operation,) = result["changes"]
    assert operation["operation"] == "bind_separate_approval_prerequisite"
    assert operation["resolved_aliases"] == list(frame.unresolved)
    assert operation["removed_reference"] == ("approval" if mode == "waiver" else None)
    assert repaired.grants[0].when.terms == frame.grants[0].when.terms | {"approved": True}
    assert repaired.grants[0].when.sentence_ids == (
        *frame.grants[0].when.sentence_ids,
        operation["sentence"],
    )
    assert repaired.grants[1:] == frame.grants[1:]
    assert not repaired.waivers and not repaired.references and not repaired.unresolved
    (vector,) = result["enumeration"]["alternatives"]
    for facts, vote in zip(cedar_domain().rows, vector, strict=True):
        member, owner, suspended, restricted, approved = (
            facts[field] for field in ("member", "owner", "suspended", "restricted", "approved")
        )
        if facts["edit"]:
            permits = owner and not member and not suspended and not restricted and approved
            permits |= member and not owner and suspended and restricted
        else:
            permits = member and not suspended and restricted
        assert (vote == "1") == permits


def test_preserves_independent_denial_and_genuine_clearance():
    source = (
        "Nonmember owners may edit restricted documents. Nonowner members may read restricted documents. "
        "Restricted documents are blocked for editing. Restricted documents are blocked for reading. "
        "The editing permission for nonmember owners requires approval. "
        "Temporary approval clears the reading restriction."
    )
    edit, read, edit_block, read_block, gate, true_clearance = reader.sentence_inventory(source)
    genuine = targets.Waiver(
        reference="read clearance", when=condition("read", true_clearance, approved=True)
    )
    frame = targets.SourceFrame(
        grants=(
            grant("owner", "edit", edit, owner=True, member=False, restricted=True),
            grant("member", "read", read, owner=False, member=True, restricted=True),
        ),
        barriers=(
            scope_barrier("edit block", "edit", edit_block),
            scope_barrier("read block", "read", read_block),
        ),
        waivers=(
            targets.Waiver(reference="bad", when=condition("edit", gate, approved=True)),
            genuine,
        ),
        references={
            "bad": targets.TargetReference(kind="barrier", sentence_ids=(gate,)),
            "read clearance": targets.TargetReference(
                kind="barrier", sentence_ids=(true_clearance,)
            ),
        },
    )
    initial = targets.enumerate_readings(source, frame)
    assert initial["status"] == "complete"
    (old,) = initial["alternatives"]
    result, repaired = separate.recover(source, frame)
    assert result["separate_approval_check"] == {"status": "non_expanding", "added_profiles": []}
    assert repaired.waivers == (genuine,)
    assert repaired.barriers == frame.barriers
    assert repaired.references == {"read clearance": frame.references["read clearance"]}
    (new,) = result["enumeration"]["alternatives"]
    for facts, before, after in zip(cedar_domain().rows, old, new, strict=True):
        if facts["edit"]:
            assert after == "0"
        else:
            assert after == before
            assert (after == "1") == (
                facts["member"] and not facts["owner"] and facts["restricted"] and facts["approved"]
            )


@pytest.mark.parametrize("restriction", ["competing_grant", "subgroup", "mixed_evidence"])
def test_uncertain_scope_preserves_the_previous_disposition(restriction):
    source, frame = draft(
        "waiver",
        broad=restriction == "subgroup",
        other="Nonmember owners may edit restricted documents. "
        if restriction == "competing_grant"
        else "",
    )
    if restriction == "mixed_evidence":
        gate = frame.waivers[0].when.sentence_ids[0]
        read = frame.grants[-1].when.sentence_ids[0]
        reference = frame.references["approval"].model_copy(
            update={
                "single_target": targets.SourceReason(
                    sentence_ids=(gate, read), reason="Separate cited evidence applies."
                )
            }
        )
        frame = frame.model_copy(update={"references": {"approval": reference}})
    previous = prior.recover(source, frame)
    assert previous[0]["enumeration"]["status"] == "invalid_frame"
    assert separate.recover(source, frame) == previous


def test_unrelated_source_uncertainty_stays_in_the_frame():
    source, frame = draft("alias")
    source += " Visitors may qualify under conditions to be clarified."
    visitor = list(reader.sentence_inventory(source))[-1]
    frame = frame.model_copy(
        update={"unresolved": frame.unresolved | {visitor: "The visitor process is unresolved."}}
    )
    result, kept = separate.recover(source, frame)
    assert kept == frame
    assert result["enumeration"]["status"] == "invalid_frame"
    assert result["separate_approval_attempt"]["status"] == "incomplete"
