"""Release-boundary regressions for numeric proofs and historical revocations."""

import copy
import hashlib
import json

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v33 as prior
import test_commitment_repair_v35 as authoring
import test_commitment_repair_v36 as numeric

from bench import commitment_repair_v36 as v36
from bench import commitment_repair_v36_semantics as engine
from bench import commitment_repair_v37 as v37


@pytest.fixture(params=[v36, v37], ids=["v36", "v37"])
def wrapper(request, monkeypatch):
    monkeypatch.setattr(authoring, "repair", request.param)
    return request.param


def numeric_initial():
    return numeric.add_unused_numeric(authoring.initial(), ("Int",))


@pytest.mark.parametrize("shape", ["patch", "edit"])
def test_historical_revocation_blocks_reissuance_without_parent_certificate(
    tmp_path, wrapper, shape
):
    _, payload, first = authoring.prepared_repair(tmp_path, numeric_initial())
    certificate = first["certificate"]
    recipe = copy.deepcopy(certificate["body"]["engine_certificate"]["body"]["recipe"])
    raw = recipe if shape == "patch" else dict(authoring.edit(), reason=recipe["reason"])
    # This complete fresh validation can reconstruct the initial certificate;
    # omitting an inherited certificate must not bypass a known revocation.
    control = authoring.assess(payload, raw)
    assert control["answer"] == "yes", control
    assert control["certificate"]["sha256"] == certificate["sha256"]
    rejected = authoring.assess(payload, raw, revoked=[certificate["sha256"]])
    assert rejected["answer"] == "abstain", rejected
    assert not rejected.get("certificate") and not rejected.get("applied")
    assert rejected["disposition"] == "SUSPENDED_REVOKED_RELEASE"


@pytest.mark.parametrize("same_action", [False, True], ids=["historical", "same_action"])
def test_engine_cannot_issue_a_revoked_certificate(same_action):
    raw = numeric_initial()
    target = prior.sealed()
    first = engine.assess_initial(booking.PUBLIC, raw, sealed_target=target)
    certificate = first["certificate"]
    recipe = copy.deepcopy(certificate["body"]["recipe"])
    kwargs = dict(sealed_target=target)
    if same_action:
        recipe.update(
            intent="correct",
            defect_kind="source_scope",
            evidence=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
        )
        kwargs["certificate"] = certificate
    else:
        kwargs["revoked"] = [certificate["sha256"]]
    result = engine.assess(booking.PUBLIC, first["candidate"], recipe, **kwargs)
    assert result["answer"] == "abstain", result
    assert not result.get("certificate") and not result.get("applied")
    assert result["disposition"] == "SUSPENDED_REVOKED_RELEASE"


@pytest.mark.parametrize("shape", ["patch", "edit"])
def test_numeric_proof_replays_through_complete_repair_and_retention(tmp_path, wrapper, shape):
    _, payload, first = authoring.prepared_repair(tmp_path, numeric_initial())
    raw = authoring.patch_from_view(payload) if shape == "patch" else authoring.edit()
    result = authoring.assess(payload, raw)
    assert result["answer"] == "yes" and result["applied"], result
    assert result["candidate"] == first["candidate"]
    assert result["uncertainty_receipts"][0]["domain_kind"] == "full_declared_sort"
    wrapper.verify_certificate(
        booking.PUBLIC, result["candidate"], prior.sealed(), result["certificate"]
    )
    retained = authoring.assess(
        payload,
        dict(action="retain", certificate_sha256=result["certificate"]["sha256"]),
        certificate=result["certificate"],
    )
    assert retained["answer"] == "yes" and retained["certificate"] == result["certificate"]


@pytest.mark.parametrize("kind", ["source_rule", "source_scope", "target_meaning"])
def test_numeric_irrelevance_does_not_clear_semantic_uncertainty(kind):
    raw = numeric_initial()
    source = "question" if kind == "target_meaning" else "policy_text"
    uncertainty = dict(
        kind=kind,
        uncertainty_id="semantic_review",
        issue="The cited interpretation remains unresolved.",
        evidence=[dict(source=source, quote=booking.PUBLIC[source])],
    )
    if kind == "source_rule":
        uncertainty["affected_rule_ids"] = [raw["rules"][0]["rule_id"]]
    raw["uncertainties"].append(uncertainty)
    result = engine.assess_initial(booking.PUBLIC, raw, sealed_target=prior.sealed())
    assert result["answer"] == "abstain" and not result.get("certificate"), result
    receipts = {row["uncertainty_id"]: row for row in result["uncertainty_receipts"]}
    assert receipts["unused_numeric"]["result"] == "irrelevant_within_encoding"
    assert receipts["semantic_review"]["result"] == "unassessed"


@pytest.mark.parametrize("status", ["unknown", "budget_exhausted", "deadline_exhausted"])
def test_incomplete_numeric_proof_fails_closed(monkeypatch, status):
    monkeypatch.setattr(
        engine.old._RobustnessBudget, "check", lambda self, *terms: {"status": status}
    )
    result = engine.assess_initial(booking.PUBLIC, numeric_initial(), sealed_target=prior.sealed())
    assert result["answer"] == "abstain" and not result.get("certificate"), result
    receipt = result["uncertainty_receipts"][0]
    assert receipt["domain_kind"] == "full_declared_sort"
    assert receipt["result"] == "check_failed"
    assert receipt["robustness_checks"]["domain_nonempty"]["status"] == status


