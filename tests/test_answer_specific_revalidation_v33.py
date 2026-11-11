"""Synthetic contract controls; these do not adjudicate natural-language truth."""

import copy
import json

import pytest

from bench import answer_specific_policy_qualification_v32 as Q
from bench import answer_specific_reference_v3 as T
from bench import answer_specific_revalidation_v33 as V


def raw(value):
    return json.dumps(value, ensure_ascii=False).encode()


def fixture(answer="yes", *, registration_unknown=False):
    public = {
        "id": "synthetic-registration",
        "policy_text": (
            "A registered scheme is eligible for tax relief. "
            "An unregistered scheme is not eligible for tax relief. "
            "The tax rate affects the amount but not eligibility."
        ),
        "question": "Am I eligible for tax relief on this contribution?",
        "scenario": "I contribute to the scheme. "
        + ("Registration is unstated. " if registration_unknown else "The scheme is registered. ")
        + "The tax rate is unstated.",
    }
    request = T.prepare_target_request(public, protocol=T.TARGET_PROTOCOL_V2)
    by_source = {
        domain: [c["citation_id"] for c in request["citation_catalog"] if c["source"] == domain]
        for domain in ("policy_text", "question", "scenario")
    }
    target = {
        "yes_means": "The questioner is eligible for tax relief on this contribution.",
        "answer_mode": "eligibility",
        "quantifier": "individual",
        "time": "Now",
        "scope": "Eligibility for this contribution",
        "explicit_conditions": [],
        "question_evidence_ids": by_source["question"],
        "context_evidence_ids": by_source["scenario"],
    }
    bound = T.validate_target_qualification(
        request,
        raw(
            {
                "target": target,
                "source_justification": "Preserves the actual eligibility question.",
                "policy_evidence_ids": by_source["policy_text"],
                "limitations": ["Registration is not specified."] if registration_unknown else [],
            }
        ),
    )
    assert bound["status"] == "valid", bound
    bundle = Q.prepare_answer_bundle(request, bound)
    answer_wire = {
        "answer": answer,
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "Registration determines eligibility; rate affects only amount.",
                "evidence_ids": by_source["policy_text"],
            },
            {
                "kind": "observed_fact",
                "claim": public["scenario"],
                "evidence_ids": by_source["scenario"],
            },
            {
                "kind": "inference",
                "claim": "The contribution is eligible."
                if answer == "yes"
                else "Reconsider eligibility.",
                "evidence_ids": by_source["policy_text"] + by_source["scenario"],
            },
        ],
        "decisive_ground_indices": [0, 1, 2],
        "rationale": "An empirical answer to the frozen eligibility question.",
        "uncertainties": [
            {
                "kind": "missing_fact",
                "description": "The tax rate is unstated.",
                "evidence_ids": by_source["scenario"],
                "affected_ground_indices": [2],
            }
        ],
    }
    if registration_unknown:
        answer_wire["uncertainties"].append(
            {
                "kind": "missing_fact",
                "description": "Scheme registration is unstated.",
                "evidence_ids": by_source["scenario"],
                "affected_ground_indices": [2],
            }
        )
    return bundle, answer_wire, by_source


def effect(cites, kind="answer_invariant", answer="yes"):
    result = {
        "effect": kind,
        "reason": "Compare the same eligibility question with fixed observed facts.",
        "evidence_ids": cites["policy_text"] + cites["scenario"],
    }
    if kind != "unresolved":
        result.update(
            hypothesis="The unknown eligibility condition is true."
            if kind == "answer_changes"
            else "The rate has the first of two possible values.",
            when_true={
                "answer": answer,
                "reason": "The supplied policy supports this conditional answer.",
                "policy_evidence_ids": cites["policy_text"],
            },
            when_false={
                "answer": ("no" if answer == "yes" else "yes")
                if kind == "answer_changes"
                else answer,
                "reason": "Only the stated hypothesis changes; observed facts and target are fixed.",
                "policy_evidence_ids": cites["policy_text"],
            },
        )
    return result


def reply(bundle, cites):
    result = {
        "target_coverage": {
            field: {
                "status": "covered",
                "ground_ids": ["g002"],
                "reason": "The decisive inference covers this exact target field.",
                "evidence_ids": cites["question"] + cites["policy_text"],
            }
            for field in V.TARGET_FIELDS
        },
        "commitment_fidelity": {
            key: {
                "status": "supported",
                "reason": "This included commitment follows the supplied source.",
                "evidence_ids": cites["scenario"]
                if item["kind"] == "observed_fact"
                else cites["policy_text"],
            }
            for key, item in bundle["request"]["commitment_catalog"].items()
        },
        "uncertainty_effects": {},
        "new_uncertainties": [],
    }
    for uid, uncertainty in bundle["request"]["uncertainty_catalog"].items():
        kind = (
            "answer_changes"
            if "registration" in uncertainty["description"].lower()
            else "answer_invariant"
        )
        result["uncertainty_effects"][uid] = effect(cites, kind)
    return result


