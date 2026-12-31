import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as targets
from bench.policy_disagreement import r810_frame_approval_exception as prior
from bench.policy_disagreement import r810_frame_plural_uncertainty as uncertainty
from bench.policy_disagreement.witness import cedar_domain

WAIVER = "Approval clears the restriction for reading only."
INDEPENDENT = "Active member-owners may independently edit restricted documents."


def condition(action, sentence, **terms):
    return reader.Condition(action=action, sentence_ids=(sentence,), terms=terms)


def grant(key, action, sentence, **terms):
    return reader.Grant(key=key, when=condition(action, sentence, **terms))


def draft(mode, waiver_text=WAIVER):
    source = (
        "A suspended nonmember owner has an editing grant. An active nonowner member has a reading grant. "
        f"Document restriction blocks both routes. {waiver_text} {INDEPENDENT}"
    )
    edit, read, restriction, approval, later = reader.sentence_inventory(source)
    scope_ref = targets.TargetReference(kind="grant", sentence_ids=(restriction,))
    waiver_ref = targets.TargetReference(kind="barrier", sentence_ids=(approval,))
    terms = {"member": True, "owner": True, "suspended": False}
    if mode == "approval":
        terms["restricted"] = True
        scope = reader.GlobalScope(kind="global", sentence_ids=(restriction,))
        unresolved = {
            approval: f"The sentence specifies that {waiver_text[:-1]}, but does not state who is approved or otherwise define the applicability of approval."
        }
    else:
        scope = targets.LocalScope(kind="reference", reference="both routes")
        waiver_ref = waiver_ref.model_copy(
            update={
                "excludes": {
                    "both routes": targets.SourceReason(
                        sentence_ids=(approval,),
                        reason="The clearance names one action in the plural restriction.",
                    )
                }
            }
        )
        unresolved = {
            "separate editing": f"The source says {INDEPENDENT[:-1]} but does not specify whether this creates a grant, overrides the restriction, or both."
        }
    return source, targets.SourceFrame(
        grants=(
            grant("edit", "edit", edit, suspended=True, member=False, owner=True),
            grant("read", "read", read, suspended=False, member=True, owner=False),
            grant("separate", "edit", later, **terms),
        ),
        barriers=(
            targets.Barrier(
                key="restriction", when=condition("any", restriction, restricted=True), scope=scope
            ),
        ),
        waivers=(
            targets.Waiver(reference="clearance", when=condition("read", approval, approved=True)),
        ),
        references={"both routes": scope_ref, "clearance": waiver_ref},
        unresolved=unresolved,
    )


@pytest.mark.parametrize("mode", ["grant", "approval"])
def test_recovers_exact_local_clearance_and_independent_edits(mode):
    source, initial = draft(mode)
    before, _ = prior.recover(source, initial)
    assert before["enumeration"]["status"] == "invalid_frame"
    receipt, frame = uncertainty.recover(source, initial)
    assert receipt["before"] == "invalid_frame"
    assert receipt["enumeration"]["status"] == "complete"
    assert receipt["plural_uncertainty_check"] == {
        "status": "verified",
        "profiles": 64,
        "independent_permissions_lost_if_global": [58, 59],
    }
    assert not frame.unresolved
    assert frame.grants[:2] == initial.grants[:2]
    assert frame.grants[2].when.terms == {
        "member": True,
        "owner": True,
        "suspended": False,
        "restricted": True,
    }
    operations = [item["operation"] for item in receipt["changes"]]
    if mode == "grant":
        assert operations == [
            "resolve_later_independent_grant_role",
            "remove_scope_alias_from_clearance_exclusions",
            "restore_independent_grant_document_category",
            "bind_both_preceding_grants",
        ]
    else:
        assert operations == [
            "resolve_clearance_request_approval",
            "attach_cited_plural_scope_reference",
            "bind_both_preceding_grants",
        ]
        assert receipt["changes"][0]["approved_meaning"] == "the request has temporary approval"
    ((vector, result),) = receipt["enumeration"]["alternatives"].items()
    (row,) = result["readings"]
    for rule in row["reading"]["barriers"]:
        action = rule["when"]["action"]
        assert rule["scope"]["grant_keys"] == [action]
        assert bool(rule["clearances"]) == (action == "read")
    for facts, vote in zip(cedar_domain().rows, vector, strict=True):
        member, owner, suspended, restricted, approved = (
            facts[key] for key in ("member", "owner", "suspended", "restricted", "approved")
        )
        if facts["edit"]:
            expected = owner and (
                member
                and not suspended
                and restricted
                or not member
                and suspended
                and not restricted
            )
        else:
            expected = member and not owner and not suspended and (not restricted or approved)
        assert (vote == "1") == expected


@pytest.mark.parametrize(
    "defect",
    [
        "different_doubt",
        "extra_approval_term",
        "wrong_document",
        "competing_alias",
        "excluded_antecedent",
    ],
)
def test_insufficient_scope_evidence_preserves_the_prior_outcome(defect):
    source, frame = draft(
        "approval" if defect in {"extra_approval_term", "competing_alias"} else "grant"
    )
    _, _, restriction, approval, later = reader.sentence_inventory(source)
    match defect:
        case "different_doubt":
            frame = frame.model_copy(
                update={
                    "unresolved": {
                        "separate editing": f"The source says {INDEPENDENT[:-1]} but leaves the ownership requirement unclear."
                    }
                }
            )
        case "extra_approval_term":
            frame = frame.model_copy(
                update={
                    "waivers": (
                        targets.Waiver(
                            reference="clearance",
                            when=condition("read", approval, approved=True, owner=True),
                        ),
                    )
                }
            )
        case "wrong_document":
            frame = frame.model_copy(
                update={
                    "grants": (
                        *frame.grants[:2],
                        grant(
                            "separate",
                            "edit",
                            later,
                            owner=True,
                            member=True,
                            suspended=False,
                            restricted=False,
                        ),
                    )
                }
            )
        case "competing_alias":
            frame = frame.model_copy(
                update={
                    "references": frame.references
                    | {"competing scope": frame.references["both routes"]}
                }
            )
        case "excluded_antecedent":
            ref = frame.references["both routes"].model_copy(
                update={
                    "excludes": {
                        "read": targets.SourceReason(
                            sentence_ids=(restriction,),
                            reason="The submitted scope excludes reading.",
                        )
                    }
                }
            )
            frame = frame.model_copy(update={"references": frame.references | {"both routes": ref}})
    baseline = prior.recover(source, frame)
    assert baseline[0]["enumeration"]["status"] == "invalid_frame"
    assert uncertainty.recover(source, frame) == baseline


def test_separate_ownership_qualification_is_retained_as_unresolved():
    source, frame = draft(
        "approval",
        "Approval clears the restriction for reading only if the member owns the document.",
    )
    assert uncertainty.recover(source, frame) == prior.recover(source, frame)
