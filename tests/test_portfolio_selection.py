import json

import pytest

from bench.portfolio_compact import CandidateReply
from bench.portfolio_recovery import run
from bench.portfolio_runtime import RESPONSE_BYTES, Packet
from bench.portfolio_selection import (
    ComparisonReply,
    PropositionComparison,
    QuantityComparison,
    ScopedComparison,
    collect_quantities,
    fallback,
    main,
    request,
    run_checker,
    select,
    select_guarded,
)
from bench.roadmap_full_inputs import canonical, digest


@pytest.fixture
def packet():
    return Packet(question="Can I apply?", scenario="I did not receive a transfer.", policy=(
        "Recipients of a transfer can apply.\n"
        "People who made a transfer can apply if they hold a permit."
    ))


def candidate(answer, rationale, **fields):
    return CandidateReply(answer=answer, rationale=rationale, **fields)


def checked(packet, pool, findings, *, sha=None):
    wire = request(packet, pool)
    checks = {}
    for variant, reply in json.loads(wire)["candidates"].items():
        if reply["rationale"] in findings:
            status, premise, refs = findings[reply["rationale"]]
            checks[variant] = dict(status=status, premise=premise, references=refs, reason=reply["rationale"])
    return select(packet, pool, comparison=ComparisonReply.model_validate({"checks": checks}),
                  request_sha256=sha or digest(wire))


def test_reversal_and_unresolved_condition_preserve_useful_explanation(packet):
    earlier = candidate("abstain", "A permit is needed if you made the transfer.", conditions=["Permit unknown"])
    later = candidate("yes", "Anyone who made a transfer can apply.")
    result = checked(packet, {"initial": earlier, "ordinary": later}, {
        earlier.rationale: ("supported", "open", ["P2"]),
        later.rationale: ("supported", "open", ["P2"]),
    })
    assert result["selection"] == "initial"
    assert result["conditions"] == earlier.conditions
    assert {row["status"] for row in result["source_trace"].values()} == {"supported", "open_premise"}


def test_competing_same_polarity_uses_actual_grounds(packet):
    packet = packet.model_copy(update={"scenario": "I received a transfer."})
    earlier = candidate("abstain", "Permit status is unknown.")
    citation = candidate("yes", "The applicant holds a permit.")
    ordinary = candidate("yes", "The applicant received a transfer and can apply under that route.")
    pool = {"initial": earlier, "citation": citation, "ordinary": ordinary}
    findings = {citation.rationale: ("unsupported", "open", ["P2", "S1"]),
                ordinary.rationale: ("supported", "irrelevant", ["P1", "S1"])}
    result = checked(packet, pool, findings)
    assert result["selection"] == "ordinary"
    assert result["rationale"] == ordinary.rationale
    assert result["verification"] == "unverified"
    assert checked(packet, pool, findings, sha="wrong")["selection_reason"] == "unbound_comparison"
    assert checked(packet, pool, {ordinary.rationale: ("supported", "resolved", ["P999"])})["answer"] == "abstain"


@pytest.mark.parametrize("both_supported", [False, True])
def test_conflicting_commitments_require_a_supported_resolution(packet, both_supported):
    initial = candidate("yes", "The recipient rule applies.")
    citation = candidate("no", "The applicant was not a recipient.")
    result = checked(packet, {"initial": initial, "citation": citation}, {
        initial.rationale: ("supported" if both_supported else "unsupported", "resolved", ["P1", "S1"]),
        citation.rationale: ("supported", "resolved", ["P1", "S1"]),
    })
    assert result["answer"] == ("abstain" if both_supported else "no")
    assert result["selection"] == (None if both_supported else "citation")


def test_overfull_citations_keep_substantive_reply_and_all_raw_citations(packet):
    raw = json.dumps({"answer": "no", "rationale": "The recipient rule does not apply.",
                      "target_span": packet.question, "basis": "case", "evidence": [
                          {"source": "P", "quote": f"citation {i}"} for i in range(6)
                      ]})
    result = run(packet, lambda _: raw.encode(), capture_evidence=True)
    assert result["answer"] == "no"
    assert result["evidence"]["status"] == "unavailable"
    assert result["captures"][0]["optional_evidence"] == "invalid_preserved_in_raw_reply"
    assert result["captures"][0]["reply"] == raw