def test_rate_uncertainty_does_not_veto_a_supported_binary_answer():
    answer_bundle, wire, cites = fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    validated = V.validate_review(bundle, raw(reply(bundle, cites)))
    assert validated["status"] == "valid", validated
    assert validated["assessment"]["action"] == "retain"
    assert validated["assessment"]["source_review_complete"]
    selected = V.select_answer(bundle, raw(reply(bundle, cites)))
    assert selected["empirical_answer"] == "yes"
    assert selected["selected_answer_source_review_complete"]
    assert not selected["semantic_truth_verified"]
    assert "policy_contract" not in bundle["request"]


def test_registration_uncertainty_opens_reconsideration_without_an_automatic_veto():
    answer_bundle, wire, cites = fixture(registration_unknown=True)
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    response = reply(bundle, cites)
    validated = V.validate_review(bundle, raw(response))
    assert validated["status"] == "valid", validated
    assert validated["assessment"]["reported_answer_changing_uncertainties"] == ["u001", "l000"]
    assert validated["assessment"]["action"] == "reconsider"
    selected = V.select_answer(bundle, raw(response))
    assert selected["empirical_answer"] == "yes"
    assert selected["revision_status"] == "missing"
    assert not selected["selected_answer_source_review_complete"]


@pytest.mark.parametrize("field", ["scope", "yes_means", "answer_mode"])
def test_explicit_target_narrowing_is_actionable_and_keeps_its_exact_step(field):
    answer_bundle, wire, cites = fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    response = reply(bundle, cites)
    response["target_coverage"][field].update(
        status="narrowed",
        unsupported_step="Only a route under assumed registration was supported, not actual eligibility.",
    )
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "valid", result
    assert result["assessment"]["narrowed_target_fields"] == [field]
    assert result["assessment"]["action"] == "reconsider"


def test_unknown_concerns_remain_visible_without_veto_or_new_candidate_call():
    answer_bundle, wire, cites = fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    response = reply(bundle, cites)
    response["uncertainty_effects"]["u000"] = effect(cites, "unresolved")
    response["target_coverage"]["time"]["status"] = "unresolved"
    result = V.validate_review(bundle, raw(response))
    assert result["assessment"]["action"] == "retain_with_concerns"
    assert not result["assessment"]["automatic_veto"]
    selected = V.select_answer(bundle, raw(response))
    assert selected["empirical_answer"] == "yes"
    assert not selected["selected_answer_source_review_complete"]
    with pytest.raises(ValueError, match="actionable"):
        V.prepare_revision_bundle(bundle, raw(response))


@pytest.mark.parametrize(
    "mutation",
    [
        "omit_field",
        "extra_field",
        "omit_uncertainty",
        "extra_uncertainty",
        "new_ground",
        "nondecisive",
        "narrowing_without_step",
        "narrowing_without_source",
        "fake_policy_citation",
        "contradictory_pair",
        "missing_branch",
    ],
)
def test_malformed_or_incomplete_reviews_are_operational_failures(mutation):
    answer_bundle, wire, cites = fixture()
    wire["decisive_ground_indices"] = [2]
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    response = reply(bundle, cites)
    check = response["target_coverage"]["scope"]
    assessment = response["uncertainty_effects"]["u000"]
    if mutation == "omit_field":
        del response["target_coverage"]["scope"]
    elif mutation == "extra_field":
        response["target_coverage"]["invented"] = copy.deepcopy(check)
    elif mutation == "omit_uncertainty":
        del response["uncertainty_effects"]["u000"]
    elif mutation == "extra_uncertainty":
        response["uncertainty_effects"]["invented"] = copy.deepcopy(assessment)
    elif mutation == "new_ground":
        check["ground_ids"] = ["g999"]
    elif mutation == "nondecisive":
        check["ground_ids"] = ["g000"]
    elif mutation == "narrowing_without_step":
        check["status"] = "narrowed"
    elif mutation == "narrowing_without_source":
        check.update(
            status="narrowed", unsupported_step="A missing premise.", evidence_ids=cites["question"]
        )
    elif mutation == "fake_policy_citation":
        assessment["when_false"]["policy_evidence_ids"] = cites["scenario"]
    elif mutation == "contradictory_pair":
        assessment["when_false"]["answer"] = "no"
    elif mutation == "missing_branch":
        assessment["when_false"] = None
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "invalid", (mutation, result)
    selected = V.select_answer(bundle, raw(response))
    assert selected["review_status"] == "invalid"
    assert selected["empirical_answer"] == wire["answer"]
    assert not selected["selected_answer_source_review_complete"]


def test_target_author_limitations_cannot_be_omitted_even_when_answer_drops_them():
    answer_bundle, wire, cites = fixture(registration_unknown=True)
    wire["uncertainties"] = []
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    assert list(bundle["request"]["uncertainty_catalog"]) == ["l000"]
    response = reply(bundle, cites)
    response["uncertainty_effects"] = {}
    assert V.validate_review(bundle, raw(response))["status"] == "invalid"


