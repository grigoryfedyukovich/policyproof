"""Certified normalization of redundant direct Cedar waivers."""

import pytest

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_source_alternatives as legacy
from bench.policy_disagreement import r812_frame_inline as prior
from bench.policy_disagreement import r812_frame_inline_targets as inline
from bench.policy_disagreement import r814_structured_review as structured
from bench.policy_disagreement import r816_waiver_review as waiver_review
from bench.policy_disagreement.study import digest, stable


def direct_target(sentence_id, evidence_id, reason):
    return inline.RuleTarget(
        rules=(prior.RuleLocator(sentence_id=sentence_id),),
        evidence=legacy.SourceReason(sentence_ids=(evidence_id,), reason=reason),
    )


def reviewed(source, grants, barriers, waivers, capture_id="1" * 32):
    frame = inline.InlineFrame(
        grants=tuple(grants), barriers=tuple(barriers), waivers=tuple(waivers)
    )
    payload = {"response": {"status": "reviewed", "frame": frame.model_dump(mode="json")}}
    for rule in (
        *payload["response"]["frame"]["grants"],
        *payload["response"]["frame"]["barriers"],
        *payload["response"]["frame"]["waivers"],
    ):
        terms = rule["when"]["terms"]
        rule["when"]["terms"] = {
            key: terms.get(key)
            for key in ("approved", "member", "owner", "restricted", "suspended")
        }
    return stable(payload), structured.packet(source, "reviewer-1", capture_id)


def exact_case(
    *, multiple_grants=False, waiver_action="read", waiver_terms=None, barrier_approval=True
):
    source = "Owners may read any record."
    if multiple_grants:
        source += " Members may read any record."
    source += (
        " Reading a restricted record is prohibited. Temporary approval waives that restriction."
    )
    sentence_ids = tuple(reader.sentence_inventory(source))
    grant_ids = sentence_ids[: 2 if multiple_grants else 1]
    barrier_id, waiver_id = sentence_ids[-2:]
    grant_rows = []
    for sentence_id, attribute in zip(
        grant_ids, ("owner", "member")[: len(grant_ids)], strict=True
    ):
        grant_rows.append(
            inline.InlineGrant(
                when=reader.Condition(
                    action="read", terms={attribute: True}, sentence_ids=(sentence_id,)
                )
            )
        )
    barrier = inline.InlineBarrier(
        when=reader.Condition(
            action="read",
            terms={
                "restricted": True,
                **({"approved": False} if barrier_approval else {}),
            },
            sentence_ids=(barrier_id,),
        ),
        scope=inline.LocalScope(
            target=inline.RuleTarget(
                rules=tuple(prior.RuleLocator(sentence_id=item) for item in grant_ids),
                evidence=legacy.SourceReason(
                    sentence_ids=(barrier_id,),
                    reason="The restriction applies to those read grants.",
                ),
            )
        ),
    )
    waiver = inline.InlineWaiver(
        when=reader.Condition(
            action=waiver_action,
            terms={"approved": True, **(waiver_terms or {})},
            sentence_ids=(waiver_id,),
        ),
        target=direct_target(barrier_id, waiver_id, "Temporary approval clears the restriction."),
    )
    return source, *reviewed(source, grant_rows, (barrier,), (waiver,))


def test_exact_direct_waiver_is_certified_and_preserves_original_response_hash():
    _, raw, issued = exact_case()
    result, compiled = waiver_review.admit(raw, issued)

    assert result["status"] == "complete"
    assert result["response_sha256"] == digest(raw)
    assert result["packet_sha256"] == digest(stable(issued))
    assert result["normalization"]["protocol"] == waiver_review.PROTOCOL
    assert result["normalization"]["original_status"] == "empty"
    assert result["normalization"]["original_semantic_reply_sha256"]
    assert result["normalization"]["normalized_response_sha256"] != digest(raw)
    assert result["normalization"]["checked_profiles"] == 64
    assert result["normalization"]["certificates"]
    assert compiled is not None