def test_simple_fallback_keeps_initial_commitment_and_uses_citation_on_abstention(packet):
    initial = candidate("no", "The recipient rule does not apply.")
    citation = candidate("yes", "The applicant is eligible under another route.")
    abstain = candidate("abstain", "Permit status is unknown.", conditions=["A permit would allow it."])
    assert fallback(packet, initial, citation)["selection"] == "initial"
    assert fallback(packet, abstain, citation)["selection"] == "citation"
    assert fallback(packet, abstain, None)["conditions"] == abstain.conditions
    assert fallback(packet, None, None)["answer"] == "failure"


@pytest.mark.parametrize(("scope", "commitment", "answer", "status"), [
    ("policy_rule", "conditional_route", "yes", "supported"),
    ("policy_rule", "personal_outcome", "abstain", "open_premise"),
    ("personal_outcome", "conditional_route", "abstain", "open_premise"),
    ("compound", "personal_outcome", "abstain", "open_premise"),
    ("unclear", "conditional_route", "abstain", "uncertain"),
])
def test_open_premise_only_allows_a_supported_general_claim(packet, scope, commitment, answer, status):
    earlier = candidate("abstain", "The permit status is unknown.", conditions=["A permit would allow it."])
    alternative = candidate("yes", "A sender can apply if they hold a permit.", conditions=earlier.conditions)
    pool = {"initial": earlier, "citation": alternative}
    wire = request(packet, pool, scoped=True)
    checks = {
        variant: dict(status="supported", premise="open", references=["P2"], reason="Permit status is unknown.",
                      commitment=commitment if row["answer"] == "yes" else "abstention")
        for variant, row in json.loads(wire)["candidates"].items()
    }
    comparison = ScopedComparison.model_validate({"target_scope": scope, "checks": checks})
    result = select(packet, pool, comparison=comparison, request_sha256=digest(wire))
    assert result["answer"] == answer
    assert result["conditions"] == earlier.conditions
    assert result["target_scope"] == scope
    assert next(row for row in result["source_trace"].values() if row["lanes"] == ["citation"])["status"] == status
    stale = select(packet, pool, comparison=comparison, request_sha256=digest(request(packet, pool)))
    assert stale["selection_reason"] == "unbound_comparison"


@pytest.mark.parametrize(("second", "selected"), [
    ("yes", "citation"), ("no", "initial"), ("abstain", "initial"),
    ("missing", "initial"), ("unbound", "initial"),
])
def test_compound_binary_needs_an_aligned_finding_for_every_part(packet, second, selected):
    packet = packet.model_copy(update={"question": "Can I apply, and will I receive a permit?"})
    earlier = candidate("abstain", "The rule offers an application. Permit approval remains open.",
                        conditions=["Approval is unresolved."])
    later = candidate("yes", "I can apply and I will be approved.")
    pool = {"initial": earlier, "citation": later}
    wire = request(packet, pool, propositions=True)
    targets = {"p1": {"span": "Can I apply", "scope": "policy_rule"},
               "p2": {"span": "will I receive a permit?", "scope": "personal_outcome"}}
    first = dict(status="supported", premise="resolved", commitment="policy_rule",
                 answer="yes", references=["P2"], reason="The rule offers a route.")
    unresolved = dict(status="supported", premise="open", commitment="abstention",
                      answer="abstain", references=["P2"], reason="Approval remains open.")
    checks = {}
    for variant, row in json.loads(wire)["candidates"].items():
        checks[variant] = {"p1": first}
        if row["answer"] == "abstain" or second == "abstain":
            checks[variant]["p2"] = unresolved
        elif second != "missing":
            checks[variant]["p2"] = dict(status="supported", premise="resolved", commitment="personal_outcome",
                                         answer="yes" if second == "unbound" else second,
                                         references=["P999" if second == "unbound" else "P1"],
                                         reason="The provision determines the outcome.")
    review = PropositionComparison.model_validate({"propositions": targets, "checks": checks})
    result = select(packet, pool, comparison=review, request_sha256=digest(wire))
    assert result["selection"] == selected
    assert result["answer"] == ("yes" if selected == "citation" else "abstain")
    assert result["conditions"] == ([] if selected == "citation" else earlier.conditions)
    for target in result["propositions"].values():
        assert packet.question[target["start"]:target["end"]] == target["span"]
    alias = review.model_copy(update={"propositions": {"p1": review.propositions["p1"].model_copy(
        update={"span": packet.question}
    )}})
    result = select(packet, pool, comparison=alias, request_sha256=digest(wire))
    assert result["selection"] == "initial"
    assert result["propositions"] is None
    assert all(row["status"] == "unbound_propositions" for row in result["source_trace"].values())


