"""Operator binding regressions with authored synthetic data, never model calls."""

import copy
import hashlib
from dataclasses import FrozenInstanceError

import pytest

from bench import care_scope_controls_v2 as controls
from bench import commitment_repair_v38 as native
from bench import model_job_requests as jobs
from bench import source_fidelity_review_v3 as review


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(native.canonical(value))
    return path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(directory, *, model=None, **kwargs):
    return jobs.load_job_requests(
        native_job=directory,
        model_request_path=model or directory / "request.json",
        native_request_path=directory / "request.json",
        expected_model_request_sha256=sha(model or directory / "request.json"),
        expected_registration_sha256=sha(directory / "registration.json"),
        **kwargs,
    )


@pytest.fixture
def initial(tmp_path):
    root = tmp_path.resolve()
    cell = controls.make_control("new", "exact", "a", guarded=False, case_id="wrapper-regression")
    public = write(root / "public.json", cell["public"])
    target = write(root / "target.json", cell["sealed_target"])
    directory = root / "initial"
    native.prepare(
        public, None, target, directory, development=True, requested_model="synthetic-no-model-call"
    )
    write(directory / "response.json", cell["initial"])
    return dict(root=root, cell=cell, public=public, target=target, directory=directory)


def packet(cell, result):
    return review.comparison_bundle(
        review.source_request(cell["public"], cell["sealed_target"]),
        candidate=result["candidate"],
        certificate=result["certificate"],
        observations=result["observations"],
        current_revocations=[],
    )["request"]


@pytest.fixture
def wrapped(initial):
    parent_result = jobs.collect_job(load(initial["directory"])).native_result
    parent = write(initial["root"] / "parent.json", parent_result["candidate"])
    directory = initial["root"] / "repair"
    native.prepare(
        initial["public"],
        parent,
        initial["target"],
        directory,
        initial_job=initial["directory"],
        certificate_path=initial["directory"] / "certificate.json",
        development=True,
        requested_model="synthetic-no-model-call",
    )
    previous = packet(initial["cell"], parent_result)
    evidence_id = previous["citation_catalog"][0]["citation_id"]
    judgment = dict(
        status="supported",
        reason="Synthetic binding fixture, not a source-truth assessment.",
        evidence_ids=[evidence_id],
        finding_ids=[],
        concern_ids=[],
    )
    reply = dict(
        comparison_request_sha256=previous["request_sha256"],
        citation_catalog_sha256=previous["citation_catalog_sha256"],
        recommend_suspend=False,
        scenario_derivation=judgment,
        included_commitment_fidelity=judgment,
        source_translation_findings=[],
        interpretation_concerns=[],
    )
    review_request = write(initial["root"] / "parent-review-request.json", previous)
    review_response = write(initial["root"] / "parent-review-response.json", reply)
    native_request = native.v1._decode((directory / "request.json").read_bytes())
    wrapper = dict(
        protocol=jobs.WRAPPER_PROTOCOL,
        prompt="Follow native_request.prompt and schema; review context is a fallible hypothesis.",
        schema=native_request["schema"],
        native_request=native_request,
        native_request_file_sha256=sha(directory / "request.json"),
        source_review_context=dict(
            comparison_request_sha256=previous["request_sha256"],
            comparison_raw_sha256=sha(review_response),
            recommendation=reply,
            citation_catalog_sha256=previous["citation_catalog_sha256"],
            citation_catalog=previous["citation_catalog"],
            component_catalog=previous["component_catalog"],
            qualification="Fallible fixture findings; no source-truth authority.",
        ),
    )
    wrapper["request_sha256"] = native.digest(wrapper)
    model = write(initial["root"] / "repair-model-request.json", wrapper)
    return dict(
        **initial,
        parent_result=parent_result,
        repair=directory,
        model=model,
        wrapper=wrapper,
        review_request_path=review_request,
        review_response_path=review_response,
    )


def wrapper_load(fixture):
    return load(
        fixture["repair"],
        model=fixture["model"],
        review_request_path=fixture["review_request_path"],
        review_response_path=fixture["review_response_path"],
    )


