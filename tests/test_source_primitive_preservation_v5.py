"""Dependency-scoped claims clear only through their complete, cited source graph."""

from __future__ import annotations

import copy

import pytest
from app.translation import source_frontend_scoped as native
from app.translation import source_measurement_binding as typed
from app.translation import source_primitive_necessity as primitive
from app.translation import source_primitive_preservation as preservation
from app.translation import source_primitive_preservation_adjudication as adjudication
from app.translation import source_primitive_preservation_v5 as v5
from app.translation import source_quantity_role_binding as roles
from test_source_measurement_binding import canonical_age, response, typed_context
from test_source_primitive_necessity import make_source
from test_source_primitive_preservation import review_body
from test_source_quantity_role_binding import duration_context, role_binding


def source_dependency(claim_id="minimum_age", finding_id="external_rule"):
    return dict(
        kind="needs_source",
        finding_id=finding_id,
        instrument_name="Fixture named external instrument",
        precedence_trigger_quote_ids=["policy"],
        affected_claim_ids=[claim_id],
        missing_applicability_fact="Whether the fixture instrument can weaken the bound.",
        reason="Synthetic dependency gate, not a substantive policy adjudication.",
    )


def ordinary_finding(claim_id="minimum_age", finding_id="separate_block"):
    return dict(
        kind="ordinary",
        finding_id=finding_id,
        impact="blocks_preservation",
        claim_ids=[claim_id],
        measurement_ids=[],
        source_quote_ids=["policy"],
        reason="An independent preservation failure that no source adjudication clears.",
    )


def pending_claim(claim_id="minimum_age", dependencies=("external_rule",)):
    return dict(
        claim_id=claim_id,
        preservation="pending_source",
        non_dependency_preservation="preserved",
        non_dependency_reason="All non-dependency weakening conditions are excluded in this fixture.",
        dependency_ids=list(dependencies),
        source_quote_ids=["policy"],
        reason="Preservation depends exactly on the enumerated source findings.",
    )


def age_roles(ctx):
    return roles.make_binding_set(
        ctx, [dict(measurement_id="age", target_role="age_at_reference_time")]
    )


def combined_reply(ctx, rb, *, claims=None, findings=None, source_role="age_at_reference_time"):
    base = typed.base_context(ctx)
    req = v5.make_review_request(ctx, rb)
    prior = review_body(base)
    body = dict(
        protocol=v5.REVIEW_PROTOCOL,
        request_sha256=req.request_sha256,
        source_context_sha256=primitive.context_sha256(base),
        typed_context_sha256=typed.context_sha256(ctx),
        freeze_sha256=base.freeze.freeze_sha256,
        typed_freeze_sha256=ctx.freeze.freeze_sha256,
        role_binding_sha256=rb.binding_sha256,
        quantity_target_sha256=None,
        measurement_assessments=prior["measurement_assessments"],
        claim_assessments=[pending_claim()] if claims is None else claims,
        uncertainty_assessments=prior["uncertainty_assessments"],
        findings=[source_dependency()] if findings is None else findings,
        role_assessments=[
            dict(
                claim_id=binding.necessity.claim_id,
                measurement_id=binding.necessity.measurement_id,
                source_role=source_role,
                source_quote_ids=["policy"],
                reason="Synthetic source-side classification; code decides transfer.",
            )
            for binding in base.freeze.necessities
        ],
        interpretation="One synthetic review with explicit dependency-scoped claim preservation.",
    )
    return native.canonical_bytes(body)


def cited_adjudication(finding, outcome="cannot_weaken_bound"):
    text = "This fixture primary material is used only to exercise exact dependency binding."
    primary = adjudication.freeze_primary_material(
        finding,
        source_locator="fixture:primary",
        source_text=text,
        citation_catalog=[dict(citation_id="primary", start=0, end=len(text), quote=text)],
    )
    request = adjudication.make_adjudication_request(finding, primary)
    raw = native.canonical_bytes(
        dict(
            protocol=adjudication.ADJUDICATION_PROTOCOL,
            request_sha256=request.request_sha256,
            finding_sha256=finding.finding_sha256,
            material_sha256=primary.material_sha256,
            outcome=outcome,
            source_quote_ids=["primary"],
            reason="Synthetic cited outcome; no claim of external semantic truth.",
            concrete_override_effect="Fixture instrument can weaken the bound."
            if outcome == "concrete_override"
            else None,
        )
    )
    return primary, raw


def test_single_finding_namespace_projects_one_exact_dependency_and_pending_claim():
    ctx = typed_context()
    rb = age_roles(ctx)
    request = v5.make_review_request(ctx, rb)
    assert "needs_source" not in request.review_schema["properties"]
    raw = combined_reply(ctx, rb)
    review, base_raw, role_raw, findings = v5._review(ctx, rb, raw, None)
    assert review.claim_assessments[0].preservation == "pending_source"
    assert [finding.finding_id for finding in findings] == ["external_rule"]
    projected = preservation.Review.model_validate(
        native.v2._strict_object(base_raw, "test projection")
    )
    assert projected.claim_assessments[0].preservation == "unknown"
    assert [finding.finding_id for finding in projected.findings] == [
        v5._projection_id("dependency", "external_rule")
    ]
    assert roles.review_blockers(ctx, rb, role_raw) == []
    assert len(preservation.review_blockers(typed.base_context(ctx), base_raw)) == 2


