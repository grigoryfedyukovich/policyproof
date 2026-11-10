import copy
import json

import pytest

from bench import answer_specific_policy_qualification_v32 as Q
from bench import answer_specific_prediction as P
from bench import answer_specific_reference_v3 as T
from bench import answer_specific_revalidation_v33 as V


def raw(value):
    return json.dumps(value).encode()


def fixture():
    public = {
        "id": "prediction-control",
        "policy_text": "Registered members may apply. Application fees do not change permission.",
        "question": "May I apply?",
        "scenario": "I am registered. The application fee is unknown.",
    }
    req = T.prepare_target_request(public)
    ids = {
        s: [c["citation_id"] for c in req["citation_catalog"] if c["source"] == s]
        for s in ("policy_text", "question", "scenario")
    }
    target = {
        "yes_means": "The questioner may apply.",
        "answer_mode": "permission_to_apply",
        "quantifier": "individual",
        "time": "Now",
        "scope": "Permission to apply, not approval",
        "explicit_conditions": [],
        "question_evidence_ids": ids["question"],
        "context_evidence_ids": ids["scenario"],
    }
    bound = T.validate_target_qualification(
        req,
        raw(
            {
                "target": target,
                "source_justification": "Literal permission to apply.",
                "policy_evidence_ids": ids["policy_text"],
                "limitations": [],
            }
        ),
    )
    assert bound["status"] == "valid"
    ab = Q.prepare_answer_bundle(req, bound)
    answer = {
        "answer": "yes",
        "grounds": [
            {
                "kind": "source_rule",
                "claim": "Registered members may apply.",
                "evidence_ids": ids["policy_text"],
            },
            {
                "kind": "observed_fact",
                "claim": "The questioner is registered.",
                "evidence_ids": ids["scenario"],
            },
            {
                "kind": "inference",
                "claim": "The questioner may apply.",
                "evidence_ids": ids["policy_text"] + ids["scenario"],
            },
        ],
        "decisive_ground_indices": [0, 1, 2],
        "rationale": "Registration permits the application.",
        "uncertainties": [],
    }
    return ab, answer, ids


def clear_audit(bundle, ids):
    req = bundle["request"]
    return {
        "target_coverage": {
            k: {
                "status": "covered",
                "ground_ids": ["g002"],
                "reason": "The inference covers the full field.",
                "evidence_ids": ids["policy_text"] + ids["question"],
            }
            for k in V.TARGET_FIELDS
        },
        "commitment_fidelity": {
            key: {
                "status": "supported",
                "reason": "Supported by the cited source domain.",
                "evidence_ids": ids["scenario"]
                if item["kind"] == "observed_fact"
                else ids["policy_text"],
            }
            for key, item in req["commitment_catalog"].items()
        },
        "uncertainty_effects": {},
        "new_uncertainties": [],
    }


def test_estimate_preserves_inputs_and_uses_a_distinct_actual_request():
    ab, answer, _ = fixture()
    bundle = P.prepare_estimate_bundle(ab)
    assert bundle["request"]["protocol"] == P.PROTOCOL
    for key in (
        "public",
        "citation_catalog",
        "literal_target",
        "source_snapshot_identity",
        "target_request_sha256",
        "target_raw_sha256",
    ):
        assert bundle["request"][key] == ab["request"][key]
    validated = P.validate_estimate(bundle, raw(answer))
    assert validated["status"] == "valid"
    assert validated["request_sha256"] == bundle["request"]["request_sha256"]
    assert validated["derived_answer_request_sha256"] == ab["request"]["request_sha256"]
    assert validated["request_sha256"] != validated["derived_answer_request_sha256"]
    assert validated["native_parent"]["raw_sha256"] == validated["raw_sha256"]
    assert not validated["semantic_truth_verified"]


@pytest.mark.parametrize(
    "bad", ["abstain", "malformed", "envelope", "wrong_domain", "reinterpretation"]
)
def test_estimate_failures_are_not_adapted_to_binary_predictions(bad):
    ab, answer, ids = fixture()
    bundle = P.prepare_estimate_bundle(ab)
    if bad == "abstain":
        answer["answer"] = "abstain"
    if bad == "wrong_domain":
        answer["grounds"][0]["evidence_ids"] = ids["scenario"]
    if bad == "reinterpretation":
        answer["interpretation"] = {"yes_means": "An easier claim."}
    response = (
        b"malformed"
        if bad == "malformed"
        else raw({"response": answer})
        if bad == "envelope"
        else raw(answer)
    )
    assert P.validate_estimate(bundle, response)["status"] == "invalid"
    observed = P.observe_prediction(ab, response, None, estimate_bundle=bundle)
    assert observed["prediction"] is None and observed["prediction_status"] == "invalid"
    assert observed["audit_status"] == "not_eligible"