def test_new_overlooked_material_uncertainty_gets_code_owned_identity():
    answer_bundle, wire, cites = fixture(registration_unknown=True)
    wire["uncertainties"] = []
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    response = reply(bundle, cites)
    response["new_uncertainties"].append(
        {
            "description": "An overlooked eligibility condition.",
            "evidence_ids": cites["policy_text"],
            "assessment": effect(cites, "answer_changes"),
        }
    )
    result = V.validate_review(bundle, raw(response))
    assert "new000" in result["assessment"]["reported_answer_changing_uncertainties"]


def test_every_included_commitment_and_rationale_is_checked_not_only_decisive_grounds():
    answer_bundle, wire, cites = fixture()
    wire["grounds"].append(
        {
            "kind": "inference",
            "claim": "An unsupported unused claim.",
            "evidence_ids": cites["policy_text"],
        }
    )
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    response = reply(bundle, cites)
    response["commitment_fidelity"]["g003"]["status"] = "unsupported"
    response["commitment_fidelity"]["rationale"]["status"] = "unsupported"
    result = V.validate_review(bundle, raw(response))
    assert result["assessment"]["action"] == "reconsider"
    assert result["assessment"]["reported_defective_commitments"] == ["g003", "rationale"]
    del response["commitment_fidelity"]["g003"]
    assert V.validate_review(bundle, raw(response))["status"] == "invalid"


def test_confirmation_keeps_inherited_and_new_uncertainty_even_if_revision_omits_it():
    answer_bundle, wire, cites = fixture(answer="no")
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    response = reply(bundle, cites)
    response["new_uncertainties"].append(
        {
            "description": "An additional unclaimed detail.",
            "evidence_ids": cites["policy_text"],
            "assessment": effect(cites, "unresolved"),
        }
    )
    revision_bundle = V.prepare_revision_bundle(bundle, raw(response))
    corrected = copy.deepcopy(wire)
    corrected.update(answer="yes", uncertainties=[])
    confirmation_bundle = V.prepare_review_bundle(
        answer_bundle, raw(corrected), revision_bundle=revision_bundle
    )
    catalog = confirmation_bundle["request"]["uncertainty_catalog"]
    assert set(catalog) == {"i_u000", "i_new000"}
    assert "assessment" not in catalog["i_new000"]
    assert "affected_ground_indices" not in catalog["i_u000"]
    assert (
        V.validate_review(confirmation_bundle, raw(reply(confirmation_bundle, cites)))["status"]
        == "valid"
    )


@pytest.mark.parametrize("initial", ["no", "abstain"])
def test_wrong_or_abstaining_answer_can_be_reconsidered_and_independently_confirmed(initial):
    answer_bundle, wire, cites = fixture(answer=initial)
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    first_review = raw(reply(bundle, cites))
    assert V.validate_review(bundle, first_review)["assessment"]["action"] == "reconsider"
    revision_bundle = V.prepare_revision_bundle(bundle, first_review)
    corrected = copy.deepcopy(wire)
    corrected.update(
        answer="yes",
        rationale="The observed registered scheme is eligible; rate affects only amount.",
    )
    corrected["grounds"][2]["claim"] = "The registered scheme is eligible."
    revision_raw = raw(corrected)
    validated = V.validate_revision(revision_bundle, revision_raw)
    assert validated["request_sha256"] == revision_bundle["request"]["request_sha256"]
    assert validated["request_sha256"] != validated["derived_answer_request_sha256"]
    confirmation_bundle = V.prepare_review_bundle(
        answer_bundle, revision_raw, revision_bundle=revision_bundle
    )
    confirmation_request = confirmation_bundle["request"]
    assert confirmation_request["answer_origin_request_sha256"] == validated["request_sha256"]
    assert "review_findings" not in confirmation_request
    assert "frozen_answer" in confirmation_request
    confirmation_raw = raw(reply(confirmation_bundle, cites))
    selected = V.select_answer(
        bundle, first_review, raw_revision=revision_raw, raw_confirmation=confirmation_raw
    )
    assert selected["empirical_answer"] == "yes"
    assert selected["initial_answer"] == initial
    assert selected["selected_stage"] == "revision"
    assert selected["selected_answer_source_review_complete"]
    with pytest.raises(ValueError, match="at most one"):
        V.prepare_revision_bundle(confirmation_bundle, confirmation_raw)