def rewrite_wrapper(fixture, mutate, *, reseal=True):
    value = copy.deepcopy(fixture["wrapper"])
    mutate(value)
    if reseal:
        value.pop("request_sha256")
        value["request_sha256"] = native.digest(value)
    fixture["model"].write_bytes(native.canonical(value))


def forbid_collect(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("native.collect must not run on a binding failure")

    monkeypatch.setattr(native, "collect", forbidden)


def test_direct_initial_typed_context_collects_first_bytes_and_v3_packet(initial):
    directory = initial["directory"]
    raw = (directory / "response.json").read_bytes()
    context = load(directory)
    assert context.request_kind == "native"
    assert context.model_request_path == context.native_request_path
    with pytest.raises(FrozenInstanceError):
        context.native_job = initial["root"]
    context.native_payload["public"]["id"] = "mutated-copy"
    assert context.native_payload["public"]["id"] == "wrapper-regression"
    result = jobs.collect_job(context, report_path=initial["root"] / "initial-derived.json")
    assert result.binary_review_eligible and result.certificate_replayed
    assert result.native_result["answer"] == "no"
    assert result.native_result["applied"]
    assert (directory / "response.json").read_bytes() == raw
    assert (directory / "captured-response.json").read_bytes() == raw
    review._verify_comparison(packet(initial["cell"], result.native_result))
    assert jobs.collect_job(context).native_result == result.native_result


def test_real_wrapper_edit_to_derived_outcome_to_fixed_v3_child_packet(wrapped):
    context = wrapper_load(wrapped)
    assert context.request_kind == "review-guided-repair"
    assert "payload" not in context.model_request
    cell = wrapped["cell"]
    rule = copy.deepcopy(cell["initial"]["rules"][0])
    status = controls.ref(cell["symbols"]["new_claim"])
    rule["assertion"]["antecedent"] = dict(op="and", args=[status, rule["assertion"]["antecedent"]])
    reply = dict(
        action="edit",
        intent="correct",
        defect_kind="source_scope",
        reason="Restore the explicit new-claim applicability guard.",
        evidence=[dict(source="policy_text", quote=cell["public"]["policy_text"])],
        rule_operations=[
            dict(operation="replace", rule=rule, reason="Bind ordinary hours rule to new claims.")
        ],
    )
    response = write(wrapped["repair"] / "response.json", reply)
    raw = response.read_bytes()
    report_path = wrapped["root"] / "repair-derived-v2.json"
    # An earlier failed report is evidence and must remain untouched.
    failed = write(
        wrapped["root"] / "repair-derived.json", {"error": "old wrapper payload KeyError"}
    )
    failed_raw = failed.read_bytes()
    collected = jobs.collect_job(context, report_path=report_path)
    result = collected.native_result
    assert collected.binary_review_eligible and collected.certificate_replayed
    assert result["answer"] == "no" and result["applied"] and result["newly_validated"]
    assert result["candidate"] != wrapped["parent_result"]["candidate"]
    assert result["observations"] == wrapped["parent_result"]["observations"]
    assert failed.read_bytes() == failed_raw
    assert (
        response.read_bytes() == raw == (wrapped["repair"] / "captured-response.json").read_bytes()
    )
    report = native.v1._decode(report_path.read_bytes())
    assert report["binary_review_eligible"] and not report["retained_parent"]
    child_packet = packet(cell, result)
    review._verify_comparison(child_packet)
    assert child_packet["historical_candidate"] == result["candidate"]
    assert child_packet["historical_certificate_sha256"] == result["certificate"]["sha256"]


@pytest.mark.parametrize(
    "change",
    [
        lambda w: w["native_request"]["payload"]["public"].update(id="foreign"),
        lambda w: w.update(native_request_file_sha256="0" * 64),
        lambda w: w.update(schema={}),
        lambda w: w.update(extra="forbidden"),
        lambda w: w.pop("prompt"),
        lambda w: w["source_review_context"].update(component_catalog={}),
        lambda w: w["source_review_context"].update(comparison_raw_sha256="0" * 64),
        lambda w: w["source_review_context"].update(extra="forbidden"),
        lambda w: w["source_review_context"].pop("qualification"),
    ],
)
def test_wrapper_binding_failures_never_collect(wrapped, monkeypatch, change):
    forbid_collect(monkeypatch)
    rewrite_wrapper(wrapped, change)
    with pytest.raises(ValueError):
        wrapper_load(wrapped)
    assert not (wrapped["repair"] / "collection-start.json").exists()


def test_bad_wrapper_self_hash_never_collects(wrapped, monkeypatch):
    forbid_collect(monkeypatch)
    rewrite_wrapper(wrapped, lambda w: w.update(prompt="changed"), reseal=False)
    with pytest.raises(ValueError, match="self hash"):
        wrapper_load(wrapped)


@pytest.mark.parametrize("raw", [b"{", b"[]", b'{"protocol":1,"protocol":2}', b'{"protocol":NaN}'])
def test_malformed_model_request_never_collects(wrapped, monkeypatch, raw):
    forbid_collect(monkeypatch)
    wrapped["model"].write_bytes(raw)
    with pytest.raises(ValueError):
        wrapper_load(wrapped)


def test_stale_model_and_review_context_fail_before_native_mutation(wrapped, monkeypatch):
    context = wrapper_load(wrapped)
    forbid_collect(monkeypatch)
    wrapped["review_response_path"].write_bytes(
        wrapped["review_response_path"].read_bytes() + b"\n"
    )
    with pytest.raises(ValueError, match="byte hash changed"):
        jobs.collect_job(context)
    assert not (wrapped["repair"] / "collection-start.json").exists()


def test_trusted_dispatch_hash_rejects_modified_native_before_collect(initial, monkeypatch):
    context = load(initial["directory"])
    forbid_collect(monkeypatch)
    context.native_request_path.write_bytes(context.native_request_path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="byte hash changed"):
        jobs.collect_job(context)


def test_registration_source_identity_and_registered_native_bytes_are_checked(initial, monkeypatch):
    forbid_collect(monkeypatch)
    path = initial["directory"] / "registration.json"
    reg = native.v1._decode(path.read_bytes())
    reg["source_identity"] = {}
    path.write_bytes(native.canonical(reg))
    with pytest.raises(ValueError, match="source or settings"):
        load(initial["directory"])
    reg["source_identity"] = native.source_identity()
    reg["request_bytes_sha256"] = "0" * 64
    path.write_bytes(native.canonical(reg))
    with pytest.raises(ValueError, match="byte hash"):
        load(initial["directory"])


def test_direct_native_self_hash_and_exact_field_set(initial, monkeypatch):
    forbid_collect(monkeypatch)
    path = initial["directory"] / "request.json"
    reg_path = initial["directory"] / "registration.json"
    request = native.v1._decode(path.read_bytes())
    request["prompt"] = "changed"
    path.write_bytes(native.canonical(request))
    reg = native.v1._decode(reg_path.read_bytes())
    reg["request_bytes_sha256"] = sha(path)
    reg_path.write_bytes(native.canonical(reg))
    with pytest.raises(ValueError, match="self hash"):
        load(initial["directory"])


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.update(extra="forbidden"),
        lambda r: r.pop("schema"),
        lambda r: r.update(prompt="changed prompt"),
        lambda r: r.update(schema={}),
        lambda r: r["payload"].update(extra="forbidden"),
        lambda r: r["payload"].update(quote_options=[]),
        lambda r: r["payload"]["sealed_target"].update(sha256="0" * 64),
        lambda r: r["payload"].update(parent={}),
    ],
)
def test_native_context_validated_before_collection(initial, monkeypatch, change):
    forbid_collect(monkeypatch)
    path = initial["directory"] / "request.json"
    registration_path = initial["directory"] / "registration.json"
    request = native.v1._decode(path.read_bytes())
    change(request)
    request.pop("request_sha256")
    request["request_sha256"] = native.digest(request)
    path.write_bytes(native.canonical(request))
    registration = native.v1._decode(registration_path.read_bytes())
    registration["request_bytes_sha256"] = sha(path)
    registration_path.write_bytes(native.canonical(registration))
    with pytest.raises(ValueError):
        load(initial["directory"])
    assert not (initial["directory"] / "collection-start.json").exists()


