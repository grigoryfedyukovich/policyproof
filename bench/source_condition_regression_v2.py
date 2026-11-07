#!/usr/bin/env python3
"""Read-only offline regression runner for frozen source-condition controls.

The runner never dispatches a model and never edits fixture inputs.  A manifest
must declare whether its evidence is an exact frozen pilot artifact or a synthetic
reconstruction, plus SHA-256 hashes for every input file.  This prevents authored
reconstructions from being mislabeled as historical evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from typing import Literal

from pydantic import Field

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from bench import commitment_repair_v39 as repair  # noqa: E402
from bench import commitment_repair_v41 as v41  # noqa: E402
from bench import source_condition_contract_v2 as contracts  # noqa: E402
from bench import source_fidelity_review_v3 as review  # noqa: E402
from bench import source_observation_contract as observations  # noqa: E402

v1 = repair.v1
Record, digest = v1.Record, repair.digest
PROTOCOL = "source-condition-regression-v2"


class Case(Record):
    case_id: str = Field(min_length=1)
    public: str = Field(min_length=1)
    target: str = Field(min_length=1)
    contract_parent: str = Field(min_length=1)
    source_contract: str = Field(min_length=1)
    candidate: str = Field(min_length=1)
    mathematical_certificate: str | None = None
    raw_reply: str | None = None
    source_observation_contract: str | None = None
    observations: str | None = None
    uncertainties: str | None = None
    expected_source_status: Literal["qualified", "blocked"]
    expected_observation_status: Literal["qualified", "blocked"] | None = None
    expected_typed_authoring_status: Literal["accepted", "rejected"] | None = None
    expected_mathematical_answer: Literal["yes", "no"] | None = None
    immutable_sha256: dict[str, str] = Field(min_length=5)


class Manifest(Record):
    format: Literal["source-condition-regression-manifest-v2"]
    evidence_kind: Literal["exact_frozen", "reconstructed"]
    evidence_note: str = Field(min_length=1)
    cases: tuple[Case, ...] = Field(min_length=1)


def _safe(root: Path, relative: str) -> Path:
    if not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ValueError("unsafe regression fixture path")
    path = (root / relative).resolve()
    if root.resolve() not in path.parents:
        raise ValueError("regression fixture escapes root")
    return path


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(root, manifest_raw, *, timeout_ms=2000):
    root = Path(root).resolve()
    manifest = Manifest.model_validate(manifest_raw)
    case_ids = [case.case_id for case in manifest.cases]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("duplicate regression case identity")
    report = []
    all_ok = True
    for case in manifest.cases:
        paths = {
            name: _safe(root, getattr(case, name))
            for name in ("public", "target", "contract_parent", "source_contract", "candidate")
        }
        if case.mathematical_certificate:
            paths["mathematical_certificate"] = _safe(root, case.mathematical_certificate)
        optional_paths = {
            "raw_reply": case.raw_reply,
            "source_observation_contract": case.source_observation_contract,
            "observations": case.observations,
            "uncertainties": case.uncertainties,
        }
        for name, relative in optional_paths.items():
            if relative:
                paths[name] = _safe(root, relative)
        observation_fields = (
            case.source_observation_contract,
            case.observations,
            case.uncertainties,
            case.expected_observation_status,
        )
        if any(value is not None for value in observation_fields) and not all(
            value is not None for value in observation_fields
        ):
            raise ValueError("observation regression fields must be supplied together")
        if (case.raw_reply is None) != (case.expected_typed_authoring_status is None):
            raise ValueError("raw_reply and expected_typed_authoring_status must be paired")
        relative_paths = {str(path.relative_to(root)): path for path in paths.values()}
        if set(case.immutable_sha256) != set(relative_paths):
            raise ValueError("immutable file inventory differs for " + case.case_id)
        before = {name: _sha(path) for name, path in relative_paths.items()}
        if before != case.immutable_sha256:
            raise ValueError("frozen fixture hash mismatch for " + case.case_id)

        public = v1._decode(paths["public"].read_bytes())
        target = v1._decode(paths["target"].read_bytes())
        parent = v1._decode(paths["contract_parent"].read_bytes())
        sealed = v1._decode(paths["source_contract"].read_bytes())
        candidate = v1._decode(paths["candidate"].read_bytes())
        source = review.source_request(public, target)
        qualification = contracts.qualify(
            public, target, parent, source, sealed, candidate, timeout_ms=timeout_ms
        )
        observation_qualification = None
        if case.source_observation_contract:
            observation_contract = v1._decode(paths["source_observation_contract"].read_bytes())
            frozen_observations = v1._decode(paths["observations"].read_bytes())
            frozen_uncertainties = v1._decode(paths["uncertainties"].read_bytes())
            observation_qualification = observations.qualify(
                public,
                target,
                parent,
                source,
                observation_contract,
                candidate,
                frozen_observations,
                frozen_uncertainties,
                timeout_ms=timeout_ms,
            )
        typed_authoring_status = None
        if case.raw_reply:
            try:
                body, _, _, _ = repair.old._decode_authored(paths["raw_reply"].read_bytes())
                v41.validate_typed_reply(body)
            except (KeyError, TypeError, UnicodeError, ValueError):
                typed_authoring_status = "rejected"
            else:
                typed_authoring_status = "accepted"
        math = None
        if case.mathematical_certificate:
            certificate = v1._decode(paths["mathematical_certificate"].read_bytes())
            replay = repair.verify_certificate(public, candidate, target, certificate)
            math = replay.get("answer")
        after = {name: _sha(path) for name, path in relative_paths.items()}
        immutable = before == after == case.immutable_sha256
        passed = qualification["status"] == case.expected_source_status and immutable
        if case.expected_observation_status is not None:
            passed = passed and observation_qualification is not None and (
                observation_qualification["status"] == case.expected_observation_status
            )
        if case.expected_typed_authoring_status is not None:
            passed = passed and typed_authoring_status == case.expected_typed_authoring_status
        if case.expected_mathematical_answer is not None:
            passed = passed and math == case.expected_mathematical_answer
        all_ok = all_ok and passed
        report.append(
            dict(
                case_id=case.case_id,
                source_status=qualification["status"],
                expected_source_status=case.expected_source_status,
                observation_status=None
                if observation_qualification is None
                else observation_qualification["status"],
                expected_observation_status=case.expected_observation_status,
                typed_authoring_status=typed_authoring_status,
                expected_typed_authoring_status=case.expected_typed_authoring_status,
                mathematical_answer=math,
                expected_mathematical_answer=case.expected_mathematical_answer,
                immutable_inputs=immutable,
                passed=passed,
                qualification_sha256=qualification["sha256"],
                observation_qualification_sha256=None
                if observation_qualification is None
                else observation_qualification["sha256"],
            )
        )
    body = dict(
        format=PROTOCOL,
        evidence_kind=manifest.evidence_kind,
        evidence_note=manifest.evidence_note,
        cases=report,
        passed=all_ok,
        live_model_calls=0,
        input_mutations=0,
    )
    return {**body, "sha256": digest(body)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout-ms", type=int, default=2000)
    args = parser.parse_args()
    manifest = v1._decode(args.manifest.read_bytes())
    result = run(args.root, manifest, timeout_ms=args.timeout_ms)
    v1._write(args.out, v1.canonical(result))
    print(v1.canonical(result).decode())


if __name__ == "__main__":
    main()