@pytest.mark.parametrize(
    "outcome",
    [
        "missing",
        "invalid",
        "abstain",
        "confirmation_missing",
        "confirmation_invalid",
        "confirmation_unresolved",
        "confirmation_material",
    ],
)
def test_incomplete_or_unconfirmed_revision_preserves_the_frozen_baseline(outcome):
    answer_bundle, wire, cites = fixture(answer="no")
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    first_review = raw(reply(bundle, cites))
    kwargs = {}
    if outcome != "missing":
        revised = copy.deepcopy(wire)
        revised["answer"] = "abstain" if outcome == "abstain" else "yes"
        revision_raw = b"invalid" if outcome == "invalid" else raw(revised)
        kwargs["raw_revision"] = revision_raw
        if outcome.startswith("confirmation_") and outcome != "confirmation_missing":
            revision_bundle = V.prepare_revision_bundle(bundle, first_review)
            confirmation_bundle = V.prepare_review_bundle(
                answer_bundle, revision_raw, revision_bundle=revision_bundle
            )
            confirmation = reply(confirmation_bundle, cites)
            if outcome == "confirmation_unresolved":
                confirmation["uncertainty_effects"]["u000"] = effect(cites, "unresolved")
            if outcome == "confirmation_material":
                confirmation["uncertainty_effects"]["u000"] = effect(cites, "answer_changes")
            kwargs["raw_confirmation"] = (
                b"invalid" if outcome == "confirmation_invalid" else raw(confirmation)
            )
    selected = V.select_answer(bundle, first_review, **kwargs)
    assert selected["empirical_answer"] == "no"
    assert selected["selected_stage"] == "initial"
    assert not selected["selected_answer_source_review_complete"]


def test_exact_raw_parent_and_request_bindings_cannot_be_replaced_by_forged_artifacts():
    answer_bundle, wire, cites = fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    altered = copy.deepcopy(bundle)
    altered["request"]["frozen_answer"]["answer"] = "no"
    altered["request"] = Q.legacy._seal(
        {k: v for k, v in altered["request"].items() if k != "request_sha256"}
    )
    altered = Q.legacy._seal({k: v for k, v in altered.items() if k != "request_sha256"})
    with pytest.raises(ValueError, match="binding"):
        V.validate_review(altered, raw(reply(bundle, cites)))
    with pytest.raises(ValueError, match="valid exact"):
        V.prepare_review_bundle(answer_bundle, b"malformed")


def test_extra_envelopes_and_duplicate_json_keys_are_not_adapted():
    answer_bundle, wire, cites = fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire))
    good = raw(reply(bundle, cites))
    for bad in [
        raw({"response": json.loads(good)}),
        good + b"\\n",
        b'{"target_coverage":{},"target_coverage":{},"uncertainty_effects":{}}',
    ]:
        assert V.validate_review(bundle, bad)["status"] == "invalid"


def future_reply(bundle, cites):
    result = reply(bundle, cites)
    for check in result["target_coverage"].values():
        check.pop("unsupported_step", None)
    for assessment in result["uncertainty_effects"].values():
        assessment.pop("effect")
        for key in ("when_true", "when_false"):
            if key in assessment:
                branch = assessment[key]
                branch["evidence_ids"] = branch.pop("policy_evidence_ids") + cites["scenario"]
    return result


@pytest.mark.parametrize(
    "left,right,expected",
    [
        ("yes", "yes", "answer_invariant"),
        ("yes", "no", "answer_changes"),
        ("no", "no", "answer_invariant"),
        ("yes", "undetermined", "unresolved"),
        ("undetermined", "undetermined", "unresolved"),
    ],
)
def test_v331_derives_effects_and_does_not_force_unsettled_branches_to_binary(
    left, right, expected
):
    answer_bundle, wire, cites = fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire), protocol=V.PROTOCOL_V331)
    response = future_reply(bundle, cites)
    response["uncertainty_effects"]["u000"]["when_true"]["answer"] = left
    response["uncertainty_effects"]["u000"]["when_false"]["answer"] = right
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "valid", result
    assert result["review"]["uncertainty_effects"]["u000"]["effect"] == expected
    assert result["wire_review"]["uncertainty_effects"]["u000"]["when_false"]["answer"] == right
    assert "effect" not in result["wire_review"]["uncertainty_effects"]["u000"]
    if "undetermined" in (left, right):
        assert result["assessment"]["action"] == "retain_with_concerns"
        assert not result["assessment"]["source_review_complete"]


def test_v331_has_one_reason_field_and_binds_question_without_repeated_question_citations():
    answer_bundle, wire, cites = fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire), protocol=V.PROTOCOL_V331)
    response = future_reply(bundle, cites)
    response["target_coverage"]["scope"].update(
        status="narrowed",
        reason="A precise missing inference for this literal target.",
        evidence_ids=cites["policy_text"],
    )
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "valid", result
    assert (
        result["review"]["target_coverage"]["scope"]["unsupported_step"]
        == response["target_coverage"]["scope"]["reason"]
    )
    response["target_coverage"]["scope"]["status"] = "unresolved"
    assert V.validate_review(bundle, raw(response))["status"] == "valid"
    response["target_coverage"]["scope"]["status"] = "narrowed"
    response["target_coverage"]["scope"]["evidence_ids"] = cites["question"]
    assert V.validate_review(bundle, raw(response))["status"] == "invalid"


