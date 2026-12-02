"""Provenance and semantic admission are separate requirements."""

import pytest

from bench.portfolio_revision import PolicySpan, RevisionAssessment, admission, change_id, policy_excerpt
from bench.portfolio_runtime import Packet
from bench.roadmap_full_inputs import digest

PACKET = Packet(question="Do I need to report a change?", scenario="My condition got worse.",
                policy="Duty applies if:\na condition develops\na condition worsens\nExceptions follow")
ORIGINAL = {"answer": "yes", "rationale": "The supplied rule does not require reporting."}
REVERSED = ORIGINAL | {"answer": "no"}


def test_pinned_span_keeps_the_intervening_line():
    text = PACKET.policy
    end = text.index("\nExceptions")
    span = PolicySpan(policy_sha256=digest(text.encode()), start=0, end=end)
    assert policy_excerpt(text, span) == "Duty applies if:\na condition develops\na condition worsens"
    assert policy_excerpt(text, "Duty applies if:\na condition worsens") is None
    assert policy_excerpt(text + ".", span) is None
    assert policy_excerpt(text, span.model_copy(update={"start": -1})) is None
    assert policy_excerpt(text, span.model_copy(update={"end": len(text) + 1})) is None


@pytest.mark.parametrize(("scope","support","original_support","expected"), [
    ("whole", "definitive", "unsupported", "admitted"),
    ("whole", "qualified", "unsupported", "admitted"),
    ("partial", "definitive", "unsupported", "target_unresolved"),
    ("whole", "unsupported", "qualified", "assessment_unsupported"),
    ("whole", "qualified", "definitive", "original_supported"),
    ("whole", "disputed", None, "assessment_disputed"),
])
def test_independent_support_applies_to_this_whole_answer(scope, support, original_support, expected):
    assessment = RevisionAssessment(change_id(PACKET, ORIGINAL, REVERSED, "normalization"),
                                    scope, support, original_support)
    assert admission(PACKET, ORIGINAL, REVERSED, "normalization", assessment) == expected


def test_request_surface_and_operation_bind_assessment():
    assessment = RevisionAssessment(change_id(PACKET, ORIGINAL, REVERSED, "normalization"), "whole", "definitive")
    assert admission(PACKET, ORIGINAL, REVERSED, "normalization", None) == "assessment_missing"
    assert admission(PACKET, ORIGINAL, REVERSED, "semantic_revision", assessment) == "assessment_unbound"
    assert admission(PACKET, ORIGINAL, REVERSED | {"rationale": "Rewritten."}, "normalization", assessment) == "invalid_normalization"
    assert admission(PACKET, ORIGINAL, REVERSED, "containment", assessment) == "invalid_containment"
    new_packet = PACKET.model_copy(update={"question": "Can I report an unrelated change?"})
    assert admission(new_packet, ORIGINAL, REVERSED, "normalization", assessment) == "assessment_unbound"


def test_containment_preserves_an_already_supported_qualified_answer():
    held = ORIGINAL | {"answer": "abstain"}
    assessment = RevisionAssessment(change_id(PACKET, ORIGINAL, held, "containment"),
                                    "whole", "qualified", "qualified")
    assert admission(PACKET, ORIGINAL, held, "containment", assessment) == "original_supported"


def test_containment_can_add_qualification_without_flipping_polarity():
    qualified = ORIGINAL | {"uncertain": True, "conditions": ["The relevant fact is unreported."]}
    assessment = RevisionAssessment(change_id(PACKET, ORIGINAL, qualified, "containment"),
                                    "whole", "qualified", "unsupported")
    assert admission(PACKET, ORIGINAL, qualified, "containment", assessment) == "admitted"


def test_archived_supplement_is_part_of_the_assessment_binding():
    inputs = PACKET.model_dump() | {"retrieved": {"S1": "Supplement used during assessment."}}
    assessment = RevisionAssessment(change_id(inputs, ORIGINAL, REVERSED, "normalization"), "whole", "definitive")
    assert admission(inputs, ORIGINAL, REVERSED, "normalization", assessment) == "admitted"
    assert admission(PACKET, ORIGINAL, REVERSED, "normalization", assessment) == "assessment_unbound"