@pytest.mark.parametrize(("quantity_line", "quantity_quote", "claim", "status", "expected"), [
    ("P3", "estate asset", "The transferred sum counts as an estate asset.", "supported", "yes"),
    ("P2", "tax allowance", "The transferred sum counts as an estate asset.", "quantity_mismatch", "abstain"),
    ("P2", "estate asset", "The transferred sum counts as an estate asset.", "unbound_quantity", "abstain"),
    ("P3", "estate asset", "The amount counts as an estate asset.", "unbound_candidate_claim", "abstain"),
    ("P3", "estate asset", None, "unbound_candidate_claim", "abstain"),
])
def test_distinct_quantities_preserve_a_sourced_partial_answer(quantity_line, quantity_quote, claim, status, expected):
    reset = "Your tax allowance resets after the transfer."
    packet = Packet(
        question="Will my tax allowance reset, and does the transferred sum count as an estate asset?",
        scenario="I made the transfer and it is confirmed.",
        policy=f"{reset}\nThe estate's tax allowance increases.\nA confirmed transfer counts as an estate asset.",
    )
    earlier = candidate("abstain", f"{reset} The estate issue remains open.")
    later = candidate("yes", f"{reset} The transferred sum counts as an estate asset.")
    pool = {"initial": earlier, "ordinary": later}
    wire = request(packet, pool, quantities=True)
    targets = {
        "p1": {"span": "Will my tax allowance reset", "scope": "personal_outcome", "quantity_span": "tax allowance"},
        "p2": {"span": "does the transferred sum count as an estate asset?", "scope": "personal_outcome",
               "quantity_span": "estate asset"},
    }
    first = dict(status="supported", premise="resolved", commitment="personal_outcome", answer="yes",
                 references=["P1", "S1"], reason="The first provision applies.", claim_span=reset,
                 policy_quantity={"line": "P1", "span": "tax allowance"})
    second = dict(status="supported", premise="resolved", commitment="personal_outcome", answer="yes",
                  references=[quantity_line, "S1"], reason="The finding relies on the stated quantity.",
                  claim_span=claim, policy_quantity={"line": quantity_line, "span": quantity_quote})
    open_part = dict(status="uncertain", premise="open", commitment="abstention", answer="abstain",
                     references=["P2"], reason="The candidate leaves the issue open.",
                     claim_span=None, policy_quantity=None)
    checks = {key: {"p1": first, "p2": second if row["answer"] == "yes" else open_part}
              for key, row in json.loads(wire)["candidates"].items()}
    review = QuantityComparison.model_validate({"propositions": targets, "checks": checks})
    result = select(packet, pool, comparison=review, request_sha256=digest(wire))

    assert result["answer"] == expected
    later_trace = next(row for row in result["source_trace"].values() if row["lanes"] == ["ordinary"])
    assert later_trace["parts"]["p2"]["status"] == status
    if expected == "yes":
        assert result["selection"] == "ordinary"
        assert "partial_answers" not in result
    else:
        assert result["selection"] is None
        assert result["selection_reason"] == "partial_source_findings"
        assert result["partial_answers"] == [{"proposition": "Will my tax allowance reset", "answer": "yes",
                                              "claim": reset, "candidate": "initial", "references": ["P1", "S1"]}]
        assert reset in result["rationale"]
        assert claim is None or claim not in result["rationale"]


