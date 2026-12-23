"""Replay persisted witnesses through both the evaluator and primitive checks."""

from copy import deepcopy

import pytest
from app.dsl.ast import Expr
from app.translation.decision import Citation, Observation, PublicInput
from app.translation.formula_models import FormulaSymbol
from app.verifier.question_comparison import Direction

from bench.formula_semantics import QuestionExpectation, RuleExpectation, SemanticContract
from bench.fresh_grounded_campaign import _canonical, _sha
from bench.question_binding_study import SCHEMA as BINDING_SCHEMA
from bench.question_bindings import SourceReading, SourceReview, span
from bench.question_comparison import SCHEMA, SELECTION, SOLVER_BUDGET, source_packet
from bench.question_comparison_replay import replay, replay_records
from bench.question_comparison_run import ROOT, _comparisons, _jsonl, run


def _row(index=0, relation="equivalent", positive=True):
    cid = f"c-{index:024x}"
    public = PublicInput(
        question=f"May I file form {index}?",
        scenario="I am an active member.",
        policy_text=(
            "Active members may file. Only active members may file. Receipt numbers are integers."
        ),
    )
    evidence = {
        "active": (span(public, "scenario", public.scenario),),
        "may_file": (span(public, "question", public.question),),
        "receipt_number": (span(public, "policy_text", "Receipt numbers are integers."),),
    }
    reading = SourceReading(
        reading_id="permission",
        literal_yes="The applicant may file.",
        symbol_evidence=evidence,
        contract=SemanticContract(
            symbols=(
                FormulaSymbol(symbol_id="active", description="The applicant is active"),
                FormulaSymbol(
                    symbol_id="may_file", description="Filing is allowed", role="decision"
                ),
                FormulaSymbol(symbol_id="receipt_number", description="Receipt number", sort="Int"),
            ),
            question=QuestionExpectation(
                symbol_id="may_file",
                actor="applicant",
                action="file",
                object="form",
                level="permission",
                polarity="positive" if positive else "negative",
                evidence=(Citation(**evidence["may_file"][0].model_dump(exclude={"source"})),),
            ),
            rules=(
                RuleExpectation(
                    rule_id="filing",
                    relation=relation,
                    condition=Expr.ref("active"),
                    head=Expr.ref("may_file"),
                    evidence=(
                        Citation(
                            start=0,
                            end=len("Active members may file."),
                            quote="Active members may file.",
                        ),
                    ),
                    interpretation="Activity is a filing condition.",
                ),
            ),
            observations=(
                Observation(
                    assertion=Expr.ref("active"),
                    evidence=(Citation(**evidence["active"][0].model_dump(exclude={"source"})),),
                    interpretation="The scenario states that the applicant is active.",
                ),
            ),
        ),
    )
    texts = public.model_dump()
    return {
        "case_id": cid,
        "public": texts,
        "text_sha256": {key: _sha(text.encode()) for key, text in texts.items()},
        "status": "recorded",
        "readings": SourceReview(readings=(reading,)).model_dump(mode="json", exclude_none=True),
        "mappings": {
            reading.reading_id: {
                "status": "bound",
                "result": {"op": "not", "arg": {"op": "ref", "symbol_id": "active"}},
            }
        },
    }


def test_replay_accepts_a_different_valid_assignment():
    row = _row()
    checks, witnesses = _comparisons([row])
    assert len(witnesses) == 3
    altered = deepcopy(witnesses)
    first = altered[0]["witness"]
    first["assignment"]["receipt_number"] = 42
    first["other_primitives"]["receipt_number"] = 42
    traces, explanations = replay_records([row], checks, altered)
    assert sum(trace["replayed_witnesses"] for trace in traces) == 3
    assert any("Receipt number = `42`" in text for text in explanations)


@pytest.mark.parametrize(
    "mutation", ["false_assignment", "wrong_sign", "extra_primitive", "duplicate"]
)
def test_replay_rejects_tampered_witness_records(mutation):
    row = _row()
    checks, witnesses = _comparisons([row])
    first = witnesses[0]
    if mutation == "false_assignment":
        first["witness"]["assignment"]["may_file"] = not first["witness"]["assignment"]["may_file"]
    elif mutation == "wrong_sign":
        first["signed_conditions"].reverse()
    elif mutation == "extra_primitive":
        first["witness"]["other_primitives"]["may_file"] = first["witness"]["assignment"][
            "may_file"
        ]
    else:
        witnesses.append(deepcopy(first))
    with pytest.raises(ValueError):
        replay_records([row], checks, witnesses)


