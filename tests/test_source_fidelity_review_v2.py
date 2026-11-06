"""Packet/provenance controls; no model calls or semantic-truth certification."""

import copy

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v33 as prior
import test_commitment_repair_v34_controls as controls

from bench import commitment_repair_v37 as author
from bench import source_fidelity_review_v2 as review


@pytest.fixture(scope="module")
def released():
    proposal = prior.proposal()
    initial = {
        key: proposal[key]
        for key in ("rules", "observations", "queries", "outputs", "interpretation")
    }
    initial.update(action="initial", declarations=booking.parent()["declarations"])
    result = author.assess_initial(booking.PUBLIC, initial, sealed_target=prior.sealed())
    assert result["answer"] == "yes" and result["certificate"], result
    return result


def source():
    return review.source_request(booking.PUBLIC, prior.sealed())


def citation_id(request, name="policy_text"):
    return next(c["citation_id"] for c in request["citation_catalog"] if c["source"] == name)


def inventory(request):
    return dict(
        source_request_sha256=request["request_sha256"],
        clauses=[
            dict(
                clause_id="permission",
                role="duty_trigger",
                interpretation="The cited source states a condition in its written direction.",
                evidence_ids=[citation_id(request)],
            )
        ],
    )


def bundle(released, *, request=None, raw_inventory=None, revoked=()):
    return review.comparison_bundle(
        request or source(),
        raw_inventory,
        candidate=released["candidate"],
        certificate=released["certificate"],
        observations=released["observations"],
        current_revocations=revoked,
    )


def finding(request, *, component=None, impact="unknown"):
    return dict(
        finding_id="direction",
        component_id=component
        or next(c for c in request["component_catalog"] if c.startswith("rules:")),
        defect_kind="rule_direction",
        encoded_claim="The candidate's stated relation.",
        source_supported_relation="The source's stated relation.",
        mismatch="This is a cited reviewer hypothesis, not verified English truth.",
        evidence_ids=[citation_id(request)],
        answer_impact=impact,
    )


def reply(request, *, suspend=False, findings=(), concerns=()):
    return dict(
        comparison_request_sha256=request["request_sha256"],
        recommend_suspend=suspend,
        source_translation_findings=list(findings),
        interpretation_concerns=list(concerns),
    )


def reseal(request):
    request["request_sha256"] = review.evaluation.digest(
        {key: value for key, value in request.items() if key != "request_sha256"}
    )
    return request


@pytest.mark.parametrize(
    "key", ["historical_candidate", "certificate", "reference_answer", "extra"]
)
def test_source_only_public_schema_rejects_unexpected_fields(key):
    public = dict(booking.PUBLIC, **{key: "must not reach a source reviewer"})
    with pytest.raises(ValueError):
        review.source_request(public, prior.sealed())


def test_source_preparation_is_deterministic_and_preserves_original_inputs():
    public, target = copy.deepcopy(booking.PUBLIC), prior.sealed()
    before = copy.deepcopy((public, target))
    first = review.source_request(public, target)
    assert first == review.source_request(public, target)
    assert before == (public, target)
    assert set(first["public"]) == {"id", "policy_text", "question", "scenario"}
    assert "historical_candidate" not in first and "component_catalog" not in first


def test_repeated_and_overlapping_text_has_unique_bound_citation_choices():
    public = dict(
        id="repeated-source-control",
        policy_text=(
            "First section:\nRepeated clause.\n"
            + "First context. " * 30
            + "\nSecond section:\nRepeated clause.\n"
            + "Second context. " * 30
            + "\nOverlapping text: aaaa."
        ),
        question="Does this policy apply?",
        scenario="I observed an event.",
    )
    request = review.source_request(public, controls.target(public))
    entries = request["citation_catalog"]
    assert len({entry["citation_id"] for entry in entries}) == len(entries)
    repeated = [e for e in entries if "Repeated clause." in e["quote"]]
    assert len(repeated) == 2
    assert len({e["citation_id"] for e in repeated}) == 2
    for entry in entries:
        text = public[entry["source"]]
        assert text[entry["start"] : entry["end"]] == entry["quote"]
        assert text.find(entry["quote"]) == entry["start"]
        assert text.find(entry["quote"], entry["start"] + 1) == -1
        assert entry["quote"] in entry["context"]
    assert review.citation_catalog(public) == entries


