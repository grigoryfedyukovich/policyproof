"""Isolated v3.9 profile-to-wrapper lifecycle; authored inputs, zero model calls."""

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import test_commitment_repair_v39_semantics as synthetic

from bench import commitment_repair_v39 as checkout_native
from bench import model_job_requests_v2 as checkout_adapter
from bench import policyproof_profiles_v2 as profiles

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "commitment-repair-034-v39"

# The child interpreter imports project implementation only from the verified
# runtime. Root test helpers author data before launch, never implementation for
# the child. Separate invocations also avoid an already-loaded checkout module.
WORKER = r"""
import hashlib
import json
import sys
from pathlib import Path

runtime, work = map(Path, sys.argv[1:3])
operation = sys.argv[3]
sys.path[:0] = [str(runtime), str(runtime / "backend"), str(runtime / "bench")]
from bench import commitment_repair_v39 as native
from bench import model_job_requests_v2 as jobs
from bench import source_fidelity_review_v3 as review

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def read(path):
    return native.v1._decode(Path(path).read_bytes())

def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(native.canonical(value))
    return path

def snapshot(directory):
    return {str(p.relative_to(directory)): sha(p)
            for p in directory.rglob("*") if p.is_file()}

def context(plan):
    return jobs.load_job_requests(**plan)

def dispatch(job, model=None, review_request=None, review_response=None):
    model = model or job / "request.json"
    plan = dict(native_job=str(job), native_request_path=str(job / "request.json"),
        model_request_path=str(model), expected_model_request_sha256=sha(model),
        expected_registration_sha256=sha(job / "registration.json"))
    if review_request is not None:
        plan.update(review_request_path=str(review_request), review_response_path=str(review_response))
    return plan

def packet(inputs, result):
    native.verify_certificate(inputs["public"], result["candidate"], inputs["target"],
                              result["certificate"])
    request = review.comparison_bundle(
        review.source_request(inputs["public"], inputs["target"]),
        candidate=result["candidate"], certificate=result["certificate"],
        observations=result["observations"], current_revocations=[])["request"]
    review._verify_comparison(request)
    return request

module_paths = dict(native=str(Path(native.__file__).resolve()),
    semantics=str(Path(native.core.__file__).resolve()), adapter=str(Path(jobs.__file__).resolve()),
    review_v3=str(Path(review.__file__).resolve()),
    review_v2=str(Path(review.previous.__file__).resolve()),
    review_v1=str(Path(review.previous.previous.__file__).resolve()),
    base=str(Path(native.v1.__file__).resolve()))
assert all(Path(path).is_relative_to(runtime) for path in module_paths.values())
inputs = read(work / "inputs.json")
initial_job = work / ("wrong-runtime" if operation == "prepare-rejection" else "initial")

if operation in {"prepare", "prepare-rejection"}:
    public, target = work / "public.json", work / "target.json"
    for path, value in ((public, inputs["public"]), (target, inputs["target"])):
        if path.exists():
            assert read(path) == value
        else:
            write(path, value)
    native.prepare(public, None, target, initial_job, development=True,
                   requested_model="synthetic-no-model-call")
    plan = dispatch(initial_job)
    plan_path = work / ("wrong-runtime-dispatch.json" if operation == "prepare-rejection" else "initial-dispatch.json")
    write(plan_path, plan)
    # This is an authored deterministic fixture, not a freshly generated reply.
    write(initial_job / "response.json", inputs["initial"])
    result = dict(phase=operation, source_identity=native.source_identity(),
                  request_sha256=sha(initial_job / "request.json"), dispatch_path=str(plan_path))
elif operation == "initial":
    plan = read(work / "initial-dispatch.json")
    first_raw = (initial_job / "response.json").read_bytes()
    collected = jobs.collect_job(context(plan), report_path=work / "initial-outcome.json")
    initial_result = collected.native_result
    assert collected.binary_review_eligible and collected.certificate_replayed
    assert initial_result["answer"] == "no" and initial_result["applied"]
    native._load_initial(initial_job, inputs["public"], initial_result["candidate"], inputs["target"])
    packet(inputs, initial_result)
    before = snapshot(initial_job)
    cached = jobs.collect_job(context(plan))
    assert cached.native_result == initial_result and snapshot(initial_job) == before
    assert (initial_job / "response.json").read_bytes() == first_raw
    assert (initial_job / "captured-response.json").read_bytes() == first_raw
    result = dict(phase=operation, answer=initial_result["answer"],
        binary_review_eligible=collected.binary_review_eligible,
        certificate_replayed=collected.certificate_replayed,
        rules=[r["rule_id"] for r in initial_result["candidate"]["rules"]],
        unknown=initial_result["uncertainty_receipts"][0], cached_bytes_unchanged=True,
        source_identity=native.source_identity())
else:
    assert operation in {"retain", "edit"}
    initial_result = read(initial_job / "result.json")
    initial_before = snapshot(initial_job)
    native._load_initial(initial_job, inputs["public"], initial_result["candidate"], inputs["target"])
    previous = packet(inputs, initial_result)
    evidence_id = next(c["citation_id"] for c in previous["citation_catalog"]
                       if c["source"] == "policy_text")
    judgment = dict(status="supported", evidence_ids=[evidence_id],
        reason="Synthetic fixture binding; no English-source truth assessment.",
        finding_ids=[], concern_ids=[])
    reply = dict(comparison_request_sha256=previous["request_sha256"],
        citation_catalog_sha256=previous["citation_catalog_sha256"], recommend_suspend=False,
        scenario_derivation=judgment, included_commitment_fidelity=judgment,
        source_translation_findings=[], interpretation_concerns=[])
    review.assess_recommendation(previous, reply)
    review_request = write(work / (operation + "-parent-review-request.json"), previous)
    review_response = write(work / (operation + "-parent-review-reply.json"), reply)
    parent = write(work / (operation + "-parent.json"), initial_result["candidate"])
    job = work / operation
    native.prepare(work / "public.json", parent, work / "target.json", job,
        initial_job=initial_job, certificate_path=initial_job / "certificate.json",
        development=True, requested_model="synthetic-no-model-call")
    inner = read(job / "request.json")
    wrapper = dict(protocol=jobs.WRAPPER_PROTOCOL,
        prompt="Follow native_request.prompt; source review is a fallible hypothesis.",
        schema=inner["schema"], native_request=inner,
        native_request_file_sha256=sha(job / "request.json"),
        source_review_context=dict(comparison_request_sha256=previous["request_sha256"],
            comparison_raw_sha256=sha(review_response), recommendation=reply,
            citation_catalog_sha256=previous["citation_catalog_sha256"],
            citation_catalog=previous["citation_catalog"],
            component_catalog=previous["component_catalog"],
            qualification="Synthetic source recommendation, not semantic certification."))
    wrapper["request_sha256"] = native.digest(wrapper)
    model = write(work / (operation + "-model-request.json"), wrapper)
    plan = dispatch(job, model, review_request, review_response)
    write(work / (operation + "-dispatch.json"), plan)
    response = (dict(action="retain", certificate_sha256=initial_result["certificate"]["sha256"])
        if operation == "retain" else dict(action="edit", intent="retain", defect_kind="none",
            reason="Revalidate without discarding either rule or the explicit unknown."))
    write(job / "response.json", response)
    raw = (job / "response.json").read_bytes()
    old_report = write(work / (operation + "-outcome-v1.json"),
                       {"error": "synthetic prior wrapper payload failure"})
    old_bytes = old_report.read_bytes()
    collected = jobs.collect_job(context(plan), report_path=work / (operation + "-outcome-v2.json"))
    child = collected.native_result
    assert collected.binary_review_eligible and collected.certificate_replayed
    assert child["answer"] == "no" and child["candidate"] == initial_result["candidate"]
    assert child["observations"] == initial_result["observations"]
    certificate_recipe = child["certificate"]["body"]["engine_certificate"]["body"]["recipe"]
    original_unknowns = native.Initial.model_validate(inputs["initial"]).model_dump(mode="json")["uncertainties"]
    assert certificate_recipe["uncertainties"] == original_unknowns
    child_request = packet(inputs, child)
    write(work / (operation + "-child-review-request.json"), child_request)
    assert child_request["historical_candidate"] == initial_result["candidate"]
    assert old_report.read_bytes() == old_bytes
    assert (job / "response.json").read_bytes() == raw == (job / "captured-response.json").read_bytes()
    before = snapshot(job)
    assert jobs.collect_job(context(plan)).native_result == child
    assert snapshot(job) == before and snapshot(initial_job) == initial_before
    result = dict(phase=operation, answer=child["answer"], applied=child["applied"],
        newly_validated=child["newly_validated"], binary_review_eligible=collected.binary_review_eligible,
        certificate_replayed=collected.certificate_replayed,
        retained_parent=collected.derived_outcome["retained_parent"],
        complete_rules_preserved=True, observations_preserved=True, typed_unknown_preserved=True,
        first_raw_and_cached_artifacts_preserved=True, old_report_preserved=True,
        source_identity=native.source_identity(),
        child_review_certificate_sha256=child_request["historical_certificate_sha256"],
        certificate_sha256=child["certificate"]["sha256"])
result["module_paths"] = module_paths
print(json.dumps(result))
"""


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def profile_workflow(tmp_path_factory):
    directory = tmp_path_factory.mktemp("v39-profile-integration")
    runtime, work, foreign = (directory / name for name in ("runtime", "work", "foreign"))
    work.mkdir()
    foreign.mkdir()
    profiles.materialize(PROFILE, runtime, repo_root=ROOT)
    public, initial, target = synthetic.numeric_case()
    (work / "inputs.json").write_text(
        json.dumps(dict(public=public, initial=initial, target=target)), encoding="utf-8"
    )
    worker = directory / "worker.py"
    worker.write_text(WORKER, encoding="utf-8")
    executable = Path(sys.executable).resolve()
    python = (sha(executable), stat.S_IMODE(executable.stat().st_mode))
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    def run(phase):
        profiles.verify_runtime(PROFILE, runtime, repo_root=ROOT)
        with tempfile.TemporaryDirectory(prefix="empty-bytecode-", dir=directory) as cache:
            completed = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-X",
                    f"pycache_prefix={cache}",
                    str(worker),
                    str(runtime),
                    str(work),
                    phase,
                ],
                cwd=foreign,
                env=env,
                capture_output=True,
                text=True,
            )
        assert completed.returncode == 0, (completed.stdout, completed.stderr)
        profiles.verify_runtime(PROFILE, runtime, repo_root=ROOT)
        assert (sha(executable), stat.S_IMODE(executable.stat().st_mode)) == python
        return json.loads(completed.stdout)

    prepared = run("prepare")
    return dict(
        directory=directory, runtime=runtime, work=work, run=run, prepared=prepared, python=python
    )


