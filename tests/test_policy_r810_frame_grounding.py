from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_grounding as grounding
from bench.policy_disagreement.witness import cedar_domain


def condition(action, sentence, **terms):
    return {"action": action, "sentence_ids": [sentence], "terms": terms}


def grant(key, action, sentence, **terms):
    return {"key": key, "when": condition(action, sentence, **terms)}


def barrier(key, action, sentence, **terms):
    return {
        "key": key,
        "when": condition(action, sentence, **terms),
        "scope": {"kind": "global", "sentence_ids": [sentence]},
    }


def check(source, configuration):
    frame = targets.SourceFrame.model_validate(configuration)
    return grounding.recover(source, frame)


def test_literal_suspension_recovers_both_eligible_targets():
    source = (
        "Members may edit restricted documents. "
        "Owners may edit restricted documents. "
        "The grant for changing restricted documents cannot be used during suspension."
    )
    first, second, restriction = reader.sentence_inventory(source)
    before = {
        "grants": [
            grant("member", "edit", first, member=True, restricted=True),
            grant("owner", "edit", second, owner=True, restricted=True),
        ],
        "barriers": [],
        "waivers": [],
        "references": {},
        "unresolved": {restriction: "The target is unclear."},
    }
    result, recovered = check(source, before)
    assert result["before"] == "incomplete"
    assert len(result["enumeration"]["alternatives"]) == 2
    assert not recovered.unresolved
    alternative, original = grounding.recover(source, recovered)
    assert alternative["before"] == "complete" and not alternative["changes"]
    assert original == recovered


def test_unrecognized_suspension_remains_held():
    source = (
        "Members may edit restricted documents. Some editing right is paused during suspension."
    )
    first, restriction = reader.sentence_inventory(source)
    result, _ = check(
        source,
        {
            "grants": [grant("member", "edit", first, member=True, restricted=True)],
            "barriers": [],
            "waivers": [],
            "references": {},
            "unresolved": {restriction: "ambiguous"},
        },
    )
    assert result["enumeration"]["status"] == "incomplete"
    assert not result["changes"]


def test_approval_note_cannot_lift_suspension_or_an_existing_approval_requirement():
    source = (
        "Members may read unrestricted documents. Reading does not require approval. "
        "Suspension blocks every grant."
    )
    permission, note, suspension = reader.sentence_inventory(source)
    frame = {
        "grants": [grant("member", "read", permission, member=True, restricted=False)],
        "barriers": [barrier("suspension", "any", suspension, suspended=True)],
        "waivers": [{"when": condition("read", note), "reference": "member"}],
        "references": {"member": {"kind": "grant", "sentence_ids": [note]}},
    }
    result, prepared = check(source, frame)
    assert result["enumeration"]["status"] == "complete"
    assert not prepared.waivers
    (vector,) = result["enumeration"]["alternatives"]
    domain = cedar_domain()
    assert all(
        not row["suspended"] for row, value in zip(domain.rows, vector, strict=True) if value == "1"
    )
    frame["grants"][0]["when"]["terms"]["approved"] = True
    result, _ = check(source, frame)
    assert result["enumeration"]["status"] == "invalid_frame"


def test_document_clearance_preserves_every_independent_eligibility_condition():
    source = (
        "An active member may read an unrestricted document. "
        "Temporary approval clears the reading restriction only if the member owns that document. "
        "Nonmember owners may edit restricted documents."
    )
    first, waiver, last = reader.sentence_inventory(source)
    value, _ = check(
        source,
        {
            "grants": [
                grant("read", "read", first, member=True, suspended=False, restricted=False),
                grant("edit", "edit", last, member=False, owner=True, restricted=True),
            ],
            "barriers": [barrier("document", "read", waiver, restricted=True)],
            "waivers": [
                {
                    "when": condition("read", waiver, approved=True, owner=True),
                    "reference": "read_ref",
                }
            ],
            "references": {"read_ref": {"kind": "grant", "sentence_ids": [waiver]}},
        },
    )
    assert value["enumeration"]["status"] == "complete"
    (vector,) = value["enumeration"]["alternatives"]
    for row, decision in zip(cedar_domain().rows, vector, strict=True):
        read = (
            row["member"]
            and not row["suspended"]
            and (not row["restricted"] or (row["approved"] and row["owner"]))
        )
        edit = not row["member"] and row["owner"] and row["restricted"]
        assert (decision == "1") == (edit if row["edit"] else read)


def test_mistyped_waiver_reference_does_not_select_the_first_barrier():
    source = (
        "Members may edit documents. Suspension blocks every editing grant. "
        "Restriction blocks all editing grants. Approval lifts the editing prohibition."
    )
    permission, suspension, restriction, approval = reader.sentence_inventory(source)
    value, _ = check(
        source,
        {
            "grants": [grant("member", "edit", permission, member=True)],
            "barriers": [
                barrier("suspended", "edit", suspension, suspended=True),
                barrier("restricted", "edit", restriction, restricted=True),
            ],
            "waivers": [
                {"when": condition("edit", approval, approved=True), "reference": "suspended"}
            ],
            "references": {},
        },
    )
    assert value["enumeration"]["status"] == "complete"
    assert len(value["enumeration"]["alternatives"]) == 3
