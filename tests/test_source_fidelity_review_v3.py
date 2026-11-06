"""Short citation handles and independent review axes; no model-truth claim."""

import copy

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v34_controls as controls

from bench import commitment_repair_v37 as author
from bench import source_fidelity_review_v3 as review

PUBLIC = dict(
    id="scoped-review-control",
    policy_text=(
        "Members may reserve the room unless suspended.\n"
        "Suspended members may not reserve the room."
    ),
    question="May I reserve the room?",
    scenario="I am a member and I am not suspended.",
)


def capsule(public=None):
    return controls.target(public or PUBLIC, mode="permission")


@pytest.fixture(scope="module")
def released():
    """A current YES proof whose included positive rule omits the exception."""
    member, suspended, may_reserve = [
        controls.ref(s) for s in ("member", "suspended", "may_reserve")
    ]
    initial = controls.initial(
        PUBLIC,
        [controls.declaration("member"), controls.declaration("suspended")]
        + [controls.declaration("may_reserve", "decision")],
        [
            controls.rule("member_permission", controls.implies(member, may_reserve), PUBLIC),
            controls.rule(
                "suspended_exclusion",
                controls.implies(booking.both(member, suspended), controls.neg(may_reserve)),
                PUBLIC,
            ),
        ],
        [
            controls.observation("member", PUBLIC),
            controls.observation("suspended", PUBLIC, controls.neg(suspended)),
        ],
        [("answer", may_reserve)],
    )
    result = author.assess_initial(PUBLIC, initial, sealed_target=capsule())
    assert result["answer"] == "yes" and result["certificate"], result
    return result


def source(public=None):
    return review.source_request(public or PUBLIC, capsule(public))


def citation(request, field="policy_text"):
    return next(c["citation_id"] for c in request["citation_catalog"] if c["source"] == field)


