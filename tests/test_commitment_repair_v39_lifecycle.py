"""Direct v3.9 CLI lifecycle controls; authored synthetic data, no model calls.

The added policy sentence literally states numeric reflexivity. It deliberately
references the unknown tally without deciding booking, so admission exercises
the new full-sort path rather than only v3.8's unused-symbol path. No historical
experiment artifacts or profile materialization are required.
"""

import copy
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import test_commitment_repair as booking
import test_commitment_repair_v33 as target_fixture
import test_commitment_repair_v36 as numeric_fixture

from bench import commitment_repair_v38 as historical
from bench import commitment_repair_v39 as native

ROOT = Path(__file__).resolve().parents[1]
POLICY_ID = "referenced-numeric-full-sort-robustness-v1"
TALLY_POLICY = "For audit context, the unreported integer tally is equal to itself."


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def snapshot(directory):
    return {str(p.relative_to(directory)): sha(p) for p in directory.rglob("*") if p.is_file()}


def write_json(path, value):
    raw = native.canonical(value)
    with path.open("xb") as stream:
        stream.write(raw)


def referenced_numeric_case():
    public = copy.deepcopy(booking.PUBLIC)
    public["policy_text"] += " " + TALLY_POLICY
    public["scenario"] += " No value is supplied for the audit tally."
    raw = numeric_fixture.add_unused_numeric(numeric_fixture.base_initial(), ("Int",))
    raw["rules"].append(
        dict(
            rule_id="unreported_tally_reflexivity",
            assertion=dict(
                op="eq",
                left=booking.ref("unused_numeric_0"),
                right=booking.ref("unused_numeric_0"),
            ),
            evidence=[dict(source="policy_text", quote=TALLY_POLICY)],
        )
    )
    raw["uncertainties"][0]["context"] = [
        dict(source="scenario", quote="No value is supplied for the audit tally.")
    ]
    return public, target_fixture.sealed(public), raw


@pytest.fixture(scope="module", autouse=True)
def preserve_historical_sources_and_python():
    executable = Path(sys.executable).resolve()
    before = (sha(executable), stat.S_IMODE(executable.stat().st_mode))
    historical_identity = historical.source_identity()
    yield
    assert (sha(executable), stat.S_IMODE(executable.stat().st_mode)) == before
    assert historical.source_identity() == historical_identity


@pytest.fixture(scope="module")
def collected_initial(tmp_path_factory):
    directory = tmp_path_factory.mktemp("v39-direct-lifecycle")
    foreign = directory / "foreign"
    foreign.mkdir()
    public, target, initial = referenced_numeric_case()
    public_path, target_path = directory / "public.json", directory / "target.json"
    write_json(public_path, public)
    write_json(target_path, target)
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [sys.executable, "-B", str(ROOT / "bench/commitment_repair_v39.py")]

    def run(*args, succeeds=True):
        completed = subprocess.run(
            [*command, *map(str, args)], cwd=foreign, env=env, capture_output=True, text=True
        )
        if not succeeds:
            assert completed.returncode == 2, (completed.stdout, completed.stderr)
            return completed.stderr
        assert completed.returncode == 0, completed.stderr
        return json.loads(completed.stdout)

    def prepare_initial(name):
        job = directory / name
        run(
            "prepare",
            "--initial",
            "--public",
            public_path,
            "--target",
            target_path,
            "--out",
            job,
            "--development",
            "--requested-model",
            "synthetic-no-model-call",
        )
        return job

    job = prepare_initial("initial")
    write_json(job / "response.json", initial)
    first = run("collect", "--out", job)
    assert first["answer"] == "yes" and first["applied"], first
    parent_path = directory / "parent.json"
    write_json(parent_path, first["candidate"])

    def prepare_repair(name, *, revoked=(), succeeds=True):
        repair = directory / name
        arguments = [
            "prepare",
            "--public",
            public_path,
            "--parent",
            parent_path,
            "--target",
            target_path,
            "--initial-job",
            job,
            "--certificate",
            job / "certificate.json",
            "--out",
            repair,
            "--development",
            "--requested-model",
            "synthetic-no-model-call",
        ]
        for certificate_sha in revoked:
            arguments.extend(("--revoked", certificate_sha))
        result = run(*arguments, succeeds=succeeds)
        return repair, result

    return dict(
        directory=directory,
        run=run,
        public=public,
        target=target,
        initial=initial,
        prepare_initial=prepare_initial,
        prepare_repair=prepare_repair,
        job=job,
        first=first,
        identity=run("identity"),
    )