def test_many_numeric_records_share_one_finite_proof_budget():
    raw = numeric_initial()
    template = raw["uncertainties"][0]
    raw["uncertainties"] = []
    for index in range(22):
        symbol = f"numeric_context_{index}"
        raw["declarations"].append(
            dict(symbol_id=symbol, sort="Int", role="fact", description="Unreported context.")
        )
        raw["uncertainties"].append(
            dict(template, uncertainty_id=f"context_{index}", affected_symbol_ids=[symbol])
        )
    result = engine.assess_initial(booking.PUBLIC, raw, sealed_target=prior.sealed())
    assert result["answer"] == "abstain" and not result.get("certificate"), result
    receipt = result["uncertainty_receipts"][-1]
    assert receipt["result"] == "check_failed"
    assert receipt["robustness_budget"]["used_solver_checks"] == 64
    assert receipt["robustness_checks"]["pointwise_extension"]["status"] == "budget_exhausted"


def test_current_parent_revocation_survives_a_blocked_historical_successor(tmp_path, wrapper):
    _, payload, first = authoring.prepared_repair(tmp_path, numeric_initial())
    parent_certificate = first["certificate"]
    raw = copy.deepcopy(parent_certificate["body"]["engine_certificate"]["body"]["recipe"])
    raw.update(
        intent="correct",
        defect_kind="source_scope",
        reason="Review the cited source-scope interpretation.",
        evidence=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
    )
    inputs_before = copy.deepcopy((raw, parent_certificate))
    historical = authoring.assess(payload, raw)["certificate"]
    assert historical["sha256"] != parent_certificate["sha256"]

    result = authoring.assess(
        payload, raw, certificate=parent_certificate, revoked=[historical["sha256"]]
    )

    assert result["answer"] == "abstain" and not result.get("certificate"), result
    assert result["revoked_certificate_sha256"] == parent_certificate["sha256"]
    assert result["withheld_certificate_sha256"] == historical["sha256"]
    retained = authoring.assess(
        payload,
        dict(action="retain", certificate_sha256=parent_certificate["sha256"]),
        certificate=parent_certificate,
        revoked=[historical["sha256"], result["revoked_certificate_sha256"]],
    )
    assert retained["answer"] == "abstain" and not retained.get("certificate"), retained
    assert (raw, parent_certificate) == inputs_before


def test_engine_keeps_new_parent_revocation_when_historical_child_is_withheld():
    target = prior.sealed()
    first = engine.assess_initial(booking.PUBLIC, numeric_initial(), sealed_target=target)
    parent, parent_certificate = first["candidate"], first["certificate"]
    raw = copy.deepcopy(parent_certificate["body"]["recipe"])
    raw.update(
        intent="correct",
        defect_kind="source_scope",
        reason="Review the cited source-scope interpretation.",
        evidence=[dict(source="policy_text", quote=booking.PUBLIC["policy_text"])],
    )
    historical = engine.assess(booking.PUBLIC, parent, raw, sealed_target=target)["certificate"]
    assert historical["sha256"] != parent_certificate["sha256"]

    result = engine.assess(
        booking.PUBLIC,
        parent,
        raw,
        sealed_target=target,
        certificate=parent_certificate,
        revoked=[historical["sha256"]],
    )

    assert result["answer"] == "abstain" and not result.get("certificate"), result
    assert result["revoked_certificate_sha256"] == parent_certificate["sha256"]
    assert result["withheld_certificate_sha256"] == historical["sha256"]
    retained = engine.assess(
        booking.PUBLIC,
        parent,
        dict(action="retain", certificate_sha256=parent_certificate["sha256"]),
        sealed_target=target,
        certificate=parent_certificate,
        revoked=[historical["sha256"], result["revoked_certificate_sha256"]],
    )
    assert retained["answer"] == "abstain" and not retained.get("certificate"), retained


def test_initial_prepare_cannot_silently_ignore_revocation_state(tmp_path, wrapper):
    public, target, job = tmp_path / "public.json", tmp_path / "target.json", tmp_path / "job"
    public.write_text(json.dumps(booking.PUBLIC))
    target.write_text(json.dumps(prior.sealed()))
    with pytest.raises(ValueError, match="initial generation cannot inherit revocation"):
        wrapper.prepare(public, None, target, job, revoked=["f" * 64], development=True)
    assert not job.exists()


def test_initial_collection_rejects_rebound_unsupported_revocation_context(tmp_path, wrapper):
    public, target, job = tmp_path / "public.json", tmp_path / "target.json", tmp_path / "job"
    public.write_text(json.dumps(booking.PUBLIC))
    target.write_text(json.dumps(prior.sealed()))
    wrapper.prepare(public, None, target, job, development=True)
    request = json.loads((job / "request.json").read_bytes())
    request["payload"]["revoked"] = ["f" * 64]
    request["request_sha256"] = wrapper.digest(
        {k: v for k, v in request.items() if k != "request_sha256"}
    )
    request_bytes = wrapper.canonical(request)
    (job / "request.json").write_bytes(request_bytes)
    registration = json.loads((job / "registration.json").read_bytes())
    registration["request_bytes_sha256"] = hashlib.sha256(request_bytes).hexdigest()
    (job / "registration.json").write_bytes(wrapper.canonical(registration))
    (job / "response.json").write_text(json.dumps(numeric_initial()))
    with pytest.raises(ValueError, match="initial generation cannot inherit revocation"):
        wrapper.collect(job)
    assert not (job / "result.json").exists()
    assert not (job / "collect.lock").exists()
