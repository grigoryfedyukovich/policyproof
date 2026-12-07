import json
import subprocess
import sys

from bench.portfolio_citation_check import check_citations, list_occurrences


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
