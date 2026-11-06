import copy
import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import test_commitment_repair as fixture
import test_commitment_repair_v33 as new_fixture

from bench import commitment_repair_v37 as previous_authoring
from bench import policyproof_profiles as profiles
from bench import repair_evaluation_v2 as evaluation

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "commitment-repair-034-v38"
ADDED = {"bench/commitment_repair_v38_semantics.py", "bench/commitment_repair_v38.py"}
POLICY_ID = "conjunctive-observation-atom-linkage-v1"


def test_registered_grouping_overlay_preserves_every_v37_inventory_entry():
    previous = profiles.profile_info("commitment-repair-034-v37", repo_root=ROOT)
    assert (
        previous["inventory_sha256"]
        == "b35fa2a5e4121b5459d4e0c1f0d433c0d10e1281871525513831492e5d1b9cc9"
    )
    current = profiles.profile_info(PROFILE, repo_root=ROOT)
    old = {row["path"]: row for row in previous["files"]}
    new = {row["path"]: row for row in current["files"]}
    assert set(new) - set(old) == ADDED
    assert all(new[name] == value for name, value in old.items())

    manifest_path = ROOT / "profiles/additions/commitment-repair-v38-manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    archive_path = ROOT / "profiles/additions/commitment-repair-v38.zip"
    assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == manifest["archive_sha256"]
    assert {row["path"] for row in manifest["files"]} == ADDED
    with zipfile.ZipFile(archive_path) as archive:
        assert set(archive.namelist()) == ADDED
        for name in archive.namelist():
            assert archive.read(name) == (ROOT / name).read_bytes()
            member = archive.getinfo(name)
            assert member.external_attr >> 16 == 0o100644
            assert member.date_time == (2026, 11, 5, 0, 0, 0)


@pytest.fixture
def collected_grouped_initial(tmp_path):
    runtime = tmp_path / "runtime"
    profiles.materialize(PROFILE, runtime, repo_root=ROOT)
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    public, target = tmp_path / "public.json", tmp_path / "target.json"
    public.write_text(json.dumps(fixture.PUBLIC))
    target.write_text(json.dumps(new_fixture.sealed()))
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [sys.executable, "-B", str(runtime / "bench/commitment_repair_v38.py")]

    def run(*args, succeeds=True):
        completed = subprocess.run(
            [*command, *map(str, args)], cwd=foreign, env=env, capture_output=True, text=True
        )
        if not succeeds:
            assert completed.returncode != 0, completed.stdout
            return completed.stderr
        assert completed.returncode == 0, completed.stderr
        return json.loads(completed.stdout)

    job = tmp_path / "initial"
    run(
        "prepare",
        "--initial",
        "--public",
        public,
        "--target",
        target,
        "--out",
        job,
        "--development",
        "--requested-model",
        "synthetic-no-model-call",
    )
    initial_request = json.loads((job / "request.json").read_bytes())
    assert initial_request["prompt"] == previous_authoring.INITIAL_PROMPT
    identity = run("identity")
    args_path = tmp_path / "args.json"
    args_path.write_text(json.dumps(dict(model="synthetic-no-model-call")))
    ledger = evaluation.DispatchLedger(tmp_path / "dispatch")
    ledger.create(
        [dict(tag="initial", request=job / "request.json", args=args_path)],
        identity,
        diagnostic=True,
    )
    ledger.reserve("initial", identity)
    raw = new_fixture.proposal()
    initial = {k: raw[k] for k in ("rules", "observations", "queries", "outputs", "interpretation")}
    initial.update(action="initial", declarations=fixture.parent()["declarations"])
    initial["declarations"].append(
        dict(symbol_id="sky_clear", sort="Bool", role="fact", description="The sky is clear.")
    )
    initial["observations"][0].update(
        assertion=fixture.both(fixture.ref("member"), fixture.ref("sky_clear")),
        evidence=[dict(source="scenario", quote=fixture.PUBLIC["scenario"])],
        interpretation="The questioner reports membership and clear sky together.",
    )
    (job / "response.json").write_text(json.dumps(initial))
    ledger.finish("initial", job / "response.json")
    first = run("collect", "--out", job)
    assert first["answer"] == "yes", first
    assert ledger.verify_collection("initial", first)
    assert ledger.complete()["evaluation_complete"]
    assert run("collect", "--out", job) == first
    parent = tmp_path / "parent.json"
    parent.write_text(json.dumps(first["candidate"]))

    def prepare_repair(
        name, *, public_path=public, target_path=target, certificate=None, revoked=(), succeeds=True
    ):
        repair_job = tmp_path / name
        args = [
            "prepare",
            "--public",
            public_path,
            "--parent",
            parent,
            "--target",
            target_path,
            "--initial-job",
            job,
            "--certificate",
            certificate or job / "certificate.json",
            "--out",
            repair_job,
            "--development",
            "--requested-model",
            "synthetic-no-model-call",
        ]
        for sha in revoked:
            args.extend(("--revoked", sha))
        result = run(*args, succeeds=succeeds)
        return repair_job, result

    return dict(
        run=run,
        prepare_repair=prepare_repair,
        first=first,
        identity=identity,
        initial=initial,
        job=job,
        runtime=runtime,
        tmp_path=tmp_path,
    )


