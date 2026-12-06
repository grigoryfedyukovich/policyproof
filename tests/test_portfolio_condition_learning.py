from bench.portfolio_condition_learning import ARMS, _calibrate, evaluate, fit, prepare
from bench.portfolio_supervision_comparison import _digest_doc
from bench.roadmap_full_inputs import read, seal


def test_calibration_prefers_an_exact_case_over_selecting_every_unit():
    case = {"id": "case", "fixed_answers": {"b1": "yes"}, "conditions": {"b1": ["required"]}}
    scores = {arm: [("b1", "required", .9), ("b1", "background", .3)] for arm in ARMS}
    result = _calibrate([case], [scores], "supervised")
    assert result["threshold"] == .9
    assert result["calibration"]["exact_cases"] == 1


def test_split_keeps_held_out_documents_out_of_fit(tmp_path):
    supervision, out = tmp_path / "supervision", tmp_path / "study"
    rows, docs = [], {}
    for i in range(68):
        url = f"urn:policy:{i}"
        primary = f"<li>A permit is required under policy {i}.</li>"
        secondary = f"<li>An inspection is required under policy {i}.</li>"
        doc = {"url": url, "contents": [primary, secondary, "<p>Contact the office for advice.</p>"]}
        docs[url] = doc
        rows.append({"id": f"case-{i}", "url": url, "document_sha256": _digest_doc(doc),
                     "question": "Can I apply?", "scenario": "A permit has not been reported.",
                     "annotation": {"answers": [["yes", [primary] if i < 34 else [primary, secondary]]]}})
    seal(supervision / "train-conditioned.json", rows)
    seal(supervision / "train-documents.json", docs)
    reserved = tmp_path / "reserved.json"
    seal(reserved, [{"url": rows[0]["url"], "document_sha256": rows[0]["document_sha256"]}])
    manifest = prepare(supervision, reserved, [], out)
    assert [manifest["splits"][role]["cases"] for role in ("training", "calibration", "evaluation")] == [3, 32, 32]
    parts = {key: {case["url"] for case in read(out / val["path"])} for key, val in manifest["splits"].items()}
    assert parts["training"].isdisjoint(parts["calibration"] | parts["evaluation"])
    assert parts["calibration"].isdisjoint(parts["evaluation"])
    assert rows[0]["url"] not in set().union(*parts.values())
    key = out / manifest["splits"]["evaluation"]["path"]
    held = key.with_suffix(".held")
    key.rename(held)
    fit(out)
    held.rename(key)
    result = evaluate(out)
    assert sum(result["paired_exact_changes"].values()) == 32
