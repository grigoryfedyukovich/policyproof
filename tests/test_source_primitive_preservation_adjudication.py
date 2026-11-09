"""Structured external-source dependencies stay narrow, frozen and fail closed."""

from __future__ import annotations

import copy

import pytest
from app.translation import source_frontend_scoped as native
from app.translation import source_primitive_preservation_adjudication as adjudication
from test_source_primitive_necessity import build_context


def context():
    return build_context(
        policy=(
            "Unaccompanied travellers under 14 are refused. If these conditions conflict with "
            "the named passenger-rights regulations, those regulations take precedence."
        ),
        measurement_id="age_years",
        role="age_years",
        unit="years",
        minimum=0,
        operator="ge",
        bound=14,
    )


def finding(ctx=None):
    ctx = context() if ctx is None else ctx
    return adjudication.freeze_needs_source(
        ctx,
        dict(
            finding_id="passenger_rights_precedence",
            instrument_name="Named Bus and Coach Passenger Rights Regulations",
            precedence_trigger_quote_ids=["policy"],
            affected_claim_ids=["source_bound"],
            missing_applicability_fact=(
                "Whether the named passenger-rights instrument supplies an applicable rule that "
                "weakens the under-14 unaccompanied-carriage bound."
            ),
            reason="The source itself gives the external instrument precedence on inconsistency.",
        ),
    )


def material(item):
    text = (
        "Section A states the transport right used for this fixture. "
        "Section B states the only relevant exception used for this fixture."
    )
    quote = "Section A states the transport right used for this fixture."
    return adjudication.freeze_primary_material(
        item,
        source_locator="https://example.invalid/primary",
        source_text=text,
        citation_catalog=[dict(citation_id="article_a", start=0, end=len(quote), quote=quote)],
    )


def raw_result(item, primary, outcome, *, override=None):
    request = adjudication.make_adjudication_request(item, primary)
    return native.canonical_bytes(
        dict(
            protocol=adjudication.ADJUDICATION_PROTOCOL,
            request_sha256=request.request_sha256,
            finding_sha256=item.finding_sha256,
            material_sha256=primary.material_sha256,
            outcome=outcome,
            source_quote_ids=["article_a"],
            reason="Fixture adjudication is tied to the frozen article and exact target.",
            concrete_override_effect=override,
        )
    )


def test_needs_source_freeze_derives_affected_bound_from_code_owned_claim():
    ctx = context()
    item = finding(ctx)
    assert item.affected_bounds[0].model_dump(mode="json") == dict(
        claim_id="source_bound", measurement_id="age_years", operator="ge", bound=14
    )
    adjudication.verify_finding(ctx, item)


@pytest.mark.parametrize(
    "outcome,override,expected",
    [
        ("cannot_weaken_bound", None, []),
        (
            "concrete_override",
            "The frozen material creates an applicable right to carriage that can defeat the bound.",
            ["source_dependency:passenger_rights_precedence:concrete_override"],
        ),
        ("unknown", None, ["source_dependency:passenger_rights_precedence:unknown"]),
    ],
)
def test_only_cited_cannot_weaken_adjudication_clears_dependency(outcome, override, expected):
    item = finding()
    primary = material(item)
    raw = raw_result(item, primary, outcome, override=override)
    assert adjudication.adjudication_blockers(item, primary, raw) == expected


def test_concrete_override_requires_explicit_effect_and_unknown_cannot_smuggle_one():
    item = finding()
    primary = material(item)
    with pytest.raises(ValueError, match="concrete override"):
        adjudication.parse_adjudication(
            item, primary, raw_result(item, primary, "concrete_override", override=None)
        )
    with pytest.raises(ValueError, match="concrete override"):
        adjudication.parse_adjudication(
            item,
            primary,
            raw_result(item, primary, "unknown", override="forged weakening effect"),
        )


def test_adjudication_cannot_replay_against_other_finding_material_or_quote():
    item = finding()
    primary = material(item)
    raw = raw_result(item, primary, "cannot_weaken_bound")
    other_body = item.model_dump(mode="json")
    other_body["missing_applicability_fact"] = "Different fact."
    other_body["finding_sha256"] = native.digest(
        {k: v for k, v in other_body.items() if k != "finding_sha256"}
    )
    other = adjudication.NeedsSourceFinding.model_validate(other_body)
    with pytest.raises(ValueError, match="another needs-source finding"):
        adjudication.make_adjudication_request(other, primary)

    body = native.v2._strict_object(raw, "test")
    body["source_quote_ids"] = ["missing_quote"]
    with pytest.raises(native.Error, match="citation"):
        adjudication.parse_adjudication(item, primary, native.canonical_bytes(body))


def test_primary_material_is_exact_snapshot_not_locator_only():
    item = finding()
    primary = material(item)
    edited = copy.deepcopy(primary.model_dump(mode="json"))
    edited["source_text"] += " changed"
    with pytest.raises(ValueError, match="source text hash"):
        adjudication.PrimaryMaterial.model_validate(edited)


def test_adjudicator_receives_exact_target_source_and_measurement_meaning():
    ctx = context()
    item = finding(ctx)
    request = adjudication.make_adjudication_request(item, material(item))
    supplied = request.finding.preservation_request
    assert supplied.target == ctx.source.target
    assert supplied.policy_text == ctx.source.policy_text
    assert supplied.citation_catalog == ctx.source.citation_catalog
    assert supplied.authoring_freeze == ctx.freeze
    assert supplied.authoring_freeze.measurements[0].measurement.unit == "years"


def test_rehashed_finding_cannot_substitute_bound_or_target_context():
    item = finding()
    body = item.model_dump(mode="json")
    body["affected_bounds"][0]["bound"] = 13
    body["finding_sha256"] = native.digest({k: v for k, v in body.items() if k != "finding_sha256"})
    with pytest.raises(ValueError, match="differs from frozen claim"):
        adjudication.NeedsSourceFinding.model_validate(body)
    body = item.model_dump(mode="json")
    body["target_sha256"] = "f" * 64
    body["finding_sha256"] = native.digest({k: v for k, v in body.items() if k != "finding_sha256"})
    with pytest.raises(ValueError, match="target/source context"):
        adjudication.NeedsSourceFinding.model_validate(body)
