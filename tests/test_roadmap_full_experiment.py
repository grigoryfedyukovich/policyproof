"""Exercise the four-arms runner without accessing a model provider."""

import json
import sys

import pytest

from bench import roadmap_full_collection as collection
from bench import roadmap_full_experiment as experiment
from bench import roadmap_full_inputs as fixture_inputs
from bench.portfolio_citation_check import check_citations


@pytest.mark.parametrize("record_occurrences", [False, True])
def test_full_evaluation_replays_same_targeted_evidence(tmp_path, monkeypatch, record_occurrences):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    main = "https://www.gov.uk/main-scheme"
    extra = "https://www.gov.uk/programme-register"
    documents = [
        {"url": main, "contents": ["<p>Registered members are eligible to apply.</p>"]},
        {"url": extra, "contents": ["<p>Taylor is a registered member of the programme.</p>"]},
    ]
    case = {"id": "dev-1", "url": main, "question": "Can Taylor apply?", "scenario": "Taylor asks."}
    inputs = {
        "documents": documents,
        "dev": [{**case, "not_answerable": False, "answers": [["yes", []]]}],
        "test_no_answer": [{**case, "id": "test-1"}],
    }
    for name, rows in inputs.items():
        (corpus / f"{name}.json").write_text(json.dumps(rows))

    calls = []

    def fake_jobs(root, jobs, argv, cwd, **settings):
        terminals = {}
        for job, raw in jobs.items():
            prompt, body = raw.decode().split("\nINPUT:\n", 1)
            data = json.loads(body)
            assert "answers" not in data and "not_answerable" not in data
            if root.parent.name == "02-acquisition":
                rows = {
                    key: {"selected": [row["evidence"][0]["candidate_id"]], "rationale": "member"}
                    for key, row in data["cases"].items()
                }
            else:
                reference = "unadjudicated" in prompt
                structured = "possibilities" in prompt and root.parent.name == "04-final"
                rows = {}
                for key, row in data["cases"].items():
                    item = {
                        "answer": "yes" if row["evidence"] else "hold" if reference else "abstain",
                        "evidence": None,
                        "rationale": "membership is required",
                    }
                    if row["evidence"]:
                        item["evidence"] = {
                            "source": row["evidence"][0]["candidate_id"],
                            "quote": row["evidence"][0]["text"],
                        }
                    if not reference:
                        item["gap"] = (
                            "Is Taylor a registered member?" if not row["evidence"] else None
                        )
                    if structured:
                        item.update(possibilities=["yes"], direction="sufficient")
                    rows[key] = item
            calls.append((root.parent.name, data))
            terminals[job] = {
                "status": "completed",
                "reply": {"results": rows},
                "input_tokens": 20,
                "output_tokens": 10,
                "latency_ms": 4,
            }
        return terminals

    monkeypatch.setattr(collection, "run_jobs", fake_jobs)
    monkeypatch.setattr(experiment, "native_argv", lambda cwd: ["fake-native"])
    monkeypatch.setattr(
        fixture_inputs,
        "SPLITS",
        {
            "dev": ("dev.json", 1),
            "test_no_answer": ("test_no_answer.json", 1),
        },
    )
    out = tmp_path / "out"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "roadmap_full_experiment",
            "--corpus",
            str(corpus),
            "--output",
            str(out),
            "--cwd",
            str(tmp_path / "isolated"),
            "--live",
            *(["--record-citation-occurrences"] if record_occurrences else []),
        ],
    )
    experiment.main()
    assert len(calls) == 8
    final_cases = [data for name, data in calls if name == "04-final"]
    assert len(final_cases) == 3 and final_cases[1] == final_cases[2]
    seal = json.loads((out / "02-acquisition" / "evidence-selection.json").read_text())
    assert len(seal) == 2 and all(entry["C_sources"] == 1 for entry in seal.values())
    receipts_path = out / "02-acquisition" / "acquisition-citations.json"
    assert receipts_path.is_file() == record_occurrences
    if record_occurrences:
        receipts = fixture_inputs.read(receipts_path)["arms"]
        packets = fixture_inputs.read(out / "matched-public-packets.json")
        for lane, view in (("B", "B"), ("C", "C_and_D")):
            assert receipts[lane].keys() == packets[view].keys()
            for cid, row in receipts[lane].items():
                packet = packets[view][cid]
                inputs = {"question": packet["question"], "scenario": packet["scenario"],
                          "policy": "Registered members are eligible to apply.",
                          "supplemental_evidence": packet["evidence"]}
                assert row["packet_sha256"] == fixture_inputs.digest(fixture_inputs.canonical(packet))
                assert row["citation_input_sha256"] == fixture_inputs.digest(fixture_inputs.canonical(inputs))
                record, = row["citations"]
                assert record["status"] == "captured"
                assert "reference" not in packet["evidence"][0]
                bound, = check_citations(inputs, [record["reference"]])["results"]
                assert bound["location"]["source_start"] == packet["evidence"][0]["start"]
                assert bound["location"]["source_end"] == packet["evidence"][0]["end"]
    assert (out / "evaluation.json").is_file()
    experiment.main()