def test_estimate_origin_survives_independent_audit_without_disclosing_arm():
    ab, answer, ids = fixture()
    estimate = P.prepare_estimate_bundle(ab)
    audit = V.prepare_review_bundle(ab, raw(answer), estimate_bundle=estimate)
    V.verify_review_bundle(audit)
    assert audit["request"]["protocol"] == V.PROTOCOL_V331
    assert audit["request"]["answer_origin_request_sha256"] == estimate["request"]["request_sha256"]
    assert "estimate_bundle" not in audit["request"]
    assert "prediction_policy" not in audit["request"]
    observed = P.observe_prediction(
        ab, raw(answer), raw(clear_audit(audit, ids)), estimate_bundle=estimate
    )
    assert observed["prediction"] == "yes" and observed["source_review_complete"]
    assert not observed["semantic_truth_verified"]
    with pytest.raises(ValueError, match="reconsideration"):
        V.prepare_revision_bundle(audit, raw(clear_audit(audit, ids)))
    with pytest.raises(ValueError, match="does not select"):
        V.select_answer(audit, raw(clear_audit(audit, ids)))


@pytest.mark.parametrize("kind", ["invalid", "missing", "unresolved", "defect"])
def test_audit_outcome_never_changes_the_stored_prediction(kind):
    ab, answer, ids = fixture()
    estimate = P.prepare_estimate_bundle(ab)
    audit = V.prepare_review_bundle(ab, raw(answer), estimate_bundle=estimate)
    reply = clear_audit(audit, ids)
    if kind == "unresolved":
        reply["target_coverage"]["scope"]["status"] = "unresolved"
    if kind == "defect":
        reply["commitment_fidelity"]["rationale"]["status"] = "unsupported"
    response = b"invalid" if kind == "invalid" else None if kind == "missing" else raw(reply)
    observed = P.observe_prediction(ab, raw(answer), response, estimate_bundle=estimate)
    assert observed["prediction"] == "yes"
    assert not observed["source_review_complete"]
    if kind == "invalid":
        assert observed["audit_status"] == "invalid"
    if kind == "missing":
        assert observed["audit_status"] == "missing"
    if kind == "defect":
        assert observed["audit_assessment"]["action"] == "reconsider"


def test_missing_initial_is_recorded_without_fabricating_reply_bytes():
    ab, _, _ = fixture()
    observed = P.observe_prediction(ab, None, None)
    assert observed["prediction"] is None and observed["prediction_raw_sha256"] is None
    assert observed["prediction_status"] == "missing"
    with pytest.raises(ValueError, match="missing prediction"):
        P.observe_prediction(ab, None, b"audit")


def test_foreign_or_rehashed_origins_and_conflicting_origin_types_fail():
    ab, answer, _ = fixture()
    estimate = P.prepare_estimate_bundle(ab)
    altered = copy.deepcopy(estimate)
    altered["request"]["literal_target"]["yes_means"] = "A different claim."
    altered["request"] = Q.legacy._seal(
        {k: v for k, v in altered["request"].items() if k != "request_sha256"}
    )
    altered = Q.legacy._seal({k: v for k, v in altered.items() if k != "request_sha256"})
    with pytest.raises(ValueError, match="binding"):
        V.prepare_review_bundle(ab, raw(answer), estimate_bundle=altered)
    with pytest.raises(ValueError, match="conflicting"):
        V.prepare_review_bundle(ab, raw(answer), estimate_bundle=estimate, revision_bundle={})
    with pytest.raises(ValueError, match="V3.3.1"):
        V.prepare_review_bundle(ab, raw(answer), estimate_bundle=estimate, protocol=V.PROTOCOL)


def test_default_ordinary_bundle_does_not_gain_an_estimate_field():
    ab, answer, _ = fixture()
    bundle = V.prepare_review_bundle(ab, raw(answer), protocol=V.PROTOCOL_V331)
    assert "estimate_bundle" not in bundle
    assert bundle["request"]["answer_origin_request_sha256"] == ab["request"]["request_sha256"]
    V.verify_review_bundle(bundle)


def test_metrics_count_risk_and_operational_attrition_without_audit_vetoes():
    def observation(prediction, audit="valid"):
        return {
            "prediction": prediction,
            "prediction_status": "valid" if prediction else "invalid",
            "audit_status": audit,
            "source_review_complete": False,
        }

    ordinary = {
        "gain": observation("abstain"),
        "loss": observation("no"),
        "repair": observation("yes"),
        "operation": observation(None),
    }
    estimates = {
        "gain": observation("yes", "invalid"),
        "loss": observation("yes"),
        "repair": observation("no"),
        "operation": observation("no", "missing"),
    }
    report = P.compare_predictions(
        ordinary, estimates, {"gain": "yes", "loss": "no", "repair": "no", "operation": "yes"}
    )
    assert report["arms"]["ordinary"]["operational"] == 1
    assert report["arms"]["estimate"] == {
        "TP": 1,
        "TN": 1,
        "FP": 1,
        "FN": 1,
        "abstain": 0,
        "operational": 0,
        "audit_invalid": 1,
        "audit_missing": 1,
        "source_review_complete": 0,
    }
    assert report["transitions"]["additional_correct"] == ["gain", "repair"]
    assert report["transitions"]["new_wrong_binary"] == ["loss", "operation"]
    assert report["transitions"]["correct_losses"] == ["loss"]
    assert report["transitions"]["abstain_to_correct"] == ["gain"]
    with pytest.raises(ValueError, match="denominators"):
        P.compare_predictions(ordinary, {}, {})
    with pytest.raises(ValueError, match="yes/no"):
        P.compare_predictions(
            {"gain": ordinary["gain"]}, {"gain": estimates["gain"]}, {"gain": "undetermined"}
        )
