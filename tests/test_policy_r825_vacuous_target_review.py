"""Certificates for vacuous members of directly scoped joint targets."""

import json

from test_policy_r816_waiver_review import exact_case, reviewed
from test_policy_r823_vacuous_scope_review import disjoint_case

from bench.policy_disagreement import r88_reader_contract as reader
from bench.policy_disagreement import r89_scoped_author as scoped
from bench.policy_disagreement import r816_waiver_review as waiver_review
from bench.policy_disagreement import r823_vacuous_scope_review as scope_review
from bench.policy_disagreement import r825_vacuous_target_review as target_review
from bench.policy_disagreement.study import stable


def mixed_joint_case(*, incompatible_waiver=False):
    # The owner grant is excluded by the local owner=false restriction while
    # the member grant remains operative. The exact waiver applies to both.
    source, raw, issued = exact_case(multiple_grants=True, barrier_approval=False)
    envelope = json.loads(raw)
    barrier = envelope["response"]["frame"]["barriers"][0]
    barrier["when"]["terms"]["owner"] = False
    if incompatible_waiver:
        envelope["response"]["frame"]["waivers"][0]["when"]["action"] = "edit"
    return stable(envelope), issued


def test_certifies_mixed_joint_scope_and_preserves_all_submitted_targets():
    raw, issued = mixed_joint_case()
    original, original_compiled = scope_review.admit(raw, issued)
    assert original["status"] == "empty"

    result, compiled = target_review.admit(raw, issued)

    assert result["status"] == "complete"
    receipt = result["vacuous_scope"]
    assert receipt["checked_profiles"] == 64
    assert receipt["protocol"] == target_review.PROTOCOL
    restriction = receipt["restrictions"][0]
    assert restriction["target_grants"] == ("grant/1", "grant/2")
    assert restriction["grants"] == ("grant/1",)
    assert set(restriction["grants"]).issubset(set(restriction["target_grants"]))
    assert restriction["scope_reference"]
    assert restriction["barrier"]
    assert restriction["overlap_profiles_by_grant"]
    assert restriction["overlap_profiles_by_grant"] == {"grant/1": 0, "grant/2": 4}
    assert (
        result["enumeration"]["exclusions"][restriction["scope_reference"]]["@global"]
        == original["enumeration"]["exclusions"][restriction["scope_reference"]]["@global"]
    )
    # Explicitly check the four decision regions represented in the certified vector.
    reading_data = next(iter(result["enumeration"]["alternatives"].values()))["readings"][0][
        "reading"
    ]
    reading = reader.Reading.model_validate(reading_data)
    assert reading.barriers[0].scope.grant_keys == restriction["target_grants"]
    inventory = reader.sentence_inventory(issued["source"])
    labels = "\n".join(map(reader.anchor, inventory))
    expression = scoped.compose(reader.compile_reading(reading, reading.name, inventory, labels))
    domain = target_review.cedar_domain()
    decisions = dict(
        zip((tuple(row.values()) for row in domain.rows), domain.table(expression), strict=True)
    )
    assert decisions[(False, True, True, False, False, False)] is True
    assert decisions[(True, False, True, False, False, False)] is False
    assert decisions[(True, False, True, False, False, True)] is True
    assert decisions[(True, False, False, False, False, False)] is True
    assert compiled is not None
    assert original_compiled is not None


def test_incompatible_waiver_on_partly_operative_scope_remains_withheld():
    raw, issued = mixed_joint_case(incompatible_waiver=True)
    original, original_compiled = waiver_review.admit(raw, issued)
    result, compiled = target_review.admit(raw, issued)
    assert result == original
    assert result["status"] == "empty"
    assert compiled == original_compiled


def test_ambiguous_scope_reference_remains_withheld():
    source = (
        "Owners may read any record. Members may read any record. "
        "Restricted reading is prohibited. Suspended reading is prohibited. "
        "Temporary approval clears exactly one of those restrictions."
    )
    from bench.policy_disagreement import r88_reader_contract as reader
    from bench.policy_disagreement import r89_source_alternatives as legacy
    from bench.policy_disagreement import r812_frame_inline as prior
    from bench.policy_disagreement import r812_frame_inline_targets as inline

    owner, member, restricted, suspended, approval = reader.sentence_inventory(source)
    grants = tuple(
        inline.InlineGrant(
            when=reader.Condition(action="read", terms={key: True}, sentence_ids=(anchor,))
        )
        for anchor, key in ((owner, "owner"), (member, "member"))
    )
    barrier = inline.InlineBarrier(
        when=reader.Condition(
            action="read", terms={"owner": False, "restricted": True}, sentence_ids=(restricted,)
        ),
        scope=inline.LocalScope(
            target=inline.RuleTarget(
                rules=(prior.RuleLocator(sentence_id=owner), prior.RuleLocator(sentence_id=member)),
                evidence=legacy.SourceReason(
                    sentence_ids=(restricted,), reason="The restriction applies to these grants."
                ),
            )
        ),
    )
    other = inline.InlineBarrier(
        when=reader.Condition(action="read", terms={"suspended": True}, sentence_ids=(suspended,)),
        scope=inline.LocalScope(
            target=inline.RuleTarget(
                rules=(prior.RuleLocator(sentence_id=owner), prior.RuleLocator(sentence_id=member)),
                evidence=legacy.SourceReason(
                    sentence_ids=(suspended,), reason="The restriction applies to these grants."
                ),
            )
        ),
    )
    waiver = inline.InlineWaiver(
        when=reader.Condition(action="read", terms={"approved": True}, sentence_ids=(approval,)),
        target=inline.OneOfTargets(
            rules=(
                prior.RuleLocator(sentence_id=restricted),
                prior.RuleLocator(sentence_id=suspended),
            ),
            evidence=legacy.SourceReason(
                sentence_ids=(approval,), reason="The text leaves the target open."
            ),
        ),
    )
    raw, issued = reviewed(source, grants, (barrier, other), (waiver,), capture_id="8" * 32)
    original, original_compiled = waiver_review.admit(raw, issued)
    result, compiled = target_review.admit(raw, issued)
    assert result == original
    assert compiled == original_compiled
    assert result["status"] == "empty"


def test_previous_complete_certificate_is_returned_unchanged():
    _, raw, issued = disjoint_case()
    original, original_compiled = scope_review.admit(raw, issued)
    assert original["status"] == "complete"
    assert original["vacuous_scope"]["protocol"] == scope_review.PROTOCOL
    result, compiled = target_review.admit(raw, issued)
    assert result == original
    assert compiled == original_compiled