@pytest.mark.parametrize(("scenario", "status"), [
    ("The business allowance exists. I transferred some of my personal allowance.", "supported"),
    ("I transferred some of my allowance.", "quantity_mismatch"),
    ("I transferred some of my personal allowance, and later I used my business allowance.", "quantity_mismatch"),
    ("I transferred some of her personal allowance.", "quantity_mismatch"),
])
def test_short_owned_quantity_needs_an_unambiguous_scenario_expansion(scenario, status):
    claim = "Your Personal Allowance resets."
    packet = Packet(question="Will my allowance reset?", scenario=scenario, policy=claim)
    pool = {"initial": candidate("abstain", "I am unsure."), "citation": candidate("yes", claim)}
    wire = request(packet, pool, quantities=True)
    found = next(key for key, row in json.loads(wire)["candidates"].items() if row["answer"] == "yes")
    review = QuantityComparison.model_validate({
        "propositions": {"p1": {"span": packet.question, "scope": "personal_outcome", "quantity_span": "my allowance"}},
        "checks": {found: {"p1": {"answer": "yes", "status": "supported", "premise": "resolved",
                                  "reason": "The rule sets out whose balance resets.", "commitment": "personal_outcome",
                                  "references": ["P1"], "claim_span": claim,
                                  "policy_quantity": {"line": "P1", "span": "Your Personal Allowance"}}}},
    })
    result = select(packet, pool, comparison=review, request_sha256=digest(wire))
    part = result["source_trace"][found]["parts"]["p1"]
    assert part["status"] == status
    if status == "supported":
        assert result["selection"] == "citation"
        assert part["quantity_alias"] == {"reference": "S1", "text": "my personal allowance"}
    else:
        assert result["selection"] == "initial"


def narrow_comparison(packet, pool, initial_status, *, claim=None, references=None):
    wire = request(packet, pool, quantities=True)
    checks = {}
    for variant, row in json.loads(wire)["candidates"].items():
        primary = row["answer"] == "yes"
        checks[variant] = {"p1": {
            "status": initial_status if primary else "supported",
            "premise": "resolved", "reason": "The application rule is in the policy.",
            "references": (references or ["P1"]) if primary else ["P1"],
            "commitment": "personal_outcome", "answer": row["answer"],
            "claim_span": claim if primary else row["rationale"], "policy_quantity": None,
        }}
    obj = {"propositions": {"p1": {"span": packet.question, "scope": "personal_outcome", "quantity_span": None}},
           "checks": checks}
    return wire, obj


@pytest.mark.parametrize(("status", "claim", "references", "expected"), [
    ("unsupported", "I qualify.", ["P1"], "citation"),
    ("uncertain", "I qualify.", ["P1"], "initial"),
    ("unsupported", "Absent phrase.", ["P1"], "initial"),
    ("unsupported", "I qualify.", ["P99"], "initial"),
    ("supported", "I qualify.", ["P1"], "initial"),
])
def test_guard_requires_bound_rejection_before_overriding(packet, status, claim, references, expected):
    initial = candidate("yes", "I qualify.", conditions=["Keep this condition with the original."])
    pool = {"initial": initial, "citation": candidate("no", "The applicant did not receive a transfer.")}
    wire, obj = narrow_comparison(packet, pool, status, claim=claim, references=references)
    result = collect_quantities(packet, pool, wire, canonical(obj))
    assert result["checker_receipt"]["status"] == "accepted"
    assert result["selection"] == expected
    if expected == "initial":
        assert result["conditions"] == initial.conditions


@pytest.mark.parametrize(("raw", "received", "status"), [
    (None, True, "missing_reply"),
    (b'{"propositions":', True, "invalid_reply"),
    (b'{"checks":{},"checks":{}}', True, "invalid_reply"),
    (b" " * (RESPONSE_BYTES + 1), True, "oversized_reply"),
    (b"{}", False, "unbound_request"),
])
def test_checker_delivery_preserves_citation_fallback(packet, raw, received, status):
    pool = {"initial": candidate("abstain", "I am unsure."),
            "citation": candidate("no", "The applicant did not receive a transfer.")}
    wire = request(packet, pool, quantities=True)
    submitted = wire if received else wire + b"\n"
    result = collect_quantities(packet, pool, submitted, raw)
    assert result["selection"] == "citation"
    assert result["answer"] == "no"
    assert result["checker_receipt"] == {
        "status": status, "request_sha256": digest(submitted), "reply_sha256": digest(raw) if raw is not None else None,
    }