@pytest.mark.parametrize(
    "claims,findings,error",
    [
        ([pending_claim(dependencies=())], [source_dependency()], "dependency"),
        ([pending_claim(dependencies=("missing",))], [source_dependency()], "dependency"),
        (
            [pending_claim()],
            [source_dependency(), source_dependency(finding_id="second_rule")],
            "dependency",
        ),
        (
            [pending_claim()],
            [source_dependency(), ordinary_finding(finding_id="external_rule")],
            "duplicate",
        ),
        (
            [
                dict(
                    claim_id="minimum_age",
                    preservation="preserved",
                    source_quote_ids=["policy"],
                    reason="Fixture claim.",
                )
            ],
            [source_dependency()],
            "preserved",
        ),
    ],
)
def test_incomplete_or_ambiguous_dependency_graph_rejected(claims, findings, error):
    ctx = typed_context()
    rb = age_roles(ctx)
    with pytest.raises(ValueError, match=error):
        v5._review(ctx, rb, combined_reply(ctx, rb, claims=claims, findings=findings), None)


def test_pending_state_requires_explicit_non_dependency_preservation_and_reason():
    ctx = typed_context()
    rb = age_roles(ctx)
    body = native.v2._strict_object(combined_reply(ctx, rb), "test")
    for field in ("non_dependency_preservation", "non_dependency_reason"):
        missing = copy.deepcopy(body)
        del missing["claim_assessments"][0][field]
        with pytest.raises(ValueError, match=field):
            v5._review(ctx, rb, native.canonical_bytes(missing), None)
    body["claim_assessments"][0]["non_dependency_preservation"] = "unknown"
    with pytest.raises(ValueError, match="preserved"):
        v5._review(ctx, rb, native.canonical_bytes(body), None)


@pytest.mark.parametrize("outcome", ["cannot_weaken_bound", "unknown", "concrete_override", None])
def test_native_pending_claim_clears_only_with_complete_nonweakening_adjudication(outcome):
    ctx = typed_context()
    rb = age_roles(ctx)
    raw = combined_reply(ctx, rb)
    findings = v5._review(ctx, rb, raw, None)[3]
    supplied = (
        None if outcome is None else {"external_rule": cited_adjudication(findings[0], outcome)}
    )
    kwargs = dict(role_binding=rb, raw_review=raw, source_adjudications=supplied)
    proof = v5.prove_case(ctx, {"age": 11}, **kwargs)
    v5.verify_case(ctx, proof, **kwargs)
    assert proof["mathematical_answer"] == "no"
    assert proof["source_hypothesis_qualified"] == (outcome == "cannot_weaken_bound")
    assert not proof["release_authority"] and not proof["candidate_dispatch_authorized"]
    if outcome is None:
        forged = copy.deepcopy(proof)
        forged["source_hypothesis_qualified"] = True
        forged["sha256"] = native.digest({k: v for k, v in forged.items() if k != "sha256"})
        with pytest.raises(ValueError, match="replay"):
            v5.verify_case(ctx, forged, **kwargs)


def test_plain_unknown_and_ordinary_blockers_survive_cited_dependency_clearance():
    ctx = typed_context()
    rb = age_roles(ctx)
    unknown = dict(
        claim_id="minimum_age",
        preservation="unknown",
        source_quote_ids=["policy"],
        reason="Unrelated uncertainty remains.",
    )
    raw = combined_reply(
        ctx, rb, claims=[unknown], findings=[source_dependency(), ordinary_finding()]
    )
    item = v5._review(ctx, rb, raw, None)[3][0]
    kwargs = dict(
        role_binding=rb,
        raw_review=raw,
        source_adjudications={item.finding_id: cited_adjudication(item)},
    )
    proof = v5.prove_case(ctx, {"age": 11}, **kwargs)
    v5.verify_case(ctx, proof, **kwargs)
    assert not proof["source_hypothesis_qualified"]
    assert "claim:minimum_age:unknown" in proof["blocking_reasons"]
    assert "finding:" + v5._projection_id("ordinary", "separate_block") in proof["blocking_reasons"]