def test_foreign_cwd_initial_binds_new_policy_and_replays_without_asserting_count(
    collected_initial,
):
    ctx = collected_initial
    first = ctx["first"]
    request = json.loads((ctx["job"] / "request.json").read_bytes())
    assert request["prompt"] == historical.INITIAL_PROMPT == native.INITIAL_PROMPT
    assert request["schema"] == historical.Initial.model_json_schema()
    assert native.REPLY.json_schema() == historical.REPLY.json_schema()
    assert first["errors"] == [] and first["newly_validated"]
    assert {rule["rule_id"] for rule in first["candidate"]["rules"]} == {
        "booking",
        "unreported_tally_reflexivity",
    }
    assert all(
        "unused_numeric_0" not in native.v1.refs(observation["assertion"])
        for observation in first["observations"]
    )
    receipt = first["uncertainty_receipts"][0]
    assert receipt["domain_kind"] == "full_declared_sort"
    assert receipt["result"] == "irrelevant_within_encoding"
    assert receipt["dependent_rule_ids"] == ["unreported_tally_reflexivity"]
    assert receipt["robustness_budget"]["used_solver_checks"] == 6
    assert receipt["joint_primitive_robustness"]["result"] == "irrelevant_within_encoding"
    assert receipt["joint_primitive_robustness"]["affected_symbol_ids"] == ["unused_numeric_0"]

    identity = ctx["identity"]
    assert identity["validation_policy"]["policy_id"] == POLICY_ID
    assert identity != historical.source_identity()
    assert all(
        identity["files"][name] == digest
        for name, digest in historical.source_identity()["files"].items()
    )
    for name in ("bench/commitment_repair_v39.py", "bench/commitment_repair_v39_semantics.py"):
        assert identity["files"][name] == sha(ROOT / name)
    assert first["certificate"]["body"]["source_identity"] == identity
    native.verify_certificate(
        ctx["public"], first["candidate"], ctx["target"], first["certificate"]
    )

    before = snapshot(ctx["job"])
    assert ctx["run"]("collect", "--out", ctx["job"]) == first
    assert snapshot(ctx["job"]) == before


def test_retain_and_typed_noop_edit_preserve_original_rules_observations_and_unknown(
    collected_initial,
):
    ctx = collected_initial
    first = ctx["first"]
    original_files = snapshot(ctx["job"])
    retain_job, _ = ctx["prepare_repair"]("retain")
    request = json.loads((retain_job / "request.json").read_bytes())
    assert request["prompt"] == historical.REPAIR_PROMPT == native.REPAIR_PROMPT
    assert request["schema"] == historical.REPLY.json_schema()
    write_json(
        retain_job / "response.json",
        dict(action="retain", certificate_sha256=first["certificate"]["sha256"]),
    )
    retained = ctx["run"]("collect", "--out", retain_job)
    assert retained["answer"] == "yes" and retained["answer_origin"] == "parent_preserved"
    assert not retained["applied"] and not retained["newly_validated"]
    assert retained["candidate"] == first["candidate"]
    assert retained["certificate"] == first["certificate"]
    assert ctx["run"]("collect", "--out", retain_job) == retained

    edit_job, _ = ctx["prepare_repair"]("typed-noop-edit")
    write_json(
        edit_job / "response.json",
        dict(
            action="edit",
            intent="retain",
            defect_kind="none",
            reason="Revalidate without discarding any authored commitment.",
        ),
    )
    edited = ctx["run"]("collect", "--out", edit_job)
    assert edited["answer"] == "yes" and edited["applied"] and edited["newly_validated"], edited
    assert edited["errors"] == []
    assert edited["candidate"] == first["candidate"]
    assert edited["observations"] == first["observations"]
    assert edited["uncertainty_receipts"][0]["result"] == "irrelevant_within_encoding"
    native.verify_certificate(
        ctx["public"], edited["candidate"], ctx["target"], edited["certificate"]
    )
    assert snapshot(ctx["job"]) == original_files


