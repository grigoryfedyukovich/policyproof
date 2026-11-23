"""Collect a sealed review wave with a durable first attempt per job."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, StrictInt

from bench import answer_specific_experiment_io as io
from bench import answer_specific_policy_qa_v1 as qa
from bench import answer_specific_prediction_recovery as runner
from bench.answer_specific_source_audit import Record, Sha256

PROTOCOL = "policy-qa-source-collection-v1"
VERIFICATION_PROTOCOL = "policy-qa-verification-collection-v1"


class SourceJob(Record):
    job: str = Field(pattern=f"^{io.JOB_PATTERN}$")
    request_sha256: Sha256
    stdin_sha256: Sha256


class SourceRegistration(Record):
    protocol: Literal["policy-qa-source-collection-v1", "policy-qa-verification-collection-v1"]
    run_directory: str = Field(min_length=1)
    argv: tuple[Annotated[str, Field(min_length=1)], ...] = Field(min_length=1)
    cwd: str = Field(min_length=1)
    timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    call_limit: StrictInt = Field(gt=0)
    jobs: tuple[SourceJob, ...] = Field(min_length=1)


def resume_source_collection(run_directory: Path, *, registration_sha256: str) -> dict[str, Any]:
    """Close the registered wave in place, spending only untouched job slots."""
    return _resume_collection(
        run_directory,
        registration_sha256=registration_sha256,
        stage="source-adjudication",
        protocol=PROTOCOL,
        ledger_filename="source-ledger.json",
    )


def resume_verification_collection(
    run_directory: Path, *, registration_sha256: str
) -> dict[str, Any]:
    return _resume_collection(
        run_directory,
        registration_sha256=registration_sha256,
        stage="commitment-verification",
        protocol=VERIFICATION_PROTOCOL,
        ledger_filename="verification-ledger.json",
    )


def _resume_collection(
    run_directory: Path,
    *,
    registration_sha256: str,
    stage: runner.FirstAttemptStage,
    protocol: str,
    ledger_filename: str,
) -> dict[str, Any]:
    if run_directory.is_symlink() or not run_directory.is_dir():
        raise ValueError("regular review run directory required")
    run_directory = run_directory.resolve()
    registration = SourceRegistration.model_validate(
        qa._strict(runner._checked(run_directory / "registration.json", registration_sha256))
    )
    if registration.protocol != protocol:
        raise ValueError("registration has the wrong review protocol")
    if str(run_directory) != registration.run_directory:
        raise ValueError("review registration belongs to another run directory")
    if len(registration.jobs) != registration.call_limit:
        raise ValueError("review wave does not match its registered call limit")
    if len({job.request_sha256 for job in registration.jobs}) != len(registration.jobs):
        raise ValueError("duplicate review request in wave")
    cwd = Path(registration.cwd)
    if not cwd.is_absolute() or cwd.is_symlink() or not cwd.is_dir() or any(cwd.iterdir()):
        raise ValueError("review working directory must be an empty absolute directory")
    jobs_root = run_directory / "jobs"
    if jobs_root.is_symlink() or not jobs_root.is_dir():
        raise ValueError("regular review jobs directory required")
    path = run_directory / ledger_filename
    sealed = os.path.lexists(path)
    ledger = runner._resume_first_attempt_batch(
        [
            runner.PredictionJob(jobs_root / job.job, job.request_sha256, job.stdin_sha256)
            for job in registration.jobs
        ],
        argv=list(registration.argv),
        cwd=cwd,
        timeout_seconds=registration.timeout_seconds,
        stage=stage,
        dispatch=not sealed,
    )
    result = {"registration_sha256": registration_sha256, **ledger}
    if ledger["complete"]:
        raw = io._canonical(result)
        try:
            runner._publish(path, raw)
        except FileExistsError:
            runner._checked(path, io._digest(raw))
    elif sealed and any(
        row["status"] != "active" and "terminal_sha256" not in row
        for row in ledger["slots"].values()
    ):
        raise ValueError("sealed review ledger is missing terminal evidence")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", type=Path)
    parser.add_argument("registration_sha256")
    parser.add_argument("--verify-commitment", action="store_true")
    args = parser.parse_args()
    resume = resume_verification_collection if args.verify_commitment else resume_source_collection
    result = resume(args.run_directory, registration_sha256=args.registration_sha256)
    print(io._canonical(result).decode())


if __name__ == "__main__":
    main()
