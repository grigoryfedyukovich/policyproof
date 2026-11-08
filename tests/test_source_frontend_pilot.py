import sys
from pathlib import Path

from app.dsl.ast import Expr
from app.translation.source_frontend import TargetOutputBinding

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
from source_frontend_pilot import run_case  # noqa: E402


POLICY = (
    "Only one primary account may be held. "
    "Educators may open an additional educator account."
)


def target():
    return TargetOutputBinding(
        target_sha256="e" * 64,
        output_symbol_id="answer",
        output_description="Whether the frozen account question has an affirmative answer.",
        query=Expr.ref("answer"),
    )


def citations():
    first = "Only one primary account may be held."
    second = "Educators may open an additional educator account."
    return [
        {"citation_id": "primary_rule", "start": 0, "end": len(first), "quote": first},
        {
            "citation_id": "educator_exception",
            "start": POLICY.index(second),
            "end": POLICY.index(second) + len(second),
            "quote": second,
        },
    ]


def author_complete(request):
    return {
        "source_request_sha256": request.request_sha256,
        "target_sha256": request.target_sha256,
        "citation_catalog_sha256": request.citation_catalog_sha256,
        "predicates": [
            {
                "predicate_id": "has_primary_account",
                "symbol_id": "has_primary_account",
                "sort": "Bool",
                "role": "fact",
                "description": "Whether the applicant already holds a primary account.",
                "source_quote_ids": ["primary_rule"],
            },
            {
                "predicate_id": "is_educator",
                "symbol_id": "is_educator",
                "sort": "Bool",
                "role": "fact",
                "description": "Whether the applicant is an educator under the exception.",
                "source_quote_ids": ["educator_exception"],
            },
        ],
        "requirements": [
            {
                "requirement_id": "primary_account_limit",
                "kind": "prerequisite",
                "assertion": {
                    "op": "not",
                    "arg": {"op": "ref", "symbol_id": "has_primary_account"},
                },
                "predicate_ids": ["has_primary_account"],
                "applies_when": {"kind": "unconditional"},
                "source_quote_ids": ["primary_rule"],
                "interpretation": "The ordinary account limit applies.",
            },
            {
                "requirement_id": "educator_account_exception",
                "kind": "exception",
                "assertion": {"op": "ref", "symbol_id": "is_educator"},
                "predicate_ids": ["is_educator"],
                "applies_when": {"kind": "unconditional"},
                "source_quote_ids": ["educator_exception"],
                "interpretation": "The educator exception remains explicit.",
            },
        ],
        "gaps": [],
        "source_interpretation": "Both governing source conditions are represented.",
    }


def reviewer_complete(request):
    inventory = request.source_inventory
    return {
        "source_request_sha256": request.source_request_sha256,
        "review_request_sha256": request.request_sha256,
        "target_sha256": request.target_sha256,
        "inventory_sha256": request.source_inventory_sha256,
        "reviewed_predicate_ids": [p.predicate_id for p in inventory.predicates],
        "reviewed_requirement_ids": [r.requirement_id for r in inventory.requirements],
        "complete": True,
        "findings": [],
        "interpretation": "Independent review covers every source predicate and requirement.",
    }


def common(**overrides):
    values = dict(
        target=target(),
        policy_text=POLICY,
        question="May I open this account?",
        scenario="I am an educator and already hold a primary account.",
        citation_catalog=citations(),
        source_author=author_complete,
        source_reviewer=reviewer_complete,
    )
    values.update(overrides)
    return values


def test_incomplete_source_stops_after_author_and_independent_review():
    def incomplete_author(request):
        raw = author_complete(request)
        raw["predicates"] = raw["predicates"][:1]
        raw["requirements"] = raw["requirements"][:1]
        return raw

    def reviewer_finds_exception(request):
        raw = reviewer_complete(request)
        raw["findings"] = [
            {
                "finding_id": "missing_educator_exception",
                "kind": "missing_exception",
                "source_quote_ids": ["educator_exception"],
                "reason": "The cited educator exception is absent from the inventory.",
            }
        ]
        return raw

    initial_calls = []
    result = run_case(
        **common(
            source_author=incomplete_author,
            source_reviewer=reviewer_finds_exception,
            initial_dispatcher=lambda request: initial_calls.append(request),
        )
    )
    assert result["status"] == "SOURCE_ADMISSION_FAILED"
    assert result["calls"] == {
        "source_contract": 1,
        "source_reference": 1,
        "initial": 0,
        "repair": 0,
        "total": 2,
    }
    assert initial_calls == []


def test_source_authored_query_fails_before_reference_or_initial_dispatch():
    reference_calls = []
    initial_calls = []

    def bad_author(request):
        raw = author_complete(request)
        raw["query"] = {"op": "ref", "symbol_id": "answer"}
        return raw

    result = run_case(
        **common(
            source_author=bad_author,
            source_reviewer=lambda request: reference_calls.append(request),
            initial_dispatcher=lambda request: initial_calls.append(request),
        )
    )
    assert result["status"] == "SOURCE_ADMISSION_FAILED"
    assert result["calls"]["source_contract"] == 1
    assert result["calls"]["source_reference"] == 0
    assert result["calls"]["initial"] == 0
    assert reference_calls == [] and initial_calls == []


def test_complete_source_reaches_initial_only_after_full_preflight():
    seen = []

    def initial(request):
        seen.append(request)
        assert request.fixed_query == Expr.ref("answer")
        assert [d.symbol_id for d in request.declarations] == [
            "has_primary_account",
            "is_educator",
            "answer",
        ]
        blob = str(request.model_dump(mode="json"))
        assert "primary_rule" not in blob
        assert "educator_exception" not in blob
        assert "primary_account_limit" not in blob
        return {"ok": True}

    result = run_case(**common(initial_dispatcher=initial))
    assert result["status"] == "INITIAL_DISPATCHED"
    assert result["calls"] == {
        "source_contract": 1,
        "source_reference": 1,
        "initial": 1,
        "repair": 0,
        "total": 3,
    }
    assert result["preflight"]["status"] == "ready"
    assert len(seen) == 1