def test_cited_suspension_and_revocation_withhold_the_exact_new_certificate(collected_initial):
    ctx = collected_initial
    certificate = ctx["first"]["certificate"]
    job, _ = ctx["prepare_repair"]("suspend")
    write_json(
        job / "response.json",
        dict(
            action="suspend",
            defect_kind="source_semantics",
            reason="Request source-scope review.",
            evidence=[dict(source="policy_text", quote=TALLY_POLICY)],
        ),
    )
    suspended = ctx["run"]("collect", "--out", job)
    assert suspended["answer"] == "abstain"
    assert suspended["revoked_certificate_sha256"] == certificate["sha256"]
    assert not suspended.get("certificate")
    assert ctx["run"]("collect", "--out", job) == suspended
    rejected_job, error = ctx["prepare_repair"](
        "revoked-retain", revoked=[certificate["sha256"]], succeeds=False
    )
    assert "suspended" in error
    assert not rejected_job.exists()
    with pytest.raises(ValueError, match="suspended"):
        native.verify_certificate(
            ctx["public"],
            ctx["first"]["candidate"],
            ctx["target"],
            certificate,
            revoked=[certificate["sha256"]],
        )


@pytest.mark.parametrize(
    ("filename", "message"),
    [
        ("response.json", "completed result or binding changed"),
        ("captured-response.json", "first capture changed"),
        ("parsed-response.json", "intermediate artifact changed"),
    ],
)
def test_cached_collection_rejects_changed_first_response_capture_or_artifact(
    collected_initial, tmp_path, filename, message
):
    ctx = collected_initial
    job = tmp_path / "copied-initial"
    shutil.copytree(ctx["job"], job)
    (job / filename).write_bytes((job / filename).read_bytes() + b"\n")
    before = snapshot(job)
    error = ctx["run"]("collect", "--out", job, succeeds=False)
    assert message in error
    assert snapshot(job) == before
    assert not (job / "collect.lock").exists()


def test_request_byte_tamper_fails_before_first_capture(collected_initial):
    ctx = collected_initial
    job = ctx["prepare_initial"]("tampered-request")
    write_json(job / "response.json", ctx["initial"])
    request = job / "request.json"
    request.write_bytes(request.read_bytes() + b"\n")
    before = snapshot(job)
    error = ctx["run"]("collect", "--out", job, succeeds=False)
    assert "registered request changed" in error
    assert snapshot(job) == before
    assert not (job / "captured-response.json").exists()
    assert not (job / "collection-start.json").exists()
    assert not (job / "result.json").exists()


def test_v38_certificate_still_replays_and_cross_version_certificates_fail(collected_initial):
    ctx = collected_initial
    target = target_fixture.sealed()
    old = historical.assess_initial(
        booking.PUBLIC, numeric_fixture.base_initial(), sealed_target=target
    )
    assert old["answer"] == "yes" and old["applied"] and old["errors"] == []
    historical.verify_certificate(booking.PUBLIC, old["candidate"], target, old["certificate"])
    with pytest.raises(ValueError, match="source/binding"):
        native.verify_certificate(booking.PUBLIC, old["candidate"], target, old["certificate"])
    with pytest.raises(ValueError, match="source/binding"):
        historical.verify_certificate(
            ctx["public"], ctx["first"]["candidate"], ctx["target"], ctx["first"]["certificate"]
        )