@pytest.mark.parametrize(
    "mutation", ["authored_effect", "repeated_step", "case_only_branch", "partial_pair"]
)
def test_v331_still_rejects_extra_metadata_and_unsupported_branch_provenance(mutation):
    answer_bundle, wire, cites = fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire), protocol=V.PROTOCOL_V331)
    response = future_reply(bundle, cites)
    assessment = response["uncertainty_effects"]["u000"]
    if mutation == "authored_effect":
        assessment["effect"] = "answer_invariant"
    elif mutation == "repeated_step":
        response["target_coverage"]["scope"]["unsupported_step"] = "Extra metadata."
    elif mutation == "case_only_branch":
        assessment["when_true"]["evidence_ids"] = cites["scenario"]
    else:
        assessment["when_false"] = None
    assert V.validate_review(bundle, raw(response))["status"] == "invalid"


def test_v331_reconsideration_and_confirmation_preserve_version_and_hide_prior_assessments():
    answer_bundle, wire, cites = fixture(answer="abstain")
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire), protocol=V.PROTOCOL_V331)
    review_raw = raw(future_reply(bundle, cites))
    revision_bundle = V.prepare_revision_bundle(bundle, review_raw)
    assert revision_bundle["request"]["protocol"] == V.REVISION_PROTOCOL_V331
    corrected = copy.deepcopy(wire)
    corrected.update(answer="yes", uncertainties=[])
    corrected["grounds"][2]["claim"] = "The observed registered scheme is eligible."
    revision_raw = raw(corrected)
    confirmation_bundle = V.prepare_review_bundle(
        answer_bundle, revision_raw, revision_bundle=revision_bundle
    )
    assert confirmation_bundle["request"]["protocol"] == V.PROTOCOL_V331
    assert set(confirmation_bundle["request"]["uncertainty_catalog"]) == {"i_u000"}
    assert "review_findings" not in confirmation_bundle["request"]
    confirmation_raw = raw(future_reply(confirmation_bundle, cites))
    final = V.select_answer(
        bundle, review_raw, raw_revision=revision_raw, raw_confirmation=confirmation_raw
    )
    assert final["empirical_answer"] == "yes" and final["selected_stage"] == "revision"
    with pytest.raises(ValueError, match="preserve"):
        V.prepare_review_bundle(
            answer_bundle, revision_raw, revision_bundle=revision_bundle, protocol=V.PROTOCOL
        )


def test_old_default_remains_strict_and_new_wire_requires_explicit_version():
    answer_bundle, wire, cites = fixture()
    old = V.prepare_review_bundle(answer_bundle, raw(wire))
    new = V.prepare_review_bundle(answer_bundle, raw(wire), protocol=V.PROTOCOL_V331)
    assert old["request"]["protocol"] == V.PROTOCOL
    assert old["request"]["request_sha256"] != new["request"]["request_sha256"]
    assert V.validate_review(old, raw(future_reply(new, cites)))["status"] == "invalid"
    assert V.validate_review(new, raw(reply(old, cites)))["status"] == "invalid"
    V.verify_review_bundle(old)
    V.verify_review_bundle(new)


def test_missing_initial_review_is_operational_attrition_not_fabricated_reply_or_abstention():
    answer_bundle, wire, _ = fixture()
    bundle = V.prepare_review_bundle(answer_bundle, raw(wire), protocol=V.PROTOCOL_V331)
    selected = V.select_answer(bundle, None)
    assert selected["review_status"] == "missing"
    assert selected["review_raw_sha256"] is None
    assert selected["empirical_answer"] == "yes"
    assert not selected["selected_answer_source_review_complete"]
    with pytest.raises(ValueError, match="actionable"):
        V.select_answer(bundle, None, raw_revision=raw(wire))


def route_contract(cites):
    return {
        "target_layer": "conditional_route",
        "conditions": [
            {
                "description": "The scheme is registered.",
                "policy_evidence_ids": cites["policy_text"],
                "uncertainty_ids": ["u000", "l000"],
            },
            {
                "description": "The contribution is qualifying.",
                "policy_evidence_ids": cites["policy_text"],
                "uncertainty_ids": ["u001", "l001"],
            },
        ],
    }


def eligibility_contract(cites):
    return {
        "target_layer": "present_eligibility",
        "conditions": [
            {
                "description": "The scheme is registered.",
                "policy_evidence_ids": cites["policy_text"],
                "uncertainty_ids": ["u001", "l000"],
            },
        ],
    }