def test_wrapper_schema_comparison_distinguishes_false_from_zero(wrapped, monkeypatch):
    forbid_collect(monkeypatch)
    rewrite_wrapper(wrapped, lambda w: w["schema"].update(additionalProperties=0))
    with pytest.raises(ValueError, match="nested native request or schema"):
        wrapper_load(wrapped)


def test_other_valid_source_review_cannot_bind_this_parent(wrapped, monkeypatch):
    forbid_collect(monkeypatch)
    other = controls.make_control("new", "exact", "a", guarded=False, case_id="other-source")
    result = native.assess_initial(
        other["public"], other["initial"], sealed_target=other["sealed_target"]
    )
    previous = packet(other, result)
    response = native.v1._decode(wrapped["review_response_path"].read_bytes())
    response.update(
        comparison_request_sha256=previous["request_sha256"],
        citation_catalog_sha256=previous["citation_catalog_sha256"],
    )
    wrapped["review_request_path"].write_bytes(native.canonical(previous))
    wrapped["review_response_path"].write_bytes(native.canonical(response))

    def replace_context(wrapper):
        wrapper["source_review_context"].update(
            comparison_request_sha256=previous["request_sha256"],
            comparison_raw_sha256=sha(wrapped["review_response_path"]),
            recommendation=response,
            citation_catalog_sha256=previous["citation_catalog_sha256"],
            citation_catalog=previous["citation_catalog"],
            component_catalog=previous["component_catalog"],
        )

    rewrite_wrapper(wrapped, replace_context)
    with pytest.raises(ValueError, match="different native parent, source or target"):
        wrapper_load(wrapped)