@pytest.mark.parametrize("complete", [True, False])
def test_transposition_requires_every_expected_variant(packet, complete):
    pool = {"initial": candidate("yes", "I qualify."), "citation": candidate("no", "The recipient rule does not apply.")}
    wire, obj = narrow_comparison(packet, pool, "unsupported", claim="I qualify.")
    transposed = {variant: row["p1"] for variant, row in obj["checks"].items()}
    if not complete:
        transposed.pop(next(iter(transposed)))
    raw = canonical(obj | {"checks": {"p1": transposed}})
    result = collect_quantities(packet, pool, wire, raw)
    assert result["checker_receipt"]["reply_sha256"] == digest(raw)
    if complete:
        assert result["checker_receipt"]["normalization"] == "transposed_checks"
        assert result["checker_receipt"]["normalized_sha256"] == digest(canonical(obj))
        assert result["selection"] == "citation"
    else:
        assert result["checker_receipt"]["status"] == "invalid_reply"
        assert result["selection"] == "initial"


def test_transport_dispatches_one_canonical_request_and_handles_timeout(packet):
    pool = {"initial": candidate("abstain", "I am unsure."),
            "citation": candidate("no", "The applicant did not receive a transfer.")}
    calls = []

    def transport(wire):
        calls.append(wire)
        raise TimeoutError

    result = run_checker(packet, pool, transport)
    assert calls == [request(packet, pool, quantities=True)]
    assert result["checker_receipt"]["status"] == "transport_error"
    assert result["selection"] == "citation"


def test_checker_cli_preserves_fallback_for_invalid_saved_comparison(packet, tmp_path, monkeypatch, capsysbinary):
    input_file = tmp_path / "input.json"
    pool = {"initial": candidate("abstain", "I am unsure."),
            "citation": candidate("no", "The applicant did not receive a transfer."), "ordinary": None}
    input_file.write_bytes(canonical({"inputs": packet.model_dump(), "candidates": {
        name: item.model_dump() if item else None for name, item in pool.items()
    }, "comparison": {"propositions": None}}))
    monkeypatch.setattr("sys.argv", ["portfolio_selection", "select", "--input", str(input_file)])
    main()
    output = json.loads(capsysbinary.readouterr().out)
    assert output["selection_reason"] == "fallback_invalid_comparison"
    assert output["selection"] == "citation"
    comparison = select_guarded(packet, pool, comparison=ComparisonReply(checks={}), request_sha256="stale")
    assert comparison["selection_reason"] == "fallback_unbound_comparison"
    assert comparison["selection"] == "citation"


@pytest.mark.parametrize(("suffix", "accepted"), [
    (b"}", True), (b"}}", True), (b"}}}", False), (b" {}", False), (b"} text", False),
])
def test_collector_recovers_only_the_exact_unambiguous_json_prefix(packet, suffix, accepted):
    pool = {"initial": candidate("yes", "I qualify."), "citation": candidate("no", "The recipient rule does not apply.")}
    wire, obj = narrow_comparison(packet, pool, "unsupported", claim="I qualify.")
    prefix = canonical(obj)
    raw = prefix + suffix
    result = collect_quantities(packet, pool, wire, raw)
    receipt = result["checker_receipt"]
    assert receipt["reply_sha256"] == digest(raw)
    if accepted:
        assert receipt["status"] == "accepted"
        assert receipt["accepted_prefix_sha256"] == digest(prefix)
        assert result["selection"] == "citation"
    else:
        assert receipt["status"] == "invalid_reply"
        assert "accepted_prefix_sha256" not in receipt
        assert result["selection"] == "initial"
