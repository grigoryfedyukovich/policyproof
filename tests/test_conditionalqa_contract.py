from __future__ import annotations

import copy
import json

import pytest

from bench import conditionalqa_contract as contract
from bench import paired_decision as paired


def row(answer="yes", conditions=None):
    return {
        "id": "example",
        "url": "policy",
        "question": "Can I apply?",
        "scenario": "I am a worker.",
        "not_answerable": False,
        "answers": [[answer, conditions or []]],
        "evidences": ["source passage"],
    }


@pytest.mark.parametrize("answer", ["yes", "NO"])
def test_unconditional_label(answer):
    assert contract.unconditional_binary_label(row(answer)) == answer.lower()


@pytest.mark.parametrize(
    "mutation",
    ["missing_flag", "flattened", "conditional", "opposites", "unanswerable", "bad_conditions"],
)
def test_binary_prepare_rejects_unsupported_contract_before_creating_run(tmp_path, mutation):
    value = row()
    if mutation == "missing_flag":
        del value["not_answerable"]
    elif mutation == "flattened":
        value["answers"] = [["yes"]]
    elif mutation == "conditional":
        value["answers"][0][1] = ["If the route applies"]
    elif mutation == "opposites":
        value["answers"].append(["no", ["If a bar applies"]])
    elif mutation == "unanswerable":
        value.update(not_answerable=True, answers=[])
    else:
        value["answers"][0][1] = "not a list"
    base = tmp_path / "base"
    base.mkdir()
    paired.write(base / "dev.json", [value])
    paired.write(base / "documents.json", [{"url": "policy", "contents": ["A policy."]}])
    out = tmp_path / "run"
    with pytest.raises(contract.DatasetContractError):
        paired.prepare(base, ["example"], out)
    assert not out.exists()


def test_projection_preserves_opposite_branches_and_conditions_without_generation_leak(tmp_path):
    original = row(conditions=["<p>Condition A</p>"])
    original["answers"].append(["no", ["<p>Condition B</p>"]])
    before = copy.deepcopy(original)
    source = tmp_path / "original.json"
    source.write_text(json.dumps([original]))
    result = contract.export(source, tmp_path / "split")
    public = json.loads((tmp_path / "split/public.json").read_text())
    evaluation = json.loads((tmp_path / "split/evaluation/annotations.json").read_text())
    assert set(public[0]) == {"id", "url", "scenario", "question"}
    assert evaluation["example"]["answers"] == original["answers"]
    assert evaluation["example"]["evidences"] == original["evidences"]
    assert result["counts"]["conditional_binary"] == 1
    assert contract.track(original) == "conditional_binary" and original == before


def test_projection_rejects_all_rows_before_writes(tmp_path):
    good, bad = row(), row()
    bad["id"] = "invalid"
    del bad["not_answerable"]
    source = tmp_path / "rows.json"
    source.write_text(json.dumps([good, bad]))
    with pytest.raises(contract.DatasetContractError):
        contract.export(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_distinct_evaluation_tracks():
    unanswerable = row()
    unanswerable.update(not_answerable=True, answers=[])
    extractive = row("A duration")
    assert contract.track(unanswerable) == "unanswerable"
    assert contract.track(extractive) == "other_answer_types"
    with pytest.raises(contract.DatasetContractError):
        contract.project([row(), row()])