def test_unknown_and_foreign_citation_ids_cannot_enter_inventory():
    request = source()
    raw = inventory(request)
    raw["clauses"][0]["evidence_ids"] = ["cite-" + "0" * 64]
    with pytest.raises(ValueError):
        review.validate_inventory(request, raw)
    foreign = review.source_request(
        dict(booking.PUBLIC, id="another-public-packet"), prior.sealed()
    )
    raw["clauses"][0]["evidence_ids"] = [citation_id(foreign)]
    with pytest.raises(ValueError):
        review.validate_inventory(request, raw)


@pytest.mark.parametrize("field,value", [("start", 1), ("quote", "changed text"), ("context", "")])
def test_resealed_catalog_tampering_still_fails(field, value):
    request = source()
    raw = inventory(request)
    request["citation_catalog"][0][field] = value
    reseal(request)
    raw["source_request_sha256"] = request["request_sha256"]
    with pytest.raises(ValueError):
        review.validate_inventory(request, raw)


def test_inventory_request_binding_duplicate_ids_and_missing_citations_fail():
    request = source()
    raw = inventory(request)
    raw["source_request_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        review.validate_inventory(request, raw)
    raw = inventory(request)
    raw["clauses"] *= 2
    with pytest.raises(ValueError):
        review.validate_inventory(request, raw)
    raw = inventory(request)
    raw["clauses"][0]["evidence_ids"] = []
    with pytest.raises(ValueError):
        review.validate_inventory(request, raw)


def test_request_hash_and_frozen_target_tampering_fail():
    request = source()
    raw = inventory(request)
    request["prompt"] += " changed"
    with pytest.raises(ValueError):
        review.validate_inventory(request, raw)
    request = source()
    raw = inventory(request)
    request["sealed_target"]["target"]["meaning"] += " changed"
    reseal(request)
    raw["source_request_sha256"] = request["request_sha256"]
    with pytest.raises(ValueError):
        review.validate_inventory(request, raw)


def test_direct_and_assisted_packets_share_every_treatment_independent_field(released):
    request = source()
    direct = bundle(released, request=request)["request"]
    assisted = bundle(released, request=request, raw_inventory=inventory(request))["request"]
    assert direct["source_inventory"] is None
    assert assisted["source_inventory"] == review.validate_inventory(request, inventory(request))
    excluded = {"request_sha256", "source_inventory"}
    assert {k: v for k, v in direct.items() if k not in excluded} == {
        k: v for k, v in assisted.items() if k not in excluded
    }


def test_certificate_candidate_and_original_ledger_bindings_fail_closed(released):
    for changed_field in ("candidate", "observations", "certificate"):
        args = dict(
            candidate=copy.deepcopy(released["candidate"]),
            observations=copy.deepcopy(released["observations"]),
            certificate=copy.deepcopy(released["certificate"]),
            current_revocations=[],
        )
        if changed_field == "candidate":
            args["candidate"]["interpretation"] += " changed"
        elif changed_field == "observations":
            args["observations"][0]["interpretation"] += " changed"
        else:
            args["certificate"]["sha256"] = "0" * 64
        with pytest.raises(ValueError):
            review.comparison_bundle(source(), **args)


def test_valid_but_different_target_cannot_borrow_certificate(released):
    request = review.source_request(
        booking.PUBLIC, controls.target(booking.PUBLIC, mode="obligation")
    )
    with pytest.raises(ValueError):
        bundle(released, request=request)


def test_supplied_proof_summary_must_match_computed_candidate(released):
    support = review.proof_support(released["candidate"])
    support["answer"] = "no"
    with pytest.raises(ValueError):
        review.comparison_bundle(
            source(),
            candidate=released["candidate"],
            certificate=released["certificate"],
            observations=released["observations"],
            current_revocations=[],
            proof_support=support,
        )


def test_alternative_valid_proof_support_is_accepted_without_pinning_solver_choice():
    proposal = prior.proposal()
    initial = {
        key: proposal[key]
        for key in ("rules", "observations", "queries", "outputs", "interpretation")
    }
    duplicate = copy.deepcopy(initial["rules"][0])
    duplicate["rule_id"] = "equivalent_booking_route"
    initial["rules"].append(duplicate)
    initial.update(action="initial", declarations=booking.parent()["declarations"])
    released = author.assess_initial(booking.PUBLIC, initial, sealed_target=prior.sealed())
    assert released["answer"] == "yes" and released["certificate"], released
    first = review.proof_support(released["candidate"])
    alternate = copy.deepcopy(first)
    alternate["opposite_query_rule_core"] = [
        next(
            rule["rule_id"]
            for rule in released["candidate"]["rules"]
            if rule["rule_id"] not in first["opposite_query_rule_core"]
        )
    ]
    prepared = review.comparison_bundle(
        source(),
        candidate=released["candidate"],
        certificate=released["certificate"],
        observations=released["observations"],
        current_revocations=[],
        proof_support=alternate,
    )
    assert prepared["request"]["proof_support"] == alternate
    result = review.assess_recommendation(prepared["request"], reply(prepared["request"]))
    assert result["finding_category"] == "no_reported_defect"


def test_resealed_comparison_cannot_replace_catalog_or_proof_summary(released):
    for field in ("component_catalog", "proof_support"):
        request = bundle(released)["request"]
        if field == "component_catalog":
            request[field]["query"] = {"op": "bool", "bool_value": False}
        else:
            request[field]["answer"] = "no"
        reseal(request)
        with pytest.raises(ValueError):
            review.assess_recommendation(request, reply(request))


def test_comparison_uses_original_observation_components_without_input_mutation(released):
    before = copy.deepcopy(released)
    request = bundle(released)["request"]
    assert request["component_catalog"]["observations:0"] == released["observations"][0]
    assert request["component_catalog"]["query"] == released["candidate"]["query"]
    assert released == before


def test_revocations_are_private_and_never_cleared_by_diagnostic_review(released):
    cert_id = released["certificate"]["sha256"]
    live, revoked = bundle(released), bundle(released, revoked=[cert_id])
    assert live["request"] == revoked["request"]
    assert not live["operator_status"]["currently_revoked"]
    assert revoked["operator_status"]["currently_revoked"]
    assert revoked["operator_status"]["revocations_must_not_be_cleared"]
    result = review.assess_recommendation(revoked["request"], reply(revoked["request"]))
    assert result["publication_authority"] == "none"
    assert not result["semantic_truth_verified"]


def test_nonexistent_component_and_unknown_evidence_cannot_substantiate_mismatch(released):
    request = bundle(released)["request"]
    bad = finding(request, component="rules:nonexistent")
    with pytest.raises(ValueError):
        review.assess_recommendation(request, reply(request, suspend=True, findings=[bad]))
    bad = finding(request)
    bad["evidence_ids"] = ["cite-" + "0" * 64]
    with pytest.raises(ValueError):
        review.assess_recommendation(request, reply(request, suspend=True, findings=[bad]))


def test_committed_rule_overbreadth_need_not_change_current_answer(released):
    request = bundle(released)["request"]
    raw = reply(
        request,
        suspend=True,
        findings=[finding(request, impact="committed_rule_overbreadth")],
    )
    result = review.assess_recommendation(request, raw)
    assert result["recommend_suspend"] and not result["semantic_truth_verified"]
    assert result["finding_category"] == "source_translation"


def test_target_interpretation_concern_is_not_source_mismatch(released):
    request = bundle(released)["request"]
    concern = dict(
        concern_id="route-reading",
        component_id="query",
        kind="target_interpretation",
        interpretation="The original question may admit another target reading.",
        evidence_ids=[citation_id(request, "question")],
    )
    result = review.assess_recommendation(request, reply(request, suspend=True, concerns=[concern]))
    assert result["finding_category"] == "interpretation_only"
    assert result["publication_authority"] == "none"


@pytest.mark.parametrize(
    "case", ["empty_suspend", "retain_with_mismatch", "foreign_reply", "string_bool"]
)
def test_response_binding_and_internal_consistency_are_enforced(released, case):
    request = bundle(released)["request"]
    raw = reply(request)
    if case == "empty_suspend":
        raw["recommend_suspend"] = True
    elif case == "retain_with_mismatch":
        raw["source_translation_findings"] = [finding(request)]
    elif case == "foreign_reply":
        raw["comparison_request_sha256"] = "0" * 64
    else:
        raw["recommend_suspend"] = "false"
    with pytest.raises(ValueError):
        review.assess_recommendation(request, raw)