def test_one_exact_waiver_certifies_each_affected_direct_grant():
    _, raw, issued = exact_case(multiple_grants=True)
    result, compiled = waiver_review.admit(raw, issued)

    assert result["status"] == "complete"
    assert compiled is not None
    certificate = result["normalization"]["certificates"][0]
    assert len(certificate["newly_active_profiles_by_grant"]) == 2
    assert all(certificate["newly_active_profiles_by_grant"].values())


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"waiver_action": "edit"}, "action mismatch"),
        ({"waiver_terms": {"member": True}}, "narrower waiver"),
    ],
    ids=("action-mismatch", "narrower-waiver"),
)
def test_unsafe_waiver_keeps_the_original_empty_decision(kwargs, reason):
    _, raw, issued = exact_case(**kwargs)
    original, original_compiled = structured.admit(raw, issued)
    result, compiled = waiver_review.admit(raw, issued)

    assert original["status"] == "empty", reason
    assert result["status"] == original["status"]
    assert result["enumeration"] == original["enumeration"]
    assert result["response_sha256"] == original["response_sha256"] == digest(raw)
    assert "normalization" not in result
    assert compiled == original_compiled


def test_one_of_waiver_is_not_normalized():
    source = (
        "Owners may read any record. Members may read any record. "
        "Restricted reading is prohibited. Suspended reading is prohibited. "
        "Temporary approval clears exactly one of those restrictions."
    )
    owner, member, restricted, suspended, approval = reader.sentence_inventory(source)
    grants = tuple(
        inline.InlineGrant(
            when=reader.Condition(action="read", terms={attribute: True}, sentence_ids=(anchor,))
        )
        for anchor, attribute in ((owner, "owner"), (member, "member"))
    )
    barriers = tuple(
        inline.InlineBarrier(
            when=reader.Condition(
                action="read", terms={condition: True, "approved": False}, sentence_ids=(anchor,)
            ),
            scope=inline.LocalScope(
                target=inline.RuleTarget(
                    rules=(
                        prior.RuleLocator(sentence_id=owner),
                        prior.RuleLocator(sentence_id=member),
                    ),
                    evidence=legacy.SourceReason(
                        sentence_ids=(anchor,), reason="The restriction applies to read grants."
                    ),
                )
            ),
        )
        for anchor, condition in ((restricted, "restricted"), (suspended, "suspended"))
    )
    waiver = inline.InlineWaiver(
        when=reader.Condition(action="read", terms={"approved": True}, sentence_ids=(approval,)),
        target=inline.OneOfTargets(
            rules=(
                prior.RuleLocator(sentence_id=restricted),
                prior.RuleLocator(sentence_id=suspended),
            ),
            evidence=legacy.SourceReason(
                sentence_ids=(approval,), reason="The source leaves which restriction open."
            ),
        ),
    )
    raw, issued = reviewed(source, grants, barriers, (waiver,), capture_id="2" * 32)
    original, original_compiled = structured.admit(raw, issued)
    result, compiled = waiver_review.admit(raw, issued)

    assert result == original
    assert result["response_sha256"] == digest(raw)
    assert compiled == original_compiled


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (b'{"response":', "invalid_json"),
        (
            stable(
                {
                    "response": {
                        "status": "reviewed",
                        "frame": {
                            "grants": [],
                            "barriers": [],
                            "waivers": [],
                            "unresolved": [],
                            "extra": 1,
                        },
                    }
                }
            ),
            "invalid_schema",
        ),
    ],
)
def test_invalid_wire_is_preserved_without_normalization(raw, expected):
    result, compiled = waiver_review.admit(
        raw, structured.packet("Owners may read any record.", "reviewer-1", "3" * 32)
    )
    assert result["status"] == expected
    assert compiled is None
    assert "normalization" not in result


def test_mutated_packet_fails_closed_before_normalization():
    _, raw, issued = exact_case()
    with pytest.raises(ValueError, match="changed"):
        waiver_review.admit(raw, issued | {"unissued": True})


def test_nonempty_original_result_is_returned_unchanged():
    _, raw, issued = exact_case(barrier_approval=False)
    original, original_compiled = structured.admit(raw, issued)
    result, compiled = waiver_review.admit(raw, issued)

    assert original["status"] != "empty"
    assert result == original
    assert result["response_sha256"] == digest(raw)
    assert compiled == original_compiled
