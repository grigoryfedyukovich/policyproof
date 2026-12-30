import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_approval as approval
from bench.policy_disagreement import r810_frame_scope_preservation as scoped
from bench.policy_disagreement.witness import Domain, cedar_domain


def condition(action, sentence, **terms):
    return reader.Condition(action=action, sentence_ids=(sentence,), terms=terms)


def global_frame(waived, *, restricted=False, clearance_suffix="only", antecedent=None):
    action = {"read": "reading", "edit": "editing"}[waived]
    category = "restricted" if restricted else "unrestricted"
    source = (
        f"{antecedent or 'A suspended nonowner member has an editing grant.'} "
        "An active nonmember owner has a reading grant. "
        "Document restriction blocks both grants. "
        f"Temporary approval lifts the restriction for {action} {clearance_suffix}. "
        f"Separately, active member-owners can {waived} {category} documents."
    )
    editing, reading, denial, waiver, extra = reader.sentence_inventory(source)
    return source, targets.SourceFrame(
        grants=(
            reader.Grant(
                key="edit",
                when=condition("edit", editing, suspended=True, member=True, owner=False),
            ),
            reader.Grant(
                key="read",
                when=condition("read", reading, suspended=False, member=False, owner=True),
            ),
            reader.Grant(
                key="extra",
                when=condition(
                    waived, extra, suspended=False, member=True, owner=True, restricted=restricted
                ),
            ),
        ),
        barriers=(
            targets.Barrier(
                key="restriction",
                when=condition("any", denial, restricted=True),
                scope=reader.GlobalScope(kind="global", sentence_ids=(denial,)),
            ),
        ),
        waivers=(
            targets.Waiver(
                reference="restriction barrier", when=condition(waived, waiver, approved=True)
            ),
        ),
        references={
            "restriction barrier": targets.TargetReference(kind="barrier", sentence_ids=(waiver,))
        },
    )


@pytest.mark.parametrize("waived", ["read", "edit"])
def test_equivalent_plural_scope_is_localized_with_one_waived_action(waived):
    source, frame = global_frame(waived)
    ordinary, _ = approval.recover(source, frame)
    assert ordinary["enumeration"]["status"] == "source_conflict"
    receipt, localized = scoped.recover(source, frame)
    checked = receipt["enumeration"]
    assert checked["status"] == "complete"
    assert receipt["frame_sha256"] == ordinary["frame_sha256"]
    assert receipt["frame_sha256"] != receipt["recovered_sha256"]
    assert receipt["before"] == "complete"
    assert receipt["scope_preservation"] == {
        "status": "preserved",
        "smt": {"status": "equivalent"},
        "counterexample_profile": None,
        "profiles_checked": 64,
        "withdrawn_profiles": [],
        "added_profiles": [],
    }
    (expected,) = ordinary["enumeration"]["alternatives"]
    assert set(checked["alternatives"]) == {expected}
    (reading,) = checked["alternatives"][expected]["readings"]
    compiled_barriers = {row["when"]["action"]: row for row in reading["reading"]["barriers"]}
    assert set(compiled_barriers) == {"read", "edit"}
    for action, rule in compiled_barriers.items():
        assert rule["scope"]["grant_keys"] == [action]
        assert bool(rule["clearances"]) == (action == waived)
    assert localized.grants == frame.grants


def test_rewrite_that_admits_a_new_request_is_withheld_with_replayable_counterexample():
    source, frame = global_frame("read", restricted=True)
    receipt, kept = scoped.recover(source, frame)
    assert kept == frame
    assert receipt["enumeration"]["status"] == "source_conflict"
    proof = receipt["scope_preservation"]
    assert proof["status"] == "decision_changed"
    assert proof["withdrawn_profiles"] == []
    (index,) = proof["added_profiles"]
    assert proof["counterexample_profile"] == index
    assert proof["smt"] == {
        "status": "distinguished",
        "facts": {
            "suspended": False,
            "member": True,
            "owner": True,
            "restricted": True,
            "edit": False,
            "approved": False,
        },
        "predictions": [False, True],
    }
    assert cedar_domain().rows[index] == proof["smt"]["facts"]


@pytest.mark.parametrize(
    "changes",
    [
        {"clearance_suffix": "normally"},
        {"antecedent": "Suspended members who are not owners receive permission to edit."},
    ],
)
def test_without_exact_source_link_no_rewrite_is_attempted(changes):
    source, frame = global_frame("read", **changes)
    baseline = approval.recover(source, frame)
    assert baseline[0]["enumeration"]["status"] == "source_conflict"
    assert scoped.recover(source, frame) == baseline


def test_solver_unknown_does_not_release_a_frame(monkeypatch):
    def no_proof(self, original, alternative):
        return {"status": "unknown", "reason": "test deadline"}

    monkeypatch.setattr(Domain, "compare", no_proof)
    source, frame = global_frame("edit")
    result, kept = scoped.recover(source, frame)
    assert kept == frame
    assert result["enumeration"]["status"] == "source_conflict"
    assert result["scope_preservation"]["status"] == "unverified_rewrite"