def conditional_route_fixture():
    public = {
        "id": "synthetic-conditional-route",
        "policy_text": (
            "A registered scheme has a tax-relief route for a qualifying contribution. "
            "An unregistered scheme has no such route. "
            "A contribution that is not qualifying cannot use the route."
        ),
        "question": (
            "If the scheme is registered and the contribution qualifies, "
            "is there a tax-relief route for this contribution?"
        ),
        "scenario": (
            "The contribution is contemplated. Scheme registration and contribution "
            "qualification are not established."
        ),
    }
    request = T.prepare_target_request(public, protocol=T.TARGET_PROTOCOL_V2)
    by_source = {
        domain: [c["citation_id"] for c in request["citation_catalog"] if c["source"] == domain]
        for domain in ("policy_text", "question", "scenario")
    }
    target = {
        "yes_means": (
            "If the scheme is registered and the contribution is qualifying, "
            "the stated tax-relief route is available for this contribution."
        ),
        "answer_mode": "route_exists",
        "quantifier": "individual",
        "time": "Now",
        "scope": "Availability of the stated tax-relief route for this contribution",
        "explicit_conditions": [
            "The scheme is registered.",
            "The contribution is qualifying.",
        ],
        "question_evidence_ids": by_source["question"],
        "context_evidence_ids": by_source["scenario"],
    }
    bound = T.validate_target_qualification(
        request,
        raw(
            {
                "target": target,
                "source_justification": "The question states a conditional route proposition.",
                "policy_evidence_ids": by_source["policy_text"],
                "limitations": [
                    "Scheme registration is not established in the scenario.",
                    "Contribution qualification is not established in the scenario.",
                ],
            }
        ),
    )
    assert bound["status"] == "valid", bound
    bundle = Q.prepare_answer_bundle(request, bound)
    answer_wire = {
        "answer": "yes",
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "The policy supplies the route under the two stated conditions.",
                "evidence_ids": by_source["policy_text"],
            },
            {
                "kind": "observed_fact",
                "claim": public["scenario"],
                "evidence_ids": by_source["scenario"],
            },
            {
                "kind": "inference",
                "claim": "Under the explicit conditions, the stated route is available.",
                "evidence_ids": by_source["policy_text"] + by_source["question"],
            },
        ],
        "decisive_ground_indices": [0, 2],
        "rationale": (
            "This is a conditional route answer; it does not assert that registration or "
            "contribution qualification is presently established."
        ),
        "uncertainties": [
            {
                "kind": "missing_fact",
                "description": "Scheme registration is not established.",
                "evidence_ids": by_source["scenario"],
                "affected_ground_indices": [1],
            },
            {
                "kind": "missing_fact",
                "description": "Contribution qualification is not established.",
                "evidence_ids": by_source["scenario"],
                "affected_ground_indices": [1],
            },
        ],
    }
    return bundle, answer_wire, by_source


def v332_route_reply(bundle, cites):
    result = future_reply(bundle, cites)
    # Reproduce the old stronger-instance reading: these uncertainties can flip
    # present eligibility even though the frozen target is the conditional route.
    for uid in ("u000", "u001", "l000", "l001"):
        assessment = result["uncertainty_effects"][uid]
        assessment["when_true"]["answer"] = "yes"
        assessment["when_false"]["answer"] = "no"
    result["applicability"] = {
        "target_layer": "conditional_route",
        "conditional_route_support": "yes",
        "present_eligibility": "undetermined",
        "conditions": {
            "c000": {
                "status": "unknown",
                "uncertainty_ids": ["u000", "l000"],
                "reason": "The route condition is explicit but its present satisfaction is unstated.",
                "evidence_ids": cites["policy_text"] + cites["scenario"],
            },
            "c001": {
                "status": "unknown",
                "uncertainty_ids": ["u001", "l001"],
                "reason": "The second route condition is explicit but presently unstated.",
                "evidence_ids": cites["policy_text"] + cites["scenario"],
            },
        },
        "reason": (
            "The source supports the route under the explicit antecedents, while the scenario "
            "does not establish those antecedents now."
        ),
        "evidence_ids": cites["policy_text"] + cites["scenario"],
    }
    return result


def test_v332_conditional_route_separates_support_from_present_eligibility():
    answer_bundle, wire, cites = conditional_route_fixture()
    bundle = V.prepare_review_bundle(
        answer_bundle,
        raw(wire),
        protocol=V.PROTOCOL_V332,
        applicability_contract=route_contract(cites),
    )
    response = v332_route_reply(bundle, cites)
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "valid", result
    assessment = result["assessment"]
    assert assessment["action"] == "retain_with_concerns"
    assert assessment["conditional_route_support"] == "yes"
    assert assessment["present_eligibility"] == "undetermined"
    assert assessment["condition_statuses"] == {"c000": "unknown", "c001": "unknown"}
    assert assessment["unestablished_condition_ids"] == ["c000", "c001"]
    assert set(assessment["eligibility_only_uncertainties"]) == {
        "u000",
        "u001",
        "l000",
        "l001",
    }
    assert set(assessment["reported_answer_changing_uncertainties"]) == {
        "u000",
        "u001",
        "l000",
        "l001",
    }
    assert not assessment["source_review_complete"]
    with pytest.raises(ValueError, match="actionable"):
        V.prepare_revision_bundle(bundle, raw(response))