def test_foreign_cwd_grouped_initial_retains_citations_and_native_repair_replays(
    collected_grouped_initial,
):
    ctx = collected_grouped_initial
    first, identity = ctx["first"], ctx["identity"]
    assert identity["validation_policy"]["policy_id"] == POLICY_ID
    for name in ADDED:
        assert identity["files"][name] == hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
    certificate = first["certificate"]
    assert certificate["body"]["source_identity"] == identity
    engine = certificate["body"]["engine_certificate"]["body"]
    assert engine["validation_policy"]["policy_id"] == POLICY_ID
    assert engine["observations"] == first["observations"]
    grouped = first["observations"][0]
    assert grouped["assertion"]["op"] == "and"
    assert {node["symbol_id"] for node in grouped["assertion"]["args"]} == {"member", "sky_clear"}
    assert grouped["evidence"] == ctx["initial"]["observations"][0]["evidence"]
    assert first["observation_projection_receipt"]

    repair_job, _ = ctx["prepare_repair"]("retain")
    repair_request = json.loads((repair_job / "request.json").read_bytes())
    assert repair_request["prompt"] == previous_authoring.REPAIR_PROMPT
    (repair_job / "response.json").write_text(
        json.dumps(dict(action="retain", certificate_sha256=certificate["sha256"]))
    )
    retained = ctx["run"]("collect", "--out", repair_job)
    assert retained["answer"] == "yes", retained
    assert retained["answer_origin"] == "parent_preserved"
    assert retained["candidate"] == first["candidate"]
    assert ctx["run"]("collect", "--out", repair_job) == retained
    assert profiles.verify_runtime(PROFILE, ctx["runtime"], repo_root=ROOT)["verified"]


def test_native_cited_suspend_and_recorded_revocation_survive_grouping(collected_grouped_initial):
    ctx = collected_grouped_initial
    certificate = ctx["first"]["certificate"]
    job, _ = ctx["prepare_repair"]("suspend")
    (job / "response.json").write_text(
        json.dumps(
            dict(
                action="suspend",
                defect_kind="source_semantics",
                reason="Review the exception scope.",
                evidence=[dict(source="policy_text", quote=fixture.PUBLIC["policy_text"])],
            )
        )
    )
    result = ctx["run"]("collect", "--out", job)
    assert result["answer"] == "abstain", result
    assert result["revoked_certificate_sha256"] == certificate["sha256"]
    assert not result.get("certificate")
    assert ctx["run"]("collect", "--out", job) == result
    _, error = ctx["prepare_repair"](
        "revoked-retain",
        revoked=[certificate["sha256"]],
        succeeds=False,
    )
    assert "suspended" in error