def test_a_model_of_the_difference_can_fail_primitive_forcing():
    row = _row(relation="sufficient")
    checks, witnesses = _comparisons([row])
    original = next(w for w in witnesses if w["context"] == "policy")
    assert original["direction"] == Direction.SUBMITTED_NO
    key = Direction.SUBMITTED_YES
    side = checks[0]["directions"][key]
    assert side["check"]["status"] == "sat"
    assert side["witness_status"] == "inconclusive"
    fake = deepcopy(original)
    fake["direction"] = key.value
    fake["signed_conditions"] = [
        term.model_dump(mode="json", exclude_none=True)
        for term in (
            Expr.model_validate(row["mappings"]["permission"]["result"]),
            Expr(op="not", arg=Expr.ref("may_file")),
        )
    ]
    fake["witness"].update(
        assignment={"active": False, "may_file": False, "receipt_number": 0},
        other_primitives={"active": False, "receipt_number": 0},
        submitted_value=True,
        reading_value=False,
    )
    side["witness_status"] = "verified"
    side["primitive_checks"] = fake["primitive_checks"]
    witnesses.append(fake)
    with pytest.raises(ValueError, match="primitive check opposite_reading changed"):
        replay_records([row], checks, witnesses)


def test_distinct_plausible_readings_have_distinct_replays():
    row = _row()
    alternate = _row(positive=False)["readings"]["readings"][0]
    alternate["reading_id"] = "alternate"
    row["readings"]["readings"].append(alternate)
    row["readings"]["unresolved"] = "The question could ask about the absence of permission."
    row["mappings"]["alternate"] = deepcopy(row["mappings"]["permission"])
    checks, witnesses = _comparisons([row])
    traces, _ = replay_records([row], checks, witnesses)
    assert {(trace["reading_id"], trace["relation"]) for trace in traces} == {
        ("permission", "different"),
        ("alternate", "equivalent"),
    }


def _store(path, raw):
    path.write_bytes(raw)
    return _sha(raw)


def test_full_frozen_replay_repeats_and_rejects_changed_input_hash(tmp_path):
    review = tmp_path / "review"
    source = review / "source"
    source.mkdir(parents=True)
    bindings = tmp_path / "bindings"
    bindings.mkdir()
    rows, pins = [], {}
    for index in range(15):
        row = _row(index)
        cid = row["case_id"]
        pins[cid] = _store(
            source / f"{cid}.json",
            _canonical(
                source_packet(
                    {
                        "id": cid,
                        **row["public"],
                    }
                )
            ),
        )
        if index:
            row.pop("mappings")
            row.pop("readings")
            row.update(status="unavailable", reason="Synthetic unavailable input.")
        rows.append(row)
    review_sha = _store(
        review / "manifest.json",
        _canonical(
            {
                "schema": SCHEMA,
                "run_id": "synthetic",
                "base_source_commit": "a" * 40,
                "environment": {"python": "local", "z3-solver": "local"},
                "input_manifest_sha256": "a" * 64,
                "driver_sha256": {
                    "question_comparison.py": "a" * 64,
                    "question_comparison_custodian.py": "a" * 64,
                },
                "selection_algorithm": SELECTION,
                "solver_budget": SOLVER_BUDGET,
                "source_packets": pins,
            }
        ),
    )
    readings_path = bindings / "readings.jsonl"
    data = _jsonl(rows)
    readings_sha = _store(readings_path, data)
    binding_sha = _store(
        bindings / "binding-freeze.json",
        _canonical(
            {
                "schema": BINDING_SCHEMA,
                "readings_sha256": readings_sha,
                "code_sha256": {
                    name: _sha((ROOT / "bench" / name).read_bytes())
                    for name in ("question_bindings.py", "question_binding_study.py")
                },
            }
        ),
    )
    frozen = tmp_path / "frozen"
    run(bindings, binding_sha, review, review_sha, frozen)
    run_sha = _sha((frozen / "manifest.json").read_bytes())
    first, second = tmp_path / "first", tmp_path / "second"
    result = replay(frozen, run_sha, bindings, review, first)
    assert result["summary"]["verified_witnesses"] == 3
    assert replay(frozen, run_sha, bindings, review, second) == result
    assert all(path.read_bytes() == (second / path.name).read_bytes() for path in first.iterdir())
    readings_path.write_bytes(data + b" ")
    rejected = tmp_path / "rejected"
    with pytest.raises(ValueError, match="Frozen artifact hash differs: readings.jsonl"):
        replay(frozen, run_sha, bindings, review, rejected)
    assert not rejected.exists()