def test_v332_opposite_route_support_remains_actionable():
    answer_bundle, wire, cites = conditional_route_fixture()
    bundle = V.prepare_review_bundle(
        answer_bundle,
        raw(wire),
        protocol=V.PROTOCOL_V332,
        applicability_contract=route_contract(cites),
    )
    response = v332_route_reply(bundle, cites)
    response["applicability"]["conditional_route_support"] = "no"
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "valid", result
    assert result["assessment"]["action"] == "reconsider"
    revision = V.prepare_revision_bundle(bundle, raw(response))
    assert revision["request"]["protocol"] == V.REVISION_PROTOCOL_V332
    assert "do not strengthen it into proof of present eligibility" in revision["request"]["prompt"]


def test_v332_present_eligibility_does_not_suppress_answer_material_unknowns():
    answer_bundle, wire, cites = fixture(registration_unknown=True)
    bundle = V.prepare_review_bundle(
        answer_bundle,
        raw(wire),
        protocol=V.PROTOCOL_V332,
        applicability_contract=eligibility_contract(cites),
    )
    response = future_reply(bundle, cites)
    response["applicability"] = {
        "target_layer": "present_eligibility",
        "conditional_route_support": "not_applicable",
        "present_eligibility": "undetermined",
        "conditions": {
            "c000": {
                "status": "unknown",
                "uncertainty_ids": ["u001", "l000"],
                "reason": "Registration is unknown.",
                "evidence_ids": cites["policy_text"] + cites["scenario"],
            }
        },
        "reason": "The frozen target asks whether the current contribution is eligible now.",
        "evidence_ids": cites["policy_text"] + cites["scenario"],
    }
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "valid", result
    assert result["assessment"]["action"] == "reconsider"
    assert result["assessment"]["target_layer"] == "present_eligibility"
    assert result["assessment"]["present_eligibility"] == "undetermined"


@pytest.mark.parametrize(
    "mutation", ["missing_condition", "extra_condition", "unknown_uncertainty"]
)
def test_v332_binds_exact_condition_catalog_and_uncertainty_ids(mutation):
    answer_bundle, wire, cites = conditional_route_fixture()
    bundle = V.prepare_review_bundle(
        answer_bundle,
        raw(wire),
        protocol=V.PROTOCOL_V332,
        applicability_contract=route_contract(cites),
    )
    response = v332_route_reply(bundle, cites)
    if mutation == "missing_condition":
        response["applicability"]["conditions"].pop("c001")
    elif mutation == "extra_condition":
        response["applicability"]["conditions"]["c999"] = copy.deepcopy(
            response["applicability"]["conditions"]["c000"]
        )
    else:
        response["applicability"]["conditions"]["c000"]["uncertainty_ids"] = ["missing"]
    assert V.validate_review(bundle, raw(response))["status"] == "invalid"


def test_v332_cannot_establish_present_eligibility_with_unknown_explicit_conditions():
    answer_bundle, wire, cites = conditional_route_fixture()
    bundle = V.prepare_review_bundle(
        answer_bundle,
        raw(wire),
        protocol=V.PROTOCOL_V332,
        applicability_contract=route_contract(cites),
    )
    response = v332_route_reply(bundle, cites)
    response["applicability"]["present_eligibility"] = "yes"
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "invalid"
    assert "unestablished condition" in result["error"]


def test_v332_is_opt_in_and_preserves_v331_wire_shape():
    answer_bundle, wire, cites = conditional_route_fixture()
    v331 = V.prepare_review_bundle(answer_bundle, raw(wire), protocol=V.PROTOCOL_V331)
    v332 = V.prepare_review_bundle(
        answer_bundle,
        raw(wire),
        protocol=V.PROTOCOL_V332,
        applicability_contract=route_contract(cites),
    )
    assert v331["request"]["protocol"] == V.PROTOCOL_V331
    assert v332["request"]["protocol"] == V.PROTOCOL_V332
    assert "condition_catalog" not in v331["request"]
    assert set(v332["request"]["condition_catalog"]) == {"c000", "c001"}
    assert "applicability" not in v331["request"]["response_schema"]["properties"]
    assert "applicability" in v332["request"]["response_schema"]["properties"]
    assert v331["request"]["request_sha256"] != v332["request"]["request_sha256"]
    V.verify_review_bundle(v331)
    V.verify_review_bundle(v332)
    assert V.validate_review(v331, raw(future_reply(v331, cites)))["status"] == "valid"
    assert V.validate_review(v332, raw(v332_route_reply(v332, cites)))["status"] == "valid"