def test_native_typed_noop_edit_applies_and_replays_original_grouped_ledger(
    collected_grouped_initial,
):
    ctx = collected_grouped_initial
    first = ctx["first"]
    job, _ = ctx["prepare_repair"]("typed-noop-edit")
    authored = dict(
        action="edit",
        intent="retain",
        defect_kind="none",
        reason="Revalidate the complete original grouped observation ledger.",
    )
    (job / "response.json").write_text(json.dumps(authored))
    result = ctx["run"]("collect", "--out", job)
    assert result["answer"] == "yes" and result["applied"] and result["newly_validated"], result
    assert result["errors"] == [] and result["validation_stage"] == "complete"
    assert result["answer_origin"] != "parent_preserved"
    assert result["materialization_receipt"]["operations"] == []
    assert result["candidate"] == first["candidate"]
    assert result["observations"] == first["observations"]
    assert result["observations"][0]["assertion"]["op"] == "and"
    assert result["observation_projection_receipt"] == first["observation_projection_receipt"]
    replay_job, _ = ctx["prepare_repair"](
        "replay-typed-noop-certificate", certificate=job / "certificate.json"
    )
    (replay_job / "response.json").write_text(
        json.dumps(dict(action="retain", certificate_sha256=result["certificate"]["sha256"]))
    )
    replay = ctx["run"]("collect", "--out", replay_job)
    assert replay["answer"] == "yes" and replay["errors"] == []
    assert replay["certificate"] == result["certificate"]
    assert replay["observations"] == first["observations"]
    assert ctx["run"]("collect", "--out", job) == result


def test_native_typed_disconnected_addition_rejects_child_and_preserves_exact_parent(
    collected_grouped_initial,
):
    ctx = collected_grouped_initial
    first = ctx["first"]
    job, _ = ctx["prepare_repair"]("typed-disconnected-edit")
    symbol = "clear_weather_narrative"
    evidence = [dict(source="scenario", quote="The sky is clear.")]
    authored = dict(
        action="edit",
        intent="retain",
        defect_kind="none",
        reason="Add a separately identified, cited weather circumstance.",
        declaration_operations=[
            dict(
                operation="add",
                declaration=dict(
                    symbol_id=symbol,
                    sort="Bool",
                    role="fact",
                    description="The sky is clear; this symbol has no policy/query connection.",
                ),
                reason="Name the cited weather circumstance separately.",
                evidence=evidence,
            )
        ],
        observation_operations=[
            dict(
                operation="add",
                observation=dict(
                    origin="external_fact",
                    assertion=fixture.ref(symbol),
                    evidence=evidence,
                    interpretation="The scenario reports clear sky.",
                ),
                reason="Record the cited circumstance under the new primitive identity.",
            )
        ],
    )
    (job / "response.json").write_text(json.dumps(authored))
    result = ctx["run"]("collect", "--out", job)
    assert result["answer"] == "yes" and result["answer_origin"] == "parent_preserved", result
    assert not result["applied"] and not result["newly_validated"]
    assert "new observations must connect to the live query component" in result["errors"]
    assert result["validation_stage"] == "ledger_source_delta_target"
    assert result["materialization_receipt"]["operations"] == [
        dict(operation="add", symbol_id=symbol, acknowledgement_count=0)
    ]
    assert result["candidate"] == first["candidate"]
    assert result["certificate"] == first["certificate"]
    assert result["observations"] == first["observations"]
    assert result["observation_projection_receipt"] == first["observation_projection_receipt"]
    assert (
        result["attempted_observation_projection_receipt"]
        != result["observation_projection_receipt"]
    )
    assert symbol not in {item["symbol_id"] for item in result["candidate"]["declarations"]}
    assert ctx["run"]("collect", "--out", job) == result


@pytest.mark.parametrize("binding", ["public", "target", "source_identity"])
def test_native_repair_rejects_foreign_bindings_after_grouped_initial(
    collected_grouped_initial,
    binding,
):
    ctx = collected_grouped_initial
    kwargs = {}
    if binding == "public":
        value = dict(fixture.PUBLIC, policy_text=fixture.PUBLIC["policy_text"] + " Extra policy.")
        key = "public_path"
    elif binding == "target":
        target = copy.deepcopy(new_fixture.sealed()["target"])
        target["identity"]["parts"][0]["mode"] = "obligation"
        value = evaluation.seal_target(fixture.PUBLIC, target)
        key = "target_path"
    else:
        value = copy.deepcopy(ctx["first"]["certificate"])
        value["body"]["source_identity"]["validation_policy"]["policy_id"] = "foreign-policy"
        value["sha256"] = hashlib.sha256(evaluation.canonical(value["body"])).hexdigest()
        key = "certificate"
    path = ctx["tmp_path"] / f"foreign-{binding}.json"
    path.write_text(json.dumps(value))
    kwargs[key] = path
    _, error = ctx["prepare_repair"](f"reject-{binding}", succeeds=False, **kwargs)
    assert any(word in error for word in ("binding", "source", "public", "target")), error