def test_checkout_adapter_rejects_the_other_runtime_before_native_collection(
    profile_workflow, monkeypatch
):
    ctx = profile_workflow
    prepared = ctx["run"]("prepare-rejection")
    assert prepared["source_identity"] != checkout_native.source_identity()
    plan = json.loads(Path(prepared["dispatch_path"]).read_text())
    assert not (ctx["work"] / "wrong-runtime/collection-start.json").exists()

    def forbidden(*args, **kwargs):
        pytest.fail("wrong-runtime job must fail before native.collect")

    monkeypatch.setattr(checkout_native, "collect", forbidden)
    with pytest.raises(ValueError, match="source or settings"):
        checkout_adapter.load_job_requests(**plan)
    assert not (ctx["work"] / "wrong-runtime/collection-start.json").exists()


@pytest.fixture(scope="module")
def collected_profile_initial(profile_workflow):
    ctx = profile_workflow
    result = ctx["run"]("initial")
    assert result["source_identity"] == ctx["prepared"]["source_identity"]
    return ctx, result


def test_profile_initial_uses_only_runtime_modules_and_keeps_unknown_count(
    collected_profile_initial,
):
    ctx, result = collected_profile_initial
    assert result["answer"] == "no" and result["binary_review_eligible"]
    assert result["certificate_replayed"] and result["cached_bytes_unchanged"]
    assert set(result["rules"]) == {"special_route", "ordinary_reading_0"}
    receipt = result["unknown"]
    assert receipt["result"] == "irrelevant_within_encoding"
    assert receipt["dependent_rule_ids"] == ["ordinary_reading_0"]
    assert receipt["joint_primitive_robustness"]["robustness_budget"]["used_solver_checks"] == 6
    assert all(
        Path(path).is_relative_to(ctx["runtime"]) for path in result["module_paths"].values()
    )


@pytest.mark.parametrize("action", ["retain", "edit"])
def test_profile_wrapped_repair_preserves_complete_program_and_child_review(
    collected_profile_initial, action
):
    ctx, initial = collected_profile_initial
    result = ctx["run"](action)
    assert result["source_identity"] == initial["source_identity"]
    assert result["answer"] == "no" and result["binary_review_eligible"]
    assert result["certificate_replayed"]
    assert result["complete_rules_preserved"] and result["observations_preserved"]
    assert result["typed_unknown_preserved"] and result["old_report_preserved"]
    assert result["first_raw_and_cached_artifacts_preserved"]
    assert result["child_review_certificate_sha256"] == result["certificate_sha256"]
    assert result["retained_parent"] == (action == "retain")
    assert result["applied"] == result["newly_validated"] == (action == "edit")