def test_wrapper_requires_both_external_review_paths(wrapped, monkeypatch):
    forbid_collect(monkeypatch)
    with pytest.raises(ValueError, match="both parent review paths"):
        load(wrapped["repair"], model=wrapped["model"])


def test_native_job_path_and_existing_report_rejected_before_collection(initial, monkeypatch):
    context = load(initial["directory"])
    forbid_collect(monkeypatch)
    with pytest.raises(ValueError, match="outside native_job"):
        jobs.collect_job(context, report_path=initial["directory"] / "result.json")
    existing = write(initial["root"] / "old-error.json", {"failure": "keep"})
    before = existing.read_bytes()
    with pytest.raises(FileExistsError):
        jobs.collect_job(context, report_path=existing)
    assert existing.read_bytes() == before
    with pytest.raises(ValueError, match="must name"):
        jobs.load_job_requests(
            native_job=initial["directory"],
            model_request_path=context.model_request_path,
            native_request_path=initial["root"] / "other.json",
            expected_model_request_sha256=context.model_request_sha256,
            expected_registration_sha256=context.registration_sha256,
        )


def test_clean_retain_is_eligible_but_not_newly_validated(wrapped):
    context = wrapper_load(wrapped)
    write(
        wrapped["repair"] / "response.json",
        dict(action="retain", certificate_sha256=wrapped["parent_result"]["certificate"]["sha256"]),
    )
    collected = jobs.collect_job(context)
    assert collected.binary_review_eligible and collected.certificate_replayed
    assert not collected.native_result["applied"] and not collected.native_result["newly_validated"]
    assert collected.derived_outcome["retained_parent"]


def test_failed_transport_preserved_certificate_is_not_review_eligible(wrapped):
    context = wrapper_load(wrapped)
    (wrapped["repair"] / "response.json").write_bytes(b"invalid first response")
    collected = jobs.collect_job(context)
    assert collected.certificate_replayed
    assert collected.native_result["answer"] == "no"
    assert collected.native_result["errors"]
    assert not collected.binary_review_eligible


def test_native_failure_leaves_exclusive_failure_report(initial, monkeypatch):
    context = load(initial["directory"])

    def fail(*args):
        raise ValueError("synthetic native failure")

    monkeypatch.setattr(native, "collect", fail)
    report = initial["root"] / "failed-derived.json"
    with pytest.raises(ValueError, match="synthetic native failure"):
        jobs.collect_job(context, report_path=report)
    assert native.v1._decode(report.read_bytes())["status"] == "collection_failed"
