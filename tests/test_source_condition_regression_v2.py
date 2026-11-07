"""Read-only provenance tests for the V2 frozen source-condition regression runner."""

import hashlib

import pytest
import test_commitment_repair_v34_controls as fixture

from bench import source_condition_regression_v2 as regression


def _write(path, value):
    path.write_bytes(regression.v1.canonical(value))
    return path


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _case(tmp_path):
    public = dict(
        id="regression-control",
        policy_text="Eligibility requires a source condition.",
        scenario="The condition is not observed.",
        question="Is the person eligible?",
    )
    target = fixture.target(public, mode="eligibility")
    candidate = dict(declarations=[], rules=[], premise={}, query={})
    paths = {
        "public": _write(tmp_path / "public.json", public),
        "target": _write(tmp_path / "target.json", target),
        "contract_parent": _write(tmp_path / "parent.json", candidate),
        "source_contract": _write(tmp_path / "contract.json", {"sha256": "c" * 64}),
        "candidate": _write(tmp_path / "candidate.json", candidate),
    }
    immutable = {path.name: _sha(path) for path in paths.values()}
    return dict(
        case_id="control",
        public="public.json",
        target="target.json",
        contract_parent="parent.json",
        source_contract="contract.json",
        candidate="candidate.json",
        expected_source_status="qualified",
        immutable_sha256=immutable,
    ), paths


def test_regression_runner_declares_evidence_kind_and_never_mutates_inputs(tmp_path, monkeypatch):
    case, paths = _case(tmp_path)
    monkeypatch.setattr(
        regression.contracts,
        "qualify",
        lambda *a, **k: {"status": "qualified", "sha256": "q" * 64},
    )
    result = regression.run(
        tmp_path,
        dict(
            format="source-condition-regression-manifest-v2",
            evidence_kind="reconstructed",
            evidence_note="Synthetic unit fixture, not historical evidence.",
            cases=[case],
        ),
    )
    assert result["passed"] is True
    assert result["evidence_kind"] == "reconstructed"
    assert result["live_model_calls"] == 0
    assert result["input_mutations"] == 0
    assert all(_sha(path) == case["immutable_sha256"][path.name] for path in paths.values())


def test_regression_runner_refuses_a_changed_frozen_fixture(tmp_path, monkeypatch):
    case, paths = _case(tmp_path)
    paths["candidate"].write_bytes(paths["candidate"].read_bytes() + b"\n")
    monkeypatch.setattr(
        regression.contracts,
        "qualify",
        lambda *a, **k: {"status": "qualified", "sha256": "q" * 64},
    )
    with pytest.raises(ValueError, match="frozen fixture hash mismatch"):
        regression.run(
            tmp_path,
            dict(
                format="source-condition-regression-manifest-v2",
                evidence_kind="exact_frozen",
                evidence_note="Exact evidence must remain byte-identical.",
                cases=[case],
            ),
        )


def test_regression_runner_records_typed_schema_and_observation_boundaries_separately(
    tmp_path, monkeypatch
):
    case, paths = _case(tmp_path)
    extra = {
        "source_observation_contract": _write(
            tmp_path / "observation-contract.json", {"sha256": "o" * 64}
        ),
        "observations": _write(tmp_path / "observations.json", []),
        "uncertainties": _write(tmp_path / "uncertainties.json", []),
        "raw_reply": _write(
            tmp_path / "raw-reply.json",
            {
                "action": "edit",
                "intent": "correct",
                "defect_kind": "none",
                "reason": "This is the rejected appeal-style authoring combination.",
            },
        ),
    }
    paths.update(extra)
    case.update(
        source_observation_contract="observation-contract.json",
        observations="observations.json",
        uncertainties="uncertainties.json",
        raw_reply="raw-reply.json",
        expected_observation_status="qualified",
        expected_typed_authoring_status="rejected",
        immutable_sha256={path.name: _sha(path) for path in paths.values()},
    )
    monkeypatch.setattr(
        regression.contracts,
        "qualify",
        lambda *a, **k: {"status": "qualified", "sha256": "q" * 64},
    )
    monkeypatch.setattr(
        regression.observations,
        "qualify",
        lambda *a, **k: {"status": "qualified", "sha256": "u" * 64},
    )

    result = regression.run(
        tmp_path,
        dict(
            format="source-condition-regression-manifest-v2",
            evidence_kind="reconstructed",
            evidence_note="Synthetic integration fixture, not a replacement for a live reply.",
            cases=[case],
        ),
    )
    row = result["cases"][0]
    assert result["passed"] is True
    assert row["typed_authoring_status"] == "rejected"
    assert row["observation_status"] == "qualified"
    assert row["source_status"] == "qualified"
    assert all(_sha(path) == case["immutable_sha256"][path.name] for path in paths.values())
