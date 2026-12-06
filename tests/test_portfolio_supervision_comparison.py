from bench.portfolio_supervision_comparison import _decode, _pack_group, _paired_groups


def test_conditions_resolve_to_original_source_units():
    source = {"u001": "<p>A permit is required.</p>", "u002": "<li>Payment is due.</li>"}
    raw = {"branches": [{"answer": "yes", "condition_ids": ["u001"]}]}
    assert _decode(raw, source) == [["yes", ["<p>A permit is required.</p>"]]]
    for invalid in (["u000"], ["u001", "u001"], [{"quote": source["u001"]}]):
        assert _decode({"branches": [{"answer": "yes", "condition_ids": invalid}]}, source) is None
    assert _decode({"branches": []}, source) == []


def test_paired_grouping_includes_every_case_once_under_byte_limit():
    payloads = {str(i): {"instruction": "Fix", "schema": {}, "inputs": {"text": "x" * size}}
                for i, size in enumerate([13_500] * 4 + [5_500] * 4 + [3_500] * 4)}
    groups = _paired_groups(payloads)
    assert sorted(cid for group in groups for cid in group) == sorted(payloads)
    assert all(len(group) <= 5 and len(_pack_group(payloads, group)) <= 46_000 for group in groups)
