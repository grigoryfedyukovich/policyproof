"""Run the frozen plain-direct qualification with native wave receipts."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from bench import portfolio_native_wave as wave
from bench.portfolio_case_records import parse_records
from bench.portfolio_corpus_journal import DispatchBlocked, verify_receipt
from bench.portfolio_corpus_outcomes import score_assessments
from bench.portfolio_fresh_selection import collect_batch
from bench.portfolio_plain_qualification import add_admission_flags, admission_options, assessment_queue
from bench.roadmap_full_inputs import canonical, digest, read, seal, seal_bytes

PARALLEL = 3
COORDINATION_CAP = 36_000_000
COORDINATION_PER_WAVE = 900_000
HANDOFF_RESERVE = 1_000_000
CLOSEOUT_CAP = 1_250_000


def _pinned(path: Path, sha256: str) -> dict:
    raw = path.read_bytes()
    if digest(raw) != sha256:
        raise DispatchBlocked(f"registered bytes changed: {path.name}")
    return json.loads(raw)


def _namespace(jobs: list[dict]) -> list[dict]:
    # The transport qualification already used some unprefixed agent names.
    return [job | {"name": f"f106_{job['name']}"} for job in jobs]


def _save_plan(stage: Path, plan: dict) -> str:
    seal(stage / "plan.json", plan)
    return digest(canonical(plan))


def initialize(frozen: Path, qualification_sha256: str, out: Path,
               budget: Path, budget_sha256: str, root_journal: Path) -> dict:
    """Seal the generation plan using a current whole-allowance meter snapshot."""
    registration = _pinned(frozen / "qualification.json", qualification_sha256)
    admission_options(registration)
    snapshot = _pinned(budget, budget_sha256)
    rows = snapshot["sessions"]
    roots = [row for row in rows if row["agent"] == "/root"]
    if (len(roots) != 1 or snapshot["unmetered_new_sessions"]
            or len({row["session"] for row in rows}) != len(rows)
            or any(type(row["observed"]) is not int or row["observed"] < 0 for row in rows)
            or snapshot["observed"] != sum(row["observed"] for row in rows)
            or snapshot["maximum_remaining"] != snapshot["authorization"] - snapshot["observed"]):
        raise DispatchBlocked("whole-allowance snapshot is incomplete or inconsistent")
    jobs = _namespace(registration["generation_jobs"])
    assessor_count = len(registration["assessment_groups"]) * len(registration["assessment_readers"])
    assessment_reserve = registration["budget"]["absolute_caps"]["assessment"]
    if not assessor_count or assessment_reserve <= 0 or assessment_reserve % assessor_count:
        raise DispatchBlocked("invalid frozen assessor reservation")
    caps = {"generation": sum(job["reservation"] for job in jobs), "assessment": assessment_reserve,
            "coordination": COORDINATION_CAP, "closeout": CLOSEOUT_CAP}
    caps["total"] = sum(caps.values())
    if caps["total"] > snapshot["maximum_remaining"]:
        raise DispatchBlocked("remaining allowance cannot cover the full study caps")
    root = roots[0]
    window = {"name": "main", "role": "coordination", "session": root["session"],
              "journal": str(root_journal.resolve()), "start": root["meter_as_of"]}
    # Use the token-count event itself as the start so the last meter increment
    # is included in both budgets, avoiding an unmetered initialization gap.
    wave.NativeWindow(**(window | {"journal": root_journal})).observed()
    plan = {"controller": "/root", "model": registration["model"], "jobs": jobs, "parallel": PARALLEL,
            "coordination_windows": [window], "caps": caps, "coordination_reserve": HANDOFF_RESERVE,
            "coordination_per_wave": COORDINATION_PER_WAVE,
            "future_waves": (assessor_count + PARALLEL - 1) // PARALLEL,
            "future_reserve": {"assessment": assessment_reserve},
            "qualification_sha256": qualification_sha256, "budget_sha256": budget_sha256}
    generation = out / "generation"
    for job in jobs:
        seal_bytes(generation / job["wire"], wave._wire(frozen / "generation", job))
    seal(out / "qualification.json", registration)
    seal(out / "opening-budget.json", snapshot)
    pin = _save_plan(generation, plan)
    return {"generation_plan_sha256": pin, "generation_jobs": len(jobs), "reserved_assessor_jobs": assessor_count,
            "full_study_cap": caps["total"], "budget_remaining_at_open": snapshot["maximum_remaining"]}


def _reply(stage: Path, job: dict, plan_sha256: str) -> tuple[bytes | None, str | None]:
    """Read a previously captured reply and verify its receipt against the job."""
    job_dir = wave._job_dir(stage, job)
    terminal_path = job_dir / "terminal.json"
    if not terminal_path.exists():
        return None, None
    raw = terminal_path.read_bytes()
    terminal = json.loads(raw)
    claim = read(job_dir / "claim.json")
    if claim["plan_sha256"] != plan_sha256:
        raise DispatchBlocked("terminal belongs to a different wave plan")
    if type(terminal["observed_tokens"]) is not int or terminal["observed_tokens"] <= 0:
        raise DispatchBlocked("terminal does not have an observed reader meter")
    if terminal["status"] == "delivery_failure":
        return None, digest(raw)
    if terminal["status"] != "verified_reply":
        raise DispatchBlocked("unknown terminal status")
    reply = (job_dir / "reply.bin").read_bytes()
    journal = (job_dir / "journal.jsonl").read_bytes()
    manifest = (job_dir / "delivery/manifest.json").read_bytes()
    if (digest(reply) != terminal["reply_sha256"] or digest(journal) != terminal["native_sha256"]
            or digest(manifest) != claim["manifest_sha256"]):
        raise DispatchBlocked("captured artifacts differ from their pins")
    receipt = verify_receipt(journal, terminal["session"], wave._wire(stage, job), reply, manifest,
                             one_call=True, allow_joined=True)
    if receipt != read(job_dir / "receipt.json") or receipt["observed_tokens"] != terminal["observed_tokens"]:
        raise DispatchBlocked("terminal does not match the verified native receipt")
    return reply, digest(raw)


def delivery_readout(stage: Path, plan_sha256: str, generation_lane: str | None = None, *,
                     rebind_citations: bool = False, rebind_primary_id: bool = False,
                     allow_inline_reply_footer: bool = False) -> dict:
    """Report packet delivery, reply framing, and generation admission independently."""
    plan = wave._plan(stage, plan_sha256)
    retired = wave._retired(stage, plan, plan_sha256)
    delivery_jobs, delivery_positions = Counter(), Counter()
    framing, quarantined, admission, repairs = Counter(), Counter(), Counter(), Counter()
    options = {"rebind_citations": rebind_citations, "rebind_primary_id": rebind_primary_id,
               "allow_inline_reply_footer": allow_inline_reply_footer}
    jobs = {}
    for job in plan["jobs"]:
        name, members = job["name"], job["members"]
        directory = wave._job_dir(stage, job)
        reply, terminal_sha256 = _reply(stage, job, plan_sha256)
        detail = {"positions": sum(len(positions) for positions in members.values())}
        if reply is not None:
            delivery = "verified_reply"
            parsed = parse_records(members, reply)
            case_framing = Counter()
            for row in parsed["cases"]:
                case_framing[row["status"]] += len(members[row["id"]])
            extra_rows = Counter()
            for row in parsed["quarantined"]:
                extra_rows[row["status"]] += len(row["rows"])
            detail.update(framing=dict(case_framing), quarantined_rows=dict(extra_rows))
            framing.update(case_framing)
            quarantined.update(extra_rows)
            if job["role"] == "generation":
                lane = job.get("lane")
                if lane is not None and generation_lane is not None and lane != generation_lane:
                    raise DispatchBlocked(f"generation lane differs from the registered job: {name}")
                lane = lane or generation_lane
                if lane is not None:
                    cases = collect_batch(lane, members, wave._wire(stage, job), reply, **options)["cases"]
                    admitted = Counter(row["status"] for row in cases.values())
                    detail["admission"] = dict(admitted)
                    admission.update(admitted)
                    job_repairs = Counter()
                    for row in cases.values():
                        if "citation_rebind" in row:
                            job_repairs[row["citation_rebind"]["method"]] += 1
                        if "framing_repair" in row:
                            job_repairs[row["framing_repair"]] += 1
                    if job_repairs:
                        detail["repairs"] = dict(job_repairs)
                        repairs.update(job_repairs)
        elif terminal_sha256 is not None:
            delivery = "delivery_failure"
            detail["reason"] = read(directory / "terminal.json")["reason"]
        elif name in retired:
            delivery = "retired_before_launch"
        elif (directory / "claim.json").exists():
            delivery = "claimed_without_terminal"
        else:
            delivery = "not_dispatched"
        if terminal_sha256 is not None:
            detail["terminal_sha256"] = terminal_sha256
        delivery_jobs[delivery] += 1
        delivery_positions[delivery] += detail["positions"]
        jobs[name] = detail | {"delivery": delivery}
    result = {"plan_sha256": plan_sha256, "packet_delivery": dict(delivery_jobs),
              "positions_by_delivery": dict(delivery_positions), "case_framing": dict(framing),
              "quarantined_rows": dict(quarantined), "generation_admission": dict(admission), "jobs": jobs}
    if any(options.values()):
        result.update(admission_options=options, admission_repairs=dict(repairs))
    return result


def handoff(source: Path, out: Path, generation_sha256: str) -> dict:
    """Admit first replies, then create two blinded assessment jobs per fitting group."""
    generation = out / "generation"
    plan = wave._plan(generation, generation_sha256)
    options = admission_options(_pinned(out / "qualification.json", plan["qualification_sha256"]))
    closed = (generation / "closeout-start.json").exists()
    if not closed and any(not (wave._job_dir(generation, job) / "terminal.json").exists() for job in plan["jobs"]):
        raise DispatchBlocked("generation must reach a terminal for every registered job before assessment")
    collected, prior = {}, []
    for job in plan["jobs"]:
        reply, terminal_sha256 = _reply(generation, job, generation_sha256)
        cases = collect_batch("direct", job["members"], wave._wire(generation, job), reply, **options)["cases"]
        if collected.keys() & cases.keys():
            raise DispatchBlocked("a position appears in multiple generation jobs")
        if terminal_sha256 is None:
            for row in cases.values():
                row["status"] = "not_dispatched"
        collected.update(cases)
        if terminal_sha256 is not None:
            prior.append({"path": f"../generation/jobs/{job['name']}/terminal.json",
                          "role": "generation", "sha256": terminal_sha256})
    gen_meter = wave.usage(generation, generation_sha256)
    if not closed and gen_meter["exceeded"]:
        raise DispatchBlocked("generation exceeded a study cap")
    seal(out / "generation/collected.json", collected)
    queue = assessment_queue(source, out, plan["qualification_sha256"], collected)
    jobs = _namespace(queue["jobs"])
    pin = None
    if jobs and not closed:
        assessment = plan | {"jobs": jobs, "prior_terminals": prior, "future_reserve": {}, "future_waves": 0,
                             "coordination_reserve": 0, "generation_plan_sha256": generation_sha256}
        pin = _save_plan(out / "assessment", assessment)
    key_sha256 = digest((out / "evaluator/assessment-key.json").read_bytes())
    result = {"generation_plan_sha256": generation_sha256, "assessment_plan_sha256": pin,
              "assessment_key_sha256": key_sha256,
              "assessment_jobs": len(jobs) if pin else 0, "oversized_groups": len(queue["oversized_groups"]),
              "generation_statuses": dict(Counter(row["status"] for row in collected.values()))}
    if any(options.values()):
        result["generation_admission_options"] = options
    seal(out / "handoff.json", result)
    return result


def score(out: Path, generation_sha256: str) -> dict:
    """Count all frozen positions and keep missing and disputed reader votes visible."""
    handoff_result = read(out / "handoff.json")
    if handoff_result["generation_plan_sha256"] != generation_sha256:
        raise DispatchBlocked("handoff belongs to a different generation plan")
    assessment_sha256 = handoff_result["assessment_plan_sha256"]
    assessment = out / "assessment"
    stage, pin = (assessment, assessment_sha256) if assessment_sha256 else (out / "generation", generation_sha256)
    if not (stage / "closeout-start.json").exists():
        raise DispatchBlocked("close the native wave before scoring")
    key = _pinned(out / "evaluator/assessment-key.json", handoff_result["assessment_key_sha256"])
    result_path = out / "evaluator/result.json"
    if result_path.exists():
        result = read(result_path)
    else:
        meter = wave.usage(stage, pin)
        grades = []
        if assessment_sha256:
            for job in wave._plan(assessment, assessment_sha256)["jobs"]:
                reply, _ = _reply(assessment, job, assessment_sha256)
                if reply is None:
                    continue
                for item in parse_records(job["members"], reply)["cases"]:
                    if item["status"] == "present":
                        grades.extend({"case_id": cid, "judge": job["judge"], "assessment": item["row"]["response"]}
                                      for cid in job["members"][item["id"]])
        result = score_assessments(key, grades)
        # The outcome scorer's promotion rule belongs to an earlier intervention.
        del result["promotion"]
        result.update(arm_definitions={"P0": "frozen portfolio", "P1": "plain-direct first reply"},
                      generation_statuses=handoff_result["generation_statuses"],
                      assessment_received_votes=len(grades), usage_at_scoring=meter)
        if "generation_admission_options" in handoff_result:
            result["generation_admission_options"] = handoff_result["generation_admission_options"]
        seal(result_path, result)
    return {"confusion": result["published_confusion"], "assessment_counts": result["counts"],
            "generation_statuses": result["generation_statuses"], "observed": result["usage_at_scoring"]["observed"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("initialize")
    for flag in ("frozen", "out", "budget", "root-journal"):
        init.add_argument(f"--{flag}", type=Path, required=True)
    init.add_argument("--qualification-sha256", required=True)
    init.add_argument("--budget-sha256", required=True)
    build = commands.add_parser("handoff")
    build.add_argument("--source", type=Path, required=True)
    finish = commands.add_parser("score")
    readout = commands.add_parser("delivery-readout", help="read only saved packet and reply evidence")
    readout.add_argument("--stage", type=Path, required=True)
    readout.add_argument("--plan-sha256", required=True)
    readout.add_argument("--generation-lane", choices=("direct", "compact"),
                         help="lane for older generation plans that omit it; framing only if omitted")
    add_admission_flags(readout)
    for command in (build, finish):
        command.add_argument("--out", type=Path, required=True)
        command.add_argument("--generation-sha256", required=True)
    args = vars(parser.parse_args())
    command = args.pop("command")
    action = {"initialize": initialize, "handoff": handoff, "score": score,
              "delivery-readout": delivery_readout}[command]
    print(canonical(action(**args)).decode())


if __name__ == "__main__":
    main()