def test_v332_requires_a_frozen_frame_instead_of_treating_context_facts_as_antecedents():
    answer_bundle, wire, cites = conditional_route_fixture()
    with pytest.raises(ValueError, match="explicit caller-bound"):
        V.prepare_review_bundle(answer_bundle, raw(wire), protocol=V.PROTOCOL_V332)
    with pytest.raises(ValueError, match="only available"):
        V.prepare_review_bundle(
            answer_bundle,
            raw(wire),
            protocol=V.PROTOCOL_V331,
            applicability_contract=route_contract(cites),
        )


def test_v332_rejects_a_reviewer_changing_the_bound_claim_layer():
    answer_bundle, wire, cites = conditional_route_fixture()
    bundle = V.prepare_review_bundle(
        answer_bundle,
        raw(wire),
        protocol=V.PROTOCOL_V332,
        applicability_contract=route_contract(cites),
    )
    response = v332_route_reply(bundle, cites)
    response["applicability"].update(
        target_layer="present_eligibility", conditional_route_support="not_applicable"
    )
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "invalid" and "code-owned target layer" in result["error"]
    assert (
        bundle["request"]["response_schema"]["$defs"]["ApplicabilityReviewV332"]["properties"][
            "target_layer"
        ]["const"]
        == "conditional_route"
    )


def test_v332_rejects_relinking_other_existing_uncertainties_to_hide_them():
    answer_bundle, wire, cites = conditional_route_fixture()
    bundle = V.prepare_review_bundle(
        answer_bundle,
        raw(wire),
        protocol=V.PROTOCOL_V332,
        applicability_contract=route_contract(cites),
    )
    response = v332_route_reply(bundle, cites)
    response["applicability"]["conditions"]["c000"]["uncertainty_ids"] = ["u001", "l001"]
    result = V.validate_review(bundle, raw(response))
    assert (
        result["status"] == "invalid"
        and "code-owned condition uncertainty links" in result["error"]
    )


def test_v332_present_eligibility_cannot_be_reclassified_as_a_route():
    answer_bundle, wire, cites = fixture(registration_unknown=True)
    bundle = V.prepare_review_bundle(
        answer_bundle,
        raw(wire),
        protocol=V.PROTOCOL_V332,
        applicability_contract=eligibility_contract(cites),
    )
    response = future_reply(bundle, cites)
    response["applicability"] = {
        "target_layer": "conditional_route",
        "conditional_route_support": "yes",
        "present_eligibility": "undetermined",
        "conditions": {
            "c000": {
                "status": "unknown",
                "uncertainty_ids": ["u001", "l000"],
                "reason": "Registration is missing.",
                "evidence_ids": cites["policy_text"] + cites["scenario"],
            },
        },
        "reason": "Try to avoid the actual eligibility question by reporting a route.",
        "evidence_ids": cites["policy_text"],
    }
    result = V.validate_review(bundle, raw(response))
    assert result["status"] == "invalid" and "code-owned target layer" in result["error"]


def test_v332_contract_conditions_need_policy_evidence_and_existing_uncertainties():
    answer_bundle, wire, cites = conditional_route_fixture()
    bad = route_contract(cites)
    bad["conditions"][0]["policy_evidence_ids"] = cites["scenario"]
    with pytest.raises(ValueError):
        V.prepare_review_bundle(
            answer_bundle, raw(wire), protocol=V.PROTOCOL_V332, applicability_contract=bad
        )
    bad = route_contract(cites)
    bad["conditions"][0]["uncertainty_ids"] = ["missing"]
    with pytest.raises(ValueError, match="unknown uncertainty"):
        V.prepare_review_bundle(
            answer_bundle, raw(wire), protocol=V.PROTOCOL_V332, applicability_contract=bad
        )


def test_v332_confirmation_rebinds_inherited_uncertainties_without_drifting_frame():
    answer_bundle, wire, cites = conditional_route_fixture()
    bundle = V.prepare_review_bundle(
        answer_bundle,
        raw(wire),
        protocol=V.PROTOCOL_V332,
        applicability_contract=route_contract(cites),
    )
    response = v332_route_reply(bundle, cites)
    response["applicability"]["conditional_route_support"] = "no"
    revision = V.prepare_revision_bundle(bundle, raw(response))
    assert (
        revision["request"]["applicability_contract"] == bundle["request"]["applicability_contract"]
    )
    confirmation = V.prepare_review_bundle(
        answer_bundle, raw(wire), revision_bundle=revision, protocol=V.PROTOCOL_V332
    )
    V.verify_review_bundle(confirmation)
    contract = confirmation["request"]["applicability_contract"]
    assert contract["conditions"][0]["uncertainty_ids"] == ["i_u000", "l000"]
    assert contract["conditions"][1]["uncertainty_ids"] == ["i_u001", "l001"]
    bad = copy.deepcopy(contract)
    bad["target_layer"] = "present_eligibility"
    with pytest.raises(ValueError, match="changed the frozen applicability contract"):
        V.prepare_review_bundle(
            answer_bundle,
            raw(wire),
            revision_bundle=revision,
            protocol=V.PROTOCOL_V332,
            applicability_contract=bad,
        )
