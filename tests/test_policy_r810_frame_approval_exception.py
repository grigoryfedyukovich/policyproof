import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_approval_exception as exception
from bench.policy_disagreement import r810_frame_separate_approval as prior
from bench.policy_disagreement.witness import cedar_domain


def condition(action, sentence, **terms):
    return reader.Condition(action=action, sentence_ids=(sentence,), terms=terms)


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=condition(action, sentence, **terms))


def global_barrier(key, action, sentence, **terms):
    return targets.Barrier(
        key=key,
        when=condition(action, sentence, **terms),
        scope=reader.GlobalScope(kind="global", sentence_ids=(sentence,)),
    )


def draft(action="edit", restricted=True, *, outside_exception=False):
    other = "read" if action == "edit" else "edit"
    category = "restricted" if restricted else "unrestricted"
    other_category = "unrestricted" if restricted else "restricted"
    role = "nonmember owner" if outside_exception else "member-owner"
    source = (
        f"Suspended nonowner members may {action} {category} documents. "
        f"Active owners may {other} {other_category} documents. "
        f"{category.capitalize()} {action}s require approval. The requirement is waived for member-owners. "
        f"An active {role} may {action} {category} documents even without approval."
    )
    member, owner, restriction, _, independent = reader.sentence_inventory(source)
    frame = targets.SourceFrame(
        grants=(
            grant(
                "member",
                action,
                member,
                member=True,
                owner=False,
                restricted=restricted,
                suspended=True,
            ),
            grant("owner", other, owner, owner=True, restricted=not restricted, suspended=False),
            grant(
                "independent",
                action,
                independent,
                member=not outside_exception,
                owner=True,
                restricted=restricted,
                suspended=False,
            ),
        ),
        barriers=(),
        waivers=(
            targets.Waiver(
                reference="mistaken", when=condition(action, restriction, restricted=restricted)
            ),
        ),
        references={"mistaken": targets.TargetReference(kind="grant", sentence_ids=(restriction,))},
    )
    return source, frame


@pytest.mark.parametrize(("action", "restricted"), [("edit", True), ("read", False)])
def test_constructs_the_requirement_and_exact_role_exception(action, restricted):
    source, frame = draft(action, restricted)
    before, _ = prior.recover(source, frame)
    assert before["enumeration"]["status"] == "invalid_frame"
    receipt, repaired = exception.recover(source, frame)
    assert receipt["before"] == "invalid_frame"
    assert receipt["enumeration"]["status"] == "complete"
    assert repaired.grants == frame.grants
    (barrier,), (waiver,) = repaired.barriers, repaired.waivers
    assert barrier.when.terms == {"restricted": restricted, "approved": False}
    assert waiver.when.terms == {"member": True, "owner": True}
    assert waiver.when.action == barrier.when.action == action
    assert list(repaired.references) == [waiver.reference]
    assert receipt["approval_exception_check"]["profiles_per_reading"] == 64
    (vector,) = receipt["enumeration"]["alternatives"]
    for row, bit in zip(cedar_domain().rows, vector, strict=True):
        if row["edit"] == (action == "edit"):
            expected = (
                row["restricted"] == restricted
                and row["member"]
                and (
                    row["owner"]
                    and not row["suspended"]
                    or not row["owner"]
                    and row["suspended"]
                    and row["approved"]
                )
            )
        else:
            expected = row["restricted"] != restricted and row["owner"] and not row["suspended"]
        assert (bit == "1") == expected
    assert exception.recover(source, repaired) == prior.recover(source, repaired)


def test_clearance_leaves_an_independent_denial_in_force():
    source, frame = draft()
    source += " Active member-owners are forbidden from editing restricted documents."
    block = list(reader.sentence_inventory(source))[-1]
    independent = global_barrier(
        "independent denial",
        "edit",
        block,
        owner=True,
        member=True,
        suspended=False,
        restricted=True,
    )
    frame = frame.model_copy(update={"barriers": (independent,)})
    receipt, repaired = exception.recover(source, frame)
    assert receipt["enumeration"]["status"] == "complete"
    assert repaired.barriers[0] == independent
    assert independent.key in repaired.references[repaired.waivers[0].reference].excludes
    (vector,) = receipt["enumeration"]["alternatives"]
    for row, bit in zip(cedar_domain().rows, vector, strict=True):
        if row["edit"] and row["member"] and row["owner"]:
            assert bit == "0"


def test_an_open_clearance_cannot_spill_into_the_new_requirement():
    source, frame = draft()
    source += " Suspension overrides every editing grant. The suspension restriction is waived for suspended members."
    block, true_waiver = list(reader.sentence_inventory(source))[-2:]
    frame = frame.model_copy(
        update={
            "barriers": (global_barrier("suspension", "edit", block, suspended=True),),
            "waivers": (
                *frame.waivers,
                targets.Waiver(
                    when=condition("edit", true_waiver, suspended=True, member=True),
                    reference="suspension clearance",
                ),
            ),
            "references": frame.references
            | {
                "suspension clearance": targets.TargetReference(
                    kind="barrier", sentence_ids=(true_waiver,)
                ),
            },
        }
    )
    receipt, unchanged = exception.recover(source, frame)
    assert unchanged == frame
    assert receipt["enumeration"]["status"] == "invalid_frame"
    assert receipt["approval_exception_attempt"] == {"status": "unexpected_clearance"}


def test_other_literal_approval_independence_requires_a_separate_scope_check():
    source, frame = draft(outside_exception=True)
    baseline = prior.recover(source, frame)
    assert baseline[0]["enumeration"]["status"] == "invalid_frame"
    assert exception.recover(source, frame) == baseline


@pytest.mark.parametrize(
    "source",
    [
        "Restricted edits require approval. Active owners may read unrestricted documents. The requirement is waived for member-owners.",
        "Restricted edits require approval. Unrestricted reads require approval. The requirement is waived for member-owners.",
        "Restricted edits require approval.\n\nThe requirement is waived for member-owners.",
    ],
)
def test_exception_requires_a_single_adjacent_requirement(source):
    assert exception.source_pair(reader.sentence_inventory(source)) is None
