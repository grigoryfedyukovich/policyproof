import json

from bench import portfolio_full_experiment, portfolio_native, roadmap_full_collection
from bench.portfolio_admission import project_candidate
from bench.portfolio_native import _policy_projection, convert, prepare, prompt
from bench.portfolio_pipeline import evidence_views
from bench.roadmap_full_inputs import policy_id

CASE = {
    "url": "https://www.gov.uk/permit",
    "question": "May I apply for a permit?",
    "scenario": "I am 18.",
}
RULE = "People aged 18 or over may apply."
SUPPLEMENT = {
    "candidate_id": "arc-example",
    "source_url": "https://www.gov.uk/permit-guidance",
    "text": RULE,
}


def test_duplicate_quote_is_attributed_by_sealed_source_offset():
    packet = {**CASE, "evidence": [SUPPLEMENT]}
    policy, spans = _policy_projection(packet, RULE)
    source, start, end = spans[1]
    request = {
        "public": {"policy_text": policy},
        "citation_catalog": [
            {
                "citation_id": "c001",
                "source": "policy_text",
                "start": 0,
                "end": len(RULE),
                "quote": RULE,
            },
            {
                "citation_id": "c002",
                "source": "policy_text",
                "start": start,
                "end": end,
                "quote": RULE,
            },
        ],
    }
    proposal = {
        "answer": "yes",
        "interpretation": {"yes_means": "The person may apply."},
        "grounds": [
            {"kind": "source_rule", "claim": "Adults may apply.", "evidence_ids": ["c002", "c001"]}
        ],
        "decisive_ground_indices": [0],
        "rationale": "The applicant is 18.",
        "uncertainties": [],
    }
    result = convert(request, proposal, packet, RULE)
    assert result["evidence"] == {"source": source, "quote": RULE}
    ground = project_candidate(result)["grounds"]["decisive"][0]
    assert [c["source"] for c in ground["evidence"]] == [source, policy_id(RULE)]


def test_empty_supplements_keep_exact_original_prediction_and_reference_view():
    alias = "c-" + "1" * 24
    original = prompt(prepare(alias, CASE, RULE))
    empty = {**CASE, "evidence": []}
    augmented = {**CASE, "evidence": [SUPPLEMENT]}
    assert prompt(prepare(alias, empty, RULE)) == original
    assert prompt(prepare(alias, augmented, RULE)) != original
    views, keys = evidence_views({"N": {"q": CASE}, "B": {"q": augmented}, "C": {"q": empty}})
    assert len(views) == 2 and keys["N"] == keys["C"] != keys["B"]


def test_full_portfolio_pipeline_replays_and_scores_blind_views(tmp_path, monkeypatch):
    rule = "Residents aged 18 or over may apply."
    lookup = "https://www.gov.uk/permit-records"
    sources = {CASE["url"]: rule, lookup: "A permanent permit may be renewed."}
    cases = {"one": CASE}
    labels = {"one": {"published": "yes", "split": "dev", "index_id": "dev-1"}}
    seen = []

    def fake_batch(root, jobs, argv, cwd, **kwargs):
        replies = {}
        for job, raw in jobs.items():
            data = json.loads(raw.split(b"\n\nINPUT:\n", 1)[1])
            results = {}
            for case, packet in data["cases"].items():
                stage = root.parent.name
                token = packet["policy"]
                if stage == "03-selection":
                    results[case] = {"selected": [], "rationale": "No applicable addition."}
                elif stage == "04-matched-repeat":
                    results[case] = {
                        "answer": "abstain",
                        "gap": "Residency is unknown.",
                        "evidence": None,
                        "rationale": "Residency is unknown.",
                    }
                else:
                    assert "candidate" not in packet
                    results[case] = {
                        "answer": "hold",
                        "primary": 0,
                        "qualified_answer_resolves": False,
                        "interpretations": [
                            {
                                "scope": "eligibility",
                                "proposition": "The person may apply.",
                                "answer": "hold",
                                "basis": "necessary",
                                "rule_evidence": [{"source": token, "quote": rule}],
                                "fact_evidence": [],
                                "gap": "The person's residency is unknown.",
                                "rationale": "Residency is an operative prerequisite.",
                            }
                        ],
                    }
                seen.append(stage)
            replies[job] = {"status": "completed", "reply": {"results": results}}
        return replies

    def fake_direct(root, jobs, argv, cwd, **kwargs):
        return dict.fromkeys(jobs, {"status": "timeout"})

    monkeypatch.setattr(roadmap_full_collection, "run_jobs", fake_batch)
    monkeypatch.setattr(portfolio_native, "run_jobs", fake_direct)
    monkeypatch.setattr(portfolio_full_experiment, "physical_cost", lambda _: {"stages": {}})
    monkeypatch.setattr(portfolio_full_experiment, "historical_refs", lambda *_: {})
    out = tmp_path / "out"
    args = (
        out,
        tmp_path,
        ["fake"],
        1,
        cases,
        sources,
        labels,
        {"one": "c-" + "a" * 24},
        cases,
        sources,
        tmp_path,
        False,
    )
    portfolio_full_experiment.run(*args)
    score = json.loads((out / "evaluation.json").read_bytes())
    assert score["case_count"] == 1
    assert score["policies"]["N"]["published_binary"]["failure"] == 1
    assert score["policies"]["N>R>R2"]["published_binary"]["abstain"] == 1
    assert seen.count("09-source-views") == 4  # N/C share one view; B has another.
    portfolio_full_experiment.run(*args)
