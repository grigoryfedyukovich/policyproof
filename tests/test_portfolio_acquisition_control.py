from dataclasses import replace

from bench import portfolio_acquisition_control as control
from bench.roadmap_full_inputs import digest


def validated(row):
    return row if row == {"answer": "abstain"} else None


def test_exact_rows_survive_malformed_missing_and_duplicate_case_ids():
    raw = (
        b'{"results":{"ok":{"answer":"abstain"},"but ":"not the registered ID",'
        b'"duplicate":{"answer":"abstain"},"duplicate":{"answer":"abstain"},'
        b'"bad":{"answer":"abstain","answer":"abstain"},'
        b'"bad_schema":{"answer":"no"},"null":null}}'
    )
    keys = ("ok", "but", "duplicate", "bad", "bad_schema", "null", "missing")
    result = control.collect_rows(raw, dict.fromkeys(keys, validated))
    assert result.raw_sha256 == digest(raw)
    assert result.rows == {"ok": {"answer": "abstain"}}
    assert result.unexpected_ids == ("but ",)
    assert result.statuses == {
        "ok": "accepted",
        "but": "missing",
        "duplicate": "duplicate_id",
        "bad": "invalid_row",
        "bad_schema": "invalid_row",
        "null": "invalid_row",
        "missing": "missing",
    }


def test_ambiguous_envelope_rejects_all_rows():
    for raw in (
        b'{"results":{"ok":{"answer":"abstain"}},"results":{}}',
        b'{"results":{"ok":{"answer":"abstain"}},"other":{}}',
        b'{"results":{"ok":{"answer":"abstain"}}',
        b'{"results":{"ok":{"answer":"abstain"},"other":NaN}}',
    ):
        result = control.collect_rows(raw, {"ok": validated})
        assert result.statuses == {"ok": "envelope_rejected"}
        assert not result.rows


def test_routing_materializes_only_valid_abstentions_and_stops_futile_gate():
    compact = {"yes": {"answer": "yes"}, "hold": {"answer": "abstain"}}
    seen = []

    def pack(case_ids):
        seen.append(case_ids)
        return b"frozen request"

    case = {"hold": control.Opportunity("charities", "open", "open")}
    viable = control.gain_bound(case, control.AdvancementGate(1, 1, 1))
    futile = control.gain_bound(case, control.AdvancementGate(4, 3, 2))
    options = dict(
        budget=control.StageBudget(2, 120000, 48000, 3),
        stage=control.Usage(),
        aggregate_token_stop=300000,
        aggregate=control.Usage(),
        session_cap=5,
    )
    plan = control.plan_routing(compact, ("yes", "hold", "missing"), pack, bound=viable, **options)
    assert plan.cases == ("hold",)
    assert plan.wire == b"frozen request"
    plan = control.plan_routing(compact, ("yes", "hold", "missing"), pack, bound=futile, **options)
    assert plan.wire is None
    assert plan.blockers == (
        "unreachable:adequate_gains",
        "unreachable:gain_families",
        "unreachable:binary_gains",
    )
    assert seen == [("hold",)]


def test_bound_counts_distinct_gain_families_and_retains_established_gains():
    bound = control.gain_bound(
        {
            "a": control.Opportunity("one", "gain", "gain"),
            "b": control.Opportunity("one", "open", "open"),
            "c": control.Opportunity("two", "closed", "open"),
            "d": control.Opportunity("three", "closed", "closed"),
        },
        control.AdvancementGate(2, 2, 3),
    )
    assert bound == control.Bound(2, 1, 3, ("gain_families",))


def test_packet_cost_limits_stage_stop_and_unmetered_attempts():
    budget = control.StageBudget(1, 90000, 48000, 2)
    opts = dict(
        bound=control.Bound(4, 3, 2, ()),
        budget=budget,
        stage=control.Usage(),
        aggregate_token_stop=200000,
        aggregate=control.Usage(),
        session_cap=4,
    )
    assert control.dispatch_blockers(b"yes", **opts) == ()
    assert control.dispatch_blockers(b"x" * 48001, **opts) == (
        "packet_byte_cap",
        "tool_read_cap",
    )
    assert control.dispatch_blockers(b"x" * 36001, **opts) == ("tool_read_cap",)
    assert control.dispatch_blockers(b"x", **(opts | {"stage": control.Usage(1, 90000, True)})) == (
        "unverified_usage",
        "session_cap",
        "stage_observed_token_stop",
    )
    assert control.dispatch_blockers(b"x", **(opts | {"aggregate": control.Usage(4, 200000)})) == (
        "session_cap",
        "aggregate_observed_token_stop",
    )
    assert (
        control.dispatch_blockers(b"x", **(opts | {"budget": replace(budget, packet_bytes=1)}))
        == ()
    )
