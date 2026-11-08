"""Direct reviewed-source context controls that do not invoke the solver."""

from dataclasses import replace

import pytest
from app.translation import source_case_proof as cases
from app.translation import source_frontend_scoped as native
from app.translation import source_frontend_scoped_v34 as authoring
from test_source_frontend_scoped import fixture, gap, review_for
from test_source_frontend_scoped_v34 import authoring_dict


def context_for(*, gaps=()):
    _, source, inventory, _, _ = fixture(gaps=list(gaps))
    request = authoring.make_authoring_request(source)
    raw_author = native.canonical_bytes(authoring_dict(inventory))
    freeze = authoring.materialize_authoring_reply(source, request, raw_author)
    review_request = authoring.make_review_request(
        source, freeze, authoring_request=request, raw_response=raw_author
    )
    review = review_for(source, freeze.native_inventory, review_request)
    return cases.ReviewedSourceContext(
        source,
        request,
        raw_author,
        freeze,
        review_request,
        native.canonical_bytes(review),
    )


def test_normally_reviewed_inventory_binds_direct_context_without_correction():
    context = context_for()
    digest = cases.reviewed_context_sha256(context)
    envelope = cases.make_reviewed_envelope(context)
    assert len(digest) == 64
    assert envelope.source_context_sha256 == digest
    assert envelope.inventory_sha256 == context.inventory_freeze.native_inventory_sha256
    assert envelope.effects == ()
    assert not hasattr(context, "correction")


def test_reviewed_context_replays_exact_author_and_review_bytes():
    context = context_for()
    cases.verify_reviewed_context(context)
    with pytest.raises(native.Error):
        cases.verify_reviewed_context(
            replace(context, raw_author_response=context.raw_author_response + b"\n")
        )
    changed_review = replace(context, raw_review_response=context.raw_review_response + b"\n")
    cases.verify_reviewed_context(changed_review)
    assert cases.reviewed_context_sha256(changed_review) != cases.reviewed_context_sha256(context)


def test_reviewed_gap_requires_exact_effect_coverage_and_keeps_unknown_blocking():
    context = context_for(gaps=(gap(),))
    effect = cases.GapEffect(
        gap_id="shoulder_dates",
        effect_class="unknown",
        source_quote_ids=("policy",),
        basis="Synthetic control: the unresolved source effect is not bounded.",
    )
    envelope = cases.make_reviewed_envelope(context, (effect,))
    request = cases.make_reviewed_effect_review_request(context, envelope)
    review = cases.ReviewedEffectReview(
        request_sha256=request.request_sha256,
        effect_review=cases.EffectReview(
            envelope_sha256=envelope.envelope_sha256,
            reviewed_gap_ids=("shoulder_dates",),
            approved=True,
            interpretation="Synthetic effect review.",
        ),
    )
    blockers = cases.reviewed_effect_blockers(
        context, envelope, request, native.canonical_bytes(review)
    )
    assert blockers == ["unbounded_source_effect"]
    with pytest.raises(native.Error, match="effect_coverage"):
        cases.make_reviewed_envelope(context)


def test_reviewed_case_without_gaps_needs_no_second_review(monkeypatch):
    from test_reviewed_case_fragment import fragment_context

    context = fragment_context("complete")
    envelope = cases.make_reviewed_envelope(context)
    captured = {}

    def fake_solve(source, inventory, effects, observations, blockers, timeout_ms):
        captured["blockers"] = list(blockers)
        captured["effects"] = effects
        return {
            "observations": dict(observations),
            "source_hypothesis_qualified": not blockers,
            "blocking_reasons": list(blockers),
        }

    monkeypatch.setattr(cases, "_solve_case", fake_solve)
    proof = cases.prove_reviewed_case(context, envelope, {})
    assert captured == {"blockers": [], "effects": ()}
    assert proof["protocol"] == "source-case-proof-v2"
    assert proof["raw_effect_review_sha256"] is None
    assert proof["source_hypothesis_qualified"]


def test_effect_review_is_self_contained_and_cannot_swap_its_source_evidence():
    context = context_for(gaps=(gap(),))
    effect = cases.GapEffect(
        gap_id="shoulder_dates",
        effect_class="unknown",
        source_quote_ids=("policy",),
        basis="Synthetic control with unresolved source scope.",
    )
    envelope = cases.make_reviewed_envelope(context, (effect,))
    request = cases.make_reviewed_effect_review_request(context, envelope)
    assert request.native_source_review_request == context.review_request
    assert (
        request.native_source_review_request.source_request.policy_text
        == context.source.policy_text
    )
    assert (
        request.native_source_review_request.source_inventory
        == context.inventory_freeze.native_inventory
    )
    changed = request.model_dump(mode="json")
    changed["native_source_review_request"] = context_for().review_request.model_dump(mode="json")
    changed["request_sha256"] = native.digest(
        {k: v for k, v in changed.items() if k != "request_sha256"}
    )
    swapped = cases.ReviewedEffectReviewRequest.model_validate(changed)
    review = cases.ReviewedEffectReview(
        request_sha256=swapped.request_sha256,
        effect_review=cases.EffectReview(
            envelope_sha256=envelope.envelope_sha256,
            reviewed_gap_ids=("shoulder_dates",),
            approved=True,
            interpretation="Synthetic approval of substituted source.",
        ),
    )
    with pytest.raises(native.Error, match="case_review_binding"):
        cases.reviewed_effect_blockers(context, envelope, swapped, native.canonical_bytes(review))
