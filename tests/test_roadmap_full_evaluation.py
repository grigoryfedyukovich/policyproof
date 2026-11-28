from bench.roadmap_full_evaluation import evaluate
from bench.roadmap_full_inputs import canonical

QUOTE = "You may apply within three months after arriving in the United Kingdom."


def _row(answer, *, source=None, quote=QUOTE, tokens=20):
    return {
        "status": "completed",
        "result": {
            "answer": answer,
            "evidence": {"source": source, "quote": quote} if source is not None else None,
        },
        "cost": {"model_calls": 0.5, "tokens": tokens, "latency_ms": None},
    }


def test_evaluate_keeps_corpus_denominator_and_seals_source_and_published_scores(tmp_path):
    cases = {
        case_id: {"url": "https://www.gov.uk/sample", "scenario": "X", "question": "Can X apply?"}
        for case_id in ("dev", "test", "failed")
    }
    labels = {
        "dev": {"split": "dev", "published": "no"},
        "test": {"split": "test_no_answer", "published": "unadjudicated"},
        "failed": {"split": "test_no_answer", "published": "unadjudicated"},
    }
    initial = {
        "A": {
            "dev": _row("yes", source="S", quote="You may apply."),
            "test": _row("abstain"),
            "failed": _row("abstain"),
        },
        "referenceA": {"dev": _row("yes", source="S"), "test": _row("hold")},
    }
    final = {
        "B": {"dev": _row("yes", source="S"), "test": _row("abstain"), "failed": _row("abstain")},
        "C": {"dev": _row("yes", source="S"), "test": _row("yes", source="extra")},
        "D": {"dev": _row("yes", source="S"), "test": _row("no", source="extra")},
        "referenceB": {"dev": _row("yes", source="S"), "test": _row("hold")},
        "referenceC": {"dev": _row("yes", source="S"), "test": _row("yes", source="extra")},
    }
    acquisition = {
        case_id: {
            "A_gap_cost": initial["A"][case_id]["cost"],
            "C_model_cost": {"model_calls": 0.5, "tokens": 10},
            "B_sources": 2,
            "C_sources": 0 if case_id == "failed" else 1,
            "C_selection_failure": "timeout" if case_id == "failed" else None,
        }
        for case_id in cases
    }

    result = evaluate(tmp_path, cases, labels, initial, final, acquisition)
    assert result["split_counts"] == {"dev": 1, "test_no_answer": 2}
    score = result["score"]
    assert score["case_count"] == 3
    assert score["arms"]["A"]["polarity_correct"] == 1
    assert score["arms"]["B"]["grounded_correct"] == 1
    assert score["arms"]["C"]["failure"] == score["arms"]["D"]["failure"] == 1
    assert score["contrasts"]["B-A"]["transition_case_ids"]["grounding_only_support"] == ["dev"]
    assert score["contrasts"]["C-A"]["transition_case_ids"]["reference_changed"] == ["test"]
    assert score["contrasts"]["D-C"]["transition_case_ids"]["correct_commitment_lost"] == ["test"]
    assert score["cases"][0]["arms"]["A"]["grounded"] is None
    assert score["cases"][1]["arms"]["D"]["reference"] == "yes"
    assert result["cases"][2]["C_selection_failure"] == "timeout"
    assert result["source_dispositions"]["C"] == {
        "unchanged": 1,
        "hold_to_binary": 1,
        "unadjudicated": 1,
    }

    assert score["arms"]["C"]["cost"]["tokens"]["complete_total"] == 130
    assert score["arms"]["C"]["cost"]["model_calls"]["complete_total"] == 4
    assert result["physical_cost_by_lane"]["C"]["tokens"]["observed_total"] == 40
    assert result["physical_cost_by_lane"]["C_acquisition"]["model_calls"]["observed_total"] == 1.5
    published = result["published_dev_score"]
    assert published["case_count"] == 1
    assert published["arms"]["B"]["wrong"] == 1
    assert (tmp_path / "evaluation.json").read_bytes() == canonical(result)
    assert "Published development cases: **1**" in (tmp_path / "report.md").read_text()
    assert evaluate(tmp_path, cases, labels, initial, final, acquisition) == result