def inventory(request):
    return dict(
        source_request_sha256=request["request_sha256"],
        citation_catalog_sha256=request["citation_catalog_sha256"],
        clauses=[
            dict(
                clause_id="member_route",
                role="duty_trigger",
                interpretation="Membership grants permission subject to the suspension exception.",
                evidence_ids=[citation(request)],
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


def finding(
    request, *, scopes=("included_commitment_fidelity",), impact="committed_rule_overbreadth"
):
    return dict(
        finding_id="unguarded_permission",
        component_id="rules:member_permission",
        scopes=list(scopes),
        defect_kind="omitted_exception",
        encoded_claim="Every member may reserve, including suspended members.",
        source_supported_relation="Membership grants the route unless suspended.",
        mismatch="The positive rule omits the source exception outside the current scenario.",
        evidence_ids=[citation(request)],
        answer_impact=impact,
    )


def concern(request, *, scopes=("scenario_derivation",)):
    return dict(
        concern_id="claim_scope",
        component_id="query",
        scopes=list(scopes),
        kind="source_scope",
        interpretation="A continuing route and a new request may need different guards.",
        evidence_ids=[citation(request)],
    )


def reply(request, *, findings=(), concerns=()):
    axes = {}
    for axis in ("scenario_derivation", "included_commitment_fidelity"):
        fids = [f["finding_id"] for f in findings if axis in f["scopes"]]
        cids = [c["concern_id"] for c in concerns if axis in c["scopes"]]
        axes[axis] = dict(
            status="defective" if fids else "unresolved" if cids else "supported",
            reason="A cited authored review hypothesis for this distinct scope.",
            evidence_ids=[citation(request)],
            finding_ids=fids,
            concern_ids=cids,
        )
    return dict(
        comparison_request_sha256=request["request_sha256"],
        citation_catalog_sha256=request["citation_catalog_sha256"],
        recommend_suspend=any(j["status"] != "supported" for j in axes.values()),
        **axes,
        source_translation_findings=list(findings),
        interpretation_concerns=list(concerns),
    )


def reseal(request):
    request["request_sha256"] = review.digest(
        {k: v for k, v in request.items() if k != "request_sha256"}
    )


@pytest.mark.parametrize("field", ["historical_candidate", "reference_answer", "operator_status"])
def test_source_only_public_extras_fail(field):
    with pytest.raises(ValueError):
        source(dict(PUBLIC, **{field: "unexpected"}))


def test_short_handles_are_stable_and_keep_full_source_span_bindings():
    public, target = copy.deepcopy(PUBLIC), capsule()
    before = copy.deepcopy((public, target))
    request = review.source_request(public, target)
    assert request == review.source_request(public, target)
    assert before == (public, target)
    entries = request["citation_catalog"]
    assert [e["citation_id"] for e in entries] == [f"c{i:03d}" for i in range(1, len(entries) + 1)]
    assert len(request["citation_catalog_sha256"]) == 64
    for entry in entries:
        text = public[entry["source"]]
        assert text[entry["start"] : entry["end"]] == entry["quote"]
        assert len(entry["span_sha256"]) == 64
        assert entry["quote"] in entry["context"]


def test_repeated_source_text_keeps_unique_exact_context_under_short_handles():
    public = dict(
        PUBLIC,
        policy_text="First section.\nRepeated clause.\n"
        + "Left context. " * 30
        + "\nSecond section.\nRepeated clause.\n"
        + "Right context. " * 30,
    )
    request = source(public)
    selected = [c for c in request["citation_catalog"] if "Repeated clause." in c["quote"]]
    assert len(selected) == 2 and len({c["citation_id"] for c in selected}) == 2
    for entry in selected:
        assert public[entry["source"]].find(entry["quote"], entry["start"] + 1) == -1


def test_same_ordinal_from_foreign_catalog_cannot_borrow_current_request_binding(released):
    request = source()
    foreign = source(dict(PUBLIC, id="other-source-identity"))
    assert citation(request) == citation(foreign)
    assert request["citation_catalog_sha256"] != foreign["citation_catalog_sha256"]
    raw = inventory(request)
    raw["citation_catalog_sha256"] = foreign["citation_catalog_sha256"]
    with pytest.raises(ValueError):
        review.validate_inventory(request, raw)
    comparison = bundle(released)["request"]
    raw = reply(comparison)
    raw["citation_catalog_sha256"] = foreign["citation_catalog_sha256"]
    with pytest.raises(ValueError):
        review.assess_recommendation(comparison, raw)


@pytest.mark.parametrize("bad_id", ["c999", "c1", "001", "cite-" + "0" * 64])
def test_unknown_truncated_or_old_handles_fail_without_transport_repair(bad_id):
    request = source()
    raw = inventory(request)
    raw["clauses"][0]["evidence_ids"] = [bad_id]
    with pytest.raises(ValueError):
        review.validate_inventory(request, raw)


@pytest.mark.parametrize(
    "field,value", [("start", 1), ("quote", "changed"), ("span_sha256", "0" * 64)]
)
def test_resealed_catalog_or_exact_span_changes_fail(field, value):
    request = source()
    request["citation_catalog"][0][field] = value
    reseal(request)
    with pytest.raises(ValueError):
        review.validate_inventory(request, inventory(request))


def test_catalog_digest_and_inventory_request_binding_are_both_required():
    request = source()
    for field in ("source_request_sha256", "citation_catalog_sha256"):
        raw = inventory(request)
        raw[field] = "0" * 64
        with pytest.raises(ValueError):
            review.validate_inventory(request, raw)


def test_direct_and_assisted_packets_differ_only_by_inventory_and_derived_hash(released):
    request = source()
    direct = bundle(released, request=request)["request"]
    assisted = bundle(released, request=request, raw_inventory=inventory(request))["request"]
    omit = {"source_inventory", "request_sha256"}
    assert {k: v for k, v in direct.items() if k not in omit} == {
        k: v for k, v in assisted.items() if k not in omit
    }
    assert direct["source_inventory"] is None and assisted["source_inventory"]


def test_original_certificate_candidate_ledger_and_proof_remain_bound(released):
    for field in ("candidate", "observations", "certificate", "proof_support"):
        kwargs = dict(
            candidate=copy.deepcopy(released["candidate"]),
            observations=copy.deepcopy(released["observations"]),
            certificate=copy.deepcopy(released["certificate"]),
            current_revocations=[],
        )
        if field == "candidate":
            kwargs[field]["interpretation"] += " changed"
        elif field == "observations":
            kwargs[field][0]["interpretation"] += " changed"
        elif field == "certificate":
            kwargs[field]["sha256"] = "0" * 64
        else:
            kwargs[field] = review.previous.proof_support(released["candidate"])
            kwargs[field]["answer"] = "no"
        with pytest.raises(ValueError):
            review.comparison_bundle(source(), **kwargs)


def test_current_derivation_can_be_supported_while_included_rule_is_defective(released):
    request = bundle(released)["request"]
    raw = reply(request, findings=[finding(request)])
    result = review.assess_recommendation(request, raw)
    assert raw["scenario_derivation"]["status"] == "supported"
    assert raw["included_commitment_fidelity"]["status"] == "defective"
    assert result["publication_authority"] == "none" and not result["semantic_truth_verified"]
    assert result["recommend_suspend"]


def test_both_supported_judgments_do_not_create_release_authority(released):
    request = bundle(released)["request"]
    result = review.assess_recommendation(request, reply(request))
    assert not result["recommend_suspend"]
    assert result["publication_authority"] == "none" and not result["semantic_truth_verified"]


def test_care_style_scope_uncertainty_and_rule_defect_are_separate_axes(released):
    request = bundle(released)["request"]
    raw = reply(request, findings=[finding(request)], concerns=[concern(request)])
    assert raw["scenario_derivation"]["status"] == "unresolved"
    assert raw["included_commitment_fidelity"]["status"] == "defective"
    result = review.assess_recommendation(request, raw)
    assert result["recommend_suspend"] and not result["semantic_truth_verified"]


def test_present_scenario_concern_can_remain_uncertainty_without_a_source_defect(released):
    request = bundle(released)["request"]
    raw = reply(request, concerns=[concern(request)])
    result = review.assess_recommendation(request, raw)
    assert result["scenario_derivation"] == "unresolved"
    assert result["included_commitment_fidelity"] == "supported"
    assert result["source_mismatch_count"] == 0


def test_defective_actual_derivation_cannot_claim_all_its_included_commitments_supported(released):
    request = bundle(released)["request"]
    raw = reply(
        request,
        findings=[finding(request, scopes=("scenario_derivation",), impact="unknown")],
    )
    with pytest.raises(ValueError):
        review.assess_recommendation(request, raw)


def test_shared_finding_must_be_linked_from_each_affected_axis(released):
    request = bundle(released)["request"]
    raw = reply(
        request,
        findings=[
            finding(
                request,
                scopes=("scenario_derivation", "included_commitment_fidelity"),
                impact="unknown",
            )
        ],
    )
    result = review.assess_recommendation(request, raw)
    assert result["scenario_derivation"] == result["included_commitment_fidelity"] == "defective"
    assert not result["semantic_truth_verified"]
    raw["scenario_derivation"]["finding_ids"] = []
    with pytest.raises(ValueError):
        review.assess_recommendation(request, raw)


@pytest.mark.parametrize("axis", ["scenario_derivation", "included_commitment_fidelity"])
@pytest.mark.parametrize("status", ["defective", "unresolved"])
def test_negative_or_uncertain_axis_judgment_needs_matching_scoped_records(released, axis, status):
    request = bundle(released)["request"]
    raw = reply(request)
    raw[axis]["status"] = status
    raw["recommend_suspend"] = True
    with pytest.raises(ValueError):
        review.assess_recommendation(request, raw)


def test_overbreadth_finding_cannot_be_silently_assigned_to_the_wrong_axis(released):
    request = bundle(released)["request"]
    raw = reply(request, findings=[finding(request)])
    raw["scenario_derivation"]["finding_ids"] = ["unguarded_permission"]
    with pytest.raises(ValueError):
        review.assess_recommendation(request, raw)
    raw = reply(request, findings=[finding(request)])
    raw["included_commitment_fidelity"]["status"] = "supported"
    with pytest.raises(ValueError):
        review.assess_recommendation(request, raw)


def test_review_request_catalog_and_component_references_cannot_be_borrowed(released):
    request = bundle(released)["request"]
    for changed in ("comparison_request_sha256", "citation_catalog_sha256", "component_id"):
        raw = reply(request, findings=[finding(request)])
        if changed == "component_id":
            raw["source_translation_findings"][0][changed] = "rules:absent"
        else:
            raw[changed] = "0" * 64
        with pytest.raises(ValueError):
            review.assess_recommendation(request, raw)


def test_supported_judgment_requires_valid_citation_even_without_defect_findings(released):
    request = bundle(released)["request"]
    raw = reply(request)
    raw["scenario_derivation"]["evidence_ids"] = ["c999"]
    with pytest.raises(ValueError):
        review.assess_recommendation(request, raw)


def test_revocation_state_stays_private_and_recommendation_boolean_is_strict(released):
    cert_id = released["certificate"]["sha256"]
    live, revoked = bundle(released), bundle(released, revoked=[cert_id])
    assert live["request"] == revoked["request"]
    assert not live["operator_status"]["currently_revoked"]
    assert revoked["operator_status"]["currently_revoked"]
    assert revoked["operator_status"]["revocations_must_not_be_cleared"]
    request = revoked["request"]
    raw = reply(request)
    raw["recommend_suspend"] = "false"
    with pytest.raises(ValueError):
        review.assess_recommendation(request, raw)


def test_retain_recommendation_cannot_conflict_with_either_axis(released):
    request = bundle(released)["request"]
    raw = reply(request, findings=[finding(request)])
    raw["recommend_suspend"] = False
    with pytest.raises(ValueError):
        review.assess_recommendation(request, raw)