def test_native_clearance_requires_every_dependency_and_exact_material_binding():
    ctx = typed_context()
    rb = age_roles(ctx)
    raw = combined_reply(
        ctx,
        rb,
        claims=[pending_claim(dependencies=("external_rule", "second_rule"))],
        findings=[source_dependency(), source_dependency(finding_id="second_rule")],
    )
    first, second = v5._review(ctx, rb, raw, None)[3]
    one = {first.finding_id: cited_adjudication(first)}
    proof = v5.prove_case(
        ctx, {"age": 11}, role_binding=rb, raw_review=raw, source_adjudications=one
    )
    assert not proof["source_hypothesis_qualified"]
    with pytest.raises(ValueError, match="another|binding"):
        v5.prove_case(
            ctx,
            {"age": 11},
            role_binding=rb,
            raw_review=raw,
            source_adjudications={first.finding_id: cited_adjudication(second)},
        )
    both = {**one, second.finding_id: cited_adjudication(second)}
    full = v5.prove_case(
        ctx, {"age": 11}, role_binding=rb, raw_review=raw, source_adjudications=both
    )
    assert full["source_hypothesis_qualified"]


def test_native_dependency_clearance_cannot_bypass_actual_use_role_mismatch():
    ctx = duration_context(operator="le", bound=20160)
    rb = role_binding(ctx)
    raw = combined_reply(
        ctx,
        rb,
        claims=[pending_claim("duration_bound")],
        findings=[source_dependency("duration_bound")],
        source_role="actual_use_duration",
    )
    item = v5._review(ctx, rb, raw, None)[3][0]
    kwargs = dict(
        role_binding=rb,
        raw_review=raw,
        source_adjudications={item.finding_id: cited_adjudication(item)},
    )
    proof = v5.prove_case(ctx, {"requested_minutes": 20161}, **kwargs)
    v5.verify_case(ctx, proof, **kwargs)
    assert proof["source_dependencies_qualified"]
    assert not proof["quantity_role_qualified"] and not proof["source_hypothesis_qualified"]


def test_v4_first_response_does_not_gain_v5_semantics():
    from app.translation import source_primitive_preservation_v4 as v4
    from test_source_primitive_preservation_v4 import combined_review as old_reply

    ctx = typed_context()
    rb = age_roles(ctx)
    with pytest.raises(ValueError):
        v5._review(ctx, rb, old_reply(ctx, rb, "age_at_reference_time"), None)
    assert "needs_source" in v4.make_review_request(ctx, rb).review_schema["properties"]


def test_native_shared_dependency_discharges_two_pending_claims_but_never_plain_unknown():
    source = make_source(
        "Unaccompanied travellers must be at least 12 and at most 100 completed years old "
        "at departure, subject to the named external instrument."
    )
    request = typed.make_authoring_request(source, canonical_age(source))
    authored = response(source, request)
    authored["necessities"].append(
        dict(
            claim_id="maximum_age",
            measurement_id="age",
            operator="le",
            bound=100,
            source_quote_ids=["policy"],
            interpretation="The same traveller's completed age must not exceed 100.",
            unconditional=True,
        )
    )
    author_raw = native.canonical_bytes(authored)
    ctx = typed.Context(
        source,
        request,
        author_raw,
        typed.materialize_authoring_reply(source, request, author_raw),
    )
    rb = age_roles(ctx)
    dependency = source_dependency()
    dependency["affected_claim_ids"] = ["minimum_age", "maximum_age"]
    claims = [pending_claim("minimum_age"), pending_claim("maximum_age")]
    raw = combined_reply(ctx, rb, claims=claims, findings=[dependency])
    item = v5._review(ctx, rb, raw, None)[3][0]
    assert [bound.claim_id for bound in item.affected_bounds] == ["minimum_age", "maximum_age"]
    supplied = {item.finding_id: cited_adjudication(item)}
    kwargs = dict(role_binding=rb, raw_review=raw, source_adjudications=supplied)
    proof = v5.prove_case(ctx, {"age": 11}, **kwargs)
    v5.verify_case(ctx, proof, **kwargs)
    assert proof["mathematical_answer"] == "no"
    assert proof["source_hypothesis_qualified"] and proof["blocking_reasons"] == []
    assert {result["claim_id"] for result in proof["pending_claim_results"]} == {
        "minimum_age",
        "maximum_age",
    }
    assert all(result["qualified"] for result in proof["pending_claim_results"])

    claims[1] = dict(
        claim_id="maximum_age",
        preservation="unknown",
        source_quote_ids=["policy"],
        reason="A separate unscoped uncertainty remains for the maximum-age claim.",
    )
    unknown_raw = combined_reply(ctx, rb, claims=claims, findings=[dependency])
    # The shared source finding and exact material remain the same; only the
    # final claim assessment differs, so its unknown must not be discharged.
    assert v5._review(ctx, rb, unknown_raw, None)[3][0] == item
    unknown_kwargs = {**kwargs, "raw_review": unknown_raw}
    blocked = v5.prove_case(ctx, {"age": 11}, **unknown_kwargs)
    v5.verify_case(ctx, blocked, **unknown_kwargs)
    assert blocked["source_dependencies_qualified"]
    assert blocked["pending_claim_results"][0]["qualified"]
    assert "claim:maximum_age:unknown" in blocked["blocking_reasons"]
    assert not blocked["source_hypothesis_qualified"] and not blocked["release_authority"]
