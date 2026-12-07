import json
import subprocess
import sys

from bench.portfolio_citation_check import capture_citations, check_citations, list_occurrences


def packet():
    return {
        "question": "Can I apply?",
        "scenario": "",
        "policy": "Anyone can apply.\nSee the form.\nSee the form.",
        "supplemental_evidence": [],
    }


def test_check_is_opt_in_and_isolates_rejected_or_malformed_rows():
    source = packet()
    catalogue = list_occurrences(source)
    primary = catalogue["primary_source_id"]
    assert "policy" not in catalogue
    assert [row[0] for row in catalogue["source_occurrences"][primary]] == ["u0001", "u0002", "u0003"]
    reports = check_citations(source, [
        {"source": primary, "quote": "See the form."},
        {"source": primary, "quote": "Anyone can apply."},
        {"source": primary, "quote": "See the form.", "occurrence": "u0003"},
        {"source": primary, "quote": "See the form.", "first": 3},
    ])["results"]
    assert reports[0] == {"index": 0, "status": "rejected", "reason": "ambiguous_quote_in_source"}
    assert [reports[i]["location"]["occurrences"] for i in (1, 2)] == [[1], [3]]
    assert reports[3] == {"index": 3, "status": "rejected", "reason": "invalid_reference"}


def test_command_line_can_seal_a_source_location_report(tmp_path):
    source = packet()
    primary = list_occurrences(source)["primary_source_id"]
    offered, result = tmp_path / "input.json", tmp_path / "result.json"
    offered.write_text(json.dumps({"inputs": source, "citations": [{"source": primary, "quote": "Anyone can apply."}]}))
    completed = subprocess.run(
        (sys.executable, "-m", "bench.portfolio_citation_check", "bind", "--input", str(offered), "--out", str(result)),
        check=True, capture_output=True, text=True,
    )
    assert completed.stdout == ""
    row, = json.loads(result.read_bytes())["results"]
    assert row["status"] == "bound"
    assert row["location"]["source_start"] == 0
    assert row["location"]["source_end"] == len("Anyone can apply.")


def test_capture_command_round_trips_exactly_the_selected_repeated_quote(tmp_path):
    source = packet()
    primary = list_occurrences(source)["primary_source_id"]
    quote = "See the form."
    start = source["policy"].rindex(quote)
    selection = {"source": primary, "source_start": start, "source_end": start + len(quote)}
    offered = tmp_path / "selection.json"
    offered.write_text(json.dumps({"inputs": source, "selections": [selection]}))
    result = subprocess.run(
        (sys.executable, "-m", "bench.portfolio_citation_check", "capture", "--input", str(offered)),
        check=True, capture_output=True, text=True,
    )
    captured, = json.loads(result.stdout)["results"]
    assert captured["status"] == "captured"
    assert captured["reference"] == {"source": primary, "quote": quote, "occurrence": "u0003"}
    checked, = check_citations(source, [captured["reference"]])["results"]
    assert checked["location"] == captured["location"]


def test_capture_preserves_original_supplement_offsets_and_isolates_invalid_selections():
    source = packet()
    source["supplemental_evidence"] = [
        {"candidate_id": "supplement", "source_url": "https://example.test/policy",
         "source_sha256": "0" * 64, "start": 400, "end": 424, "text": "Apply. Apply.\nApply now."}
    ]
    rows = capture_citations(source, [
        {"source": "supplement", "source_start": 414, "source_end": 424},
        {"source": "supplement", "source_start": 407, "source_end": 412},
        {"source": "supplement", "source_start": 399, "source_end": 405},
        {"source": "supplement", "source_start": True, "source_end": 424},
    ])["results"]
    assert rows[0]["status"] == "captured"
    assert rows[0]["reference"]["occurrence"] == "u0002"
    assert rows[0]["reference"]["quote"] == "Apply now."
    assert rows[0]["location"]["source_start"] == 414
    assert rows[0]["location"]["start"] == 14
    assert rows[1]["reason"] == "ambiguous_quote_in_occurrence"
    assert rows[2]["reason"] == "selection_outside_source"
    assert rows[3]["reason"] == "invalid_selection"
