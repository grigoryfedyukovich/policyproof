"""Finite certificates for directly scoped, vacuous restrictions."""

import json

import pytest
from test_policy_r816_waiver_review import exact_case, reviewed

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as legacy
from bench.policy_disagreement import r812_frame_inline as prior
from bench.policy_disagreement import r812_frame_inline_targets as inline
from bench.policy_disagreement import r816_waiver_review as waiver_review
from bench.policy_disagreement import r823_vacuous_scope_review as vacuous_review
from bench.policy_disagreement.study import digest, stable


def disjoint_case(*, multiple_grants=False):
    source, raw, issued = exact_case(multiple_grants=multiple_grants)
    # The grant requires owner=true; the local restriction applies only when
    # owner=false, so its exact grant targets have no covered profiles.
    envelope = json.loads(raw)
    barrier = envelope["response"]["frame"]["barriers"][0]
    barrier["when"]["terms"].update({"owner": False})

    return source, stable(envelope), issued


def vacuous_plus_invalid_case(*, ambiguous=False):
    source = (
        "Owners may read any record. Reading a restricted record is prohibited. "
        "Reading a suspended record is prohibited. An editor may clear the restriction."
    )
    owner, restricted, suspended, waiver_sentence = reader.sentence_inventory(source)
    grant = inline.InlineGrant(
        when=reader.Condition(action="read", terms={"owner": True}, sentence_ids=(owner,))
    )
    barriers = (
        inline.InlineBarrier(
            when=reader.Condition(
                action="read",
                terms={"owner": False, "approved": False},
                sentence_ids=(restricted,),
            ),
            scope=inline.LocalScope(
                target=inline.RuleTarget(
                    rules=(prior.RuleLocator(sentence_id=owner),),
                    evidence=legacy.SourceReason(
                        sentence_ids=(restricted,), reason="The restriction applies to this grant."
                    ),
                )
            ),
        ),
        inline.InlineBarrier(
            when=reader.Condition(
                action="read",
                terms={"suspended": True, "approved": False},
                sentence_ids=(suspended,),
            ),
            scope=inline.LocalScope(
                target=inline.RuleTarget(
                    rules=(prior.RuleLocator(sentence_id=owner),),
                    evidence=legacy.SourceReason(
                        sentence_ids=(suspended,), reason="The restriction applies to this grant."
                    ),
                )
            ),
        ),
    )
    if ambiguous:
        waiver_target = inline.OneOfTargets(
            rules=(
                prior.RuleLocator(sentence_id=restricted),
                prior.RuleLocator(sentence_id=suspended),
            ),
            evidence=legacy.SourceReason(
                sentence_ids=(waiver_sentence,), reason="The text leaves the target open."
            ),
        )
    else:
        waiver_target = inline.RuleTarget(
            rules=(prior.RuleLocator(sentence_id=suspended),),
            evidence=legacy.SourceReason(
                sentence_ids=(waiver_sentence,), reason="The text describes an edit."
            ),
        )
    waiver = inline.InlineWaiver(
        when=reader.Condition(
            action="read" if ambiguous else "edit",
            terms={"approved": True},
            sentence_ids=(waiver_sentence,),
        ),
        target=waiver_target,
    )
    raw, issued = reviewed(source, (grant,), barriers, (waiver,), capture_id="4" * 32)
    return raw, issued


def test_recovers_vacuous_local_restriction_and_retains_original_receipts():
    _, raw, issued = disjoint_case()
    old, _ = waiver_review.admit(raw, issued)
    assert old["status"] == "empty"

    result, compiled = vacuous_review.admit(raw, issued)

    assert result["status"] == "complete"
    assert result["response_sha256"] == digest(raw)
    assert result["packet_sha256"] == digest(stable(issued))
    assert result["vacuous_scope"]["checked_profiles"] == 64
    assert result["vacuous_scope"]["original_status"] == "empty"
    assert result["vacuous_scope"]["decision_vector_sha256"]
    assert len(result["vacuous_scope"]["restrictions"]) == 1
    assert result["vacuous_scope"]["restrictions"][0]["grants"]
    reading = next(iter(result["enumeration"]["alternatives"].values()))["readings"][0]["reading"]
    submitted = json.loads(raw)["response"]["frame"]
    assert (
        reading["barriers"][0]["when"]["sentence_ids"]
        == submitted["barriers"][0]["when"]["sentence_ids"]
    )
    assert reading["barriers"][0]["scope"]["grant_keys"]
    assert reading["barriers"][0]["clearances"]
    assert compiled is not None


def test_mixed_target_restriction_is_not_recovered():
    _, raw, issued = disjoint_case(multiple_grants=True)
    original, original_compiled = waiver_review.admit(raw, issued)
    result, compiled = vacuous_review.admit(raw, issued)

    assert result == original
    assert result["status"] == "empty"
    assert compiled == original_compiled


@pytest.mark.parametrize("ambiguous", [False, True], ids=("invalid-action", "ambiguous-one-of"))
def test_inoperative_or_ambiguous_waiver_keeps_otherwise_vacuous_scope_empty(ambiguous):
    raw, issued = vacuous_plus_invalid_case(ambiguous=ambiguous)
    original, original_compiled = waiver_review.admit(raw, issued)
    assert original["status"] == "empty"
    result, compiled = vacuous_review.admit(raw, issued)

    assert result == original
    assert result["status"] == "empty"
    assert compiled == original_compiled


def test_nonempty_decisions_keep_existing_result_and_compiled_reading():
    _, raw, issued = exact_case(barrier_approval=False)
    original, original_compiled = waiver_review.admit(raw, issued)
    result, compiled = vacuous_review.admit(raw, issued)

    assert original["status"] != "empty"
    assert result == original
    assert compiled == original_compiled
