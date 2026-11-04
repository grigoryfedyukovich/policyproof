import json

import test_commitment_repair as fixture
import test_commitment_repair_v33 as prior

from bench import commitment_repair_v34 as repair


def test_prepared_request_exposes_roles_and_preserves_outcome_mode(tmp_path):
    public = tmp_path / "public.json"
    parent = tmp_path / "parent.json"
    target = tmp_path / "target.json"
    public.write_text(json.dumps(fixture.PUBLIC))
    parent.write_text(json.dumps(fixture.parent()))
    capsule = prior.sealed()
    capsule["target"]["identity"]["parts"][0]["mode"] = "approved_outcome"
    capsule = repair.evaluation.seal_target(fixture.PUBLIC, capsule["target"])
    target.write_text(json.dumps(capsule))
    job = tmp_path / "job"
    repair.prepare(public, parent, target, job, development=True)
    request = json.loads((job / "request.json").read_bytes())
    assert request["payload"]["sealed_target"] == capsule
    assert request["payload"]["symbol_roles"]["fact"] == ["member", "current"]
    assert request["payload"]["symbol_roles"]["decision"] == ["can_book"]
    assert "primitive_uncertainty" in request["payload"]["authoring_guidance"]
    result = repair.assess(
        fixture.PUBLIC, fixture.parent(), prior.proposal(), sealed_target=capsule
    )
    assert result["answer"] == "yes", result
    assert result["certificate"]["body"]["target_sha256"] == capsule["sha256"]


def test_nonfact_uncertainty_remains_rejected_with_new_guidance():
    raw = prior.proposal()
    raw["uncertainties"] = [
        dict(
            kind="primitive_fact",
            uncertainty_id="decision_is_not_fact",
            issue="An outcome is unknown.",
            affected_symbol_ids=["can_book"],
            missingness="not_supplied",
        )
    ]
    result = repair.assess(fixture.PUBLIC, fixture.parent(), raw, sealed_target=prior.sealed())
    assert result["answer"] == "abstain"
    assert result["uncertainty_receipts"][0]["result"] == "check_failed"
    assert "non-fact" in result["uncertainty_receipts"][0]["reason"]
