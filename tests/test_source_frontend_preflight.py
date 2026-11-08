import json

import pytest

from app.dsl.ast import Expr
from app.translation.formula_models import FormulaReply
from app.translation.source_frontend import (
    FrontendPreflightError,
    SourceInventoryDraft,
    SourceInventoryReview,
    TargetOutputBinding,
    admit_source,
    bytes_digest,
    canonical_bytes,
    dispatch_after_preflight,
    digest,
    make_initial_request,
    make_registration,
    make_source_request,
    make_source_review_request,
    preflight_dispatch,
    validate_neutral_formula_skeleton,
)


def target():
    return TargetOutputBinding(
        target_sha256="1" * 64,
        output_symbol_id="answer",
        output_description="Whether the frozen question's affirmative proposition holds.",
        query=Expr.ref("answer"),
    )


def source_request():
    policy = "A pass is required."
    return make_source_request(
        target(),
        policy_text=policy,
        citation_catalog=[
            {"citation_id": "pass_rule", "start": 0, "end": len(policy), "quote": policy}
        ],
    )


def inventory(request):
    return SourceInventoryDraft(
        source_request_sha256=request.request_sha256,
        target_sha256=request.target_sha256,
        citation_catalog_sha256=request.citation_catalog_sha256,
        predicates=[
            {
                "predicate_id": "has_pass",
                "symbol_id": "has_pass",
                "sort": "Bool",
                "role": "fact",
                "description": "Whether the applicant has the required pass.",
                "source_quote_ids": ["pass_rule"],
            }
        ],
        requirements=[
            {
                "requirement_id": "pass_required",
                "kind": "prerequisite",
                "assertion": {"op": "ref", "symbol_id": "has_pass"},
                "predicate_ids": ["has_pass"],
                "applies_when": {"kind": "unconditional"},
                "source_quote_ids": ["pass_rule"],
                "interpretation": "Pass possession is a cited prerequisite.",
            }
        ],
        source_interpretation="The source contains one applicable prerequisite.",
    )


def review(request, inv, review_request):
    return SourceInventoryReview(
        source_request_sha256=request.request_sha256,
        review_request_sha256=review_request.request_sha256,
        target_sha256=request.target_sha256,
        inventory_sha256=digest(inv),
        reviewed_predicate_ids=["has_pass"],
        reviewed_requirement_ids=["pass_required"],
        complete=True,
        interpretation="The independent review covers the complete one-rule source.",
    )


def bundle():
    t = target()
    source = source_request()
    inv = inventory(source)
    review_request = make_source_review_request(source, inv)
    checked = review(source, inv, review_request)
    admission = admit_source(t, source, inv, review_request, checked)
    initial = make_initial_request(
        t,
        admission,
        source,
        policy_text=source.policy_text,
        question="May I enter?",
        scenario="I have a pass.",
    )
    source_bytes = canonical_bytes(source)
    inventory_bytes = canonical_bytes(inv)
    review_request_bytes = canonical_bytes(review_request)
    review_bytes = canonical_bytes(checked)
    initial_bytes = canonical_bytes(initial)
    registration = make_registration(initial, initial_bytes)
    registration_bytes = canonical_bytes(registration)
    return (
        t,
        source_bytes,
        inventory_bytes,
        review_request_bytes,
        review_bytes,
        initial_bytes,
        registration_bytes,
    )


def kwargs():
    (
        t,
        source_bytes,
        inventory_bytes,
        review_request_bytes,
        review_bytes,
        initial_bytes,
        registration_bytes,
    ) = bundle()
    return {
        "target": t,
        "source_request_bytes": source_bytes,
        "source_inventory_bytes": inventory_bytes,
        "source_review_request_bytes": review_request_bytes,
        "source_review_bytes": review_bytes,
        "initial_request_bytes": initial_bytes,
        "registration_bytes": registration_bytes,
        "expected_source_request_bytes_sha256": bytes_digest(source_bytes),
        "expected_source_inventory_bytes_sha256": bytes_digest(inventory_bytes),
        "expected_source_review_request_bytes_sha256": bytes_digest(review_request_bytes),
        "expected_source_review_bytes_sha256": bytes_digest(review_bytes),
        "expected_initial_request_bytes_sha256": bytes_digest(initial_bytes),
        "expected_registration_bytes_sha256": bytes_digest(registration_bytes),
    }


def test_native_formula_reply_rejects_operator_kind_and_missing_description():
    malformed = {
        "declarations": [
            {
                "kind": "symbol",
                "symbol_id": "has_pass",
                "sort": "Bool",
                "role": "fact",
            },
            {
                "symbol_id": "answer",
                "sort": "Bool",
                "description": "Frozen question output.",
                "role": "decision",
            },
        ],
        "rules": [],
        "premise": {"op": "bool", "bool_value": True},
        "query": {"op": "ref", "symbol_id": "answer"},
        "outputs": ["answer"],
        "interpretation": "Neutral operator skeleton.",
    }
    with pytest.raises(FrontendPreflightError, match="formula_skeleton"):
        validate_neutral_formula_skeleton(malformed)
    with pytest.raises(ValueError):
        FormulaReply.model_validate(malformed)


def test_corrected_typed_skeleton_passes_actual_native_parser():
    corrected = {
        "declarations": [
            {
                "symbol_id": "has_pass",
                "sort": "Bool",
                "description": "Whether the applicant has the required pass.",
                "role": "fact",
            },
            {
                "symbol_id": "answer",
                "sort": "Bool",
                "description": "Frozen question output.",
                "role": "decision",
            },
        ],
        "rules": [],
        "premise": {"op": "bool", "bool_value": True},
        "query": {"op": "ref", "symbol_id": "answer"},
        "outputs": ["answer"],
        "interpretation": "Neutral operator skeleton.",
    }
    parsed = validate_neutral_formula_skeleton(corrected)
    assert [d.symbol_id for d in parsed.declarations] == ["has_pass", "answer"]


def test_preflight_validates_all_exact_bytes_and_code_derived_query():
    report = preflight_dispatch(**kwargs())
    assert report.status == "ready"
    assert "native FormulaReply skeleton parser" in report.checks
    assert "source-driven vocabulary freeze" in report.checks
    assert "registration/request byte binding" in report.checks


def test_malformed_initial_request_never_reaches_dispatcher():
    values = kwargs()
    raw = json.loads(values["initial_request_bytes"])
    raw["declarations"][0].pop("description")
    changed = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()
    values["initial_request_bytes"] = changed
    values["expected_initial_request_bytes_sha256"] = bytes_digest(changed)
    calls = []

    with pytest.raises(FrontendPreflightError):
        dispatch_after_preflight(dispatcher=lambda request: calls.append(request), **values)
    assert calls == []


def test_stale_registration_or_untrusted_bytes_never_reaches_dispatcher():
    values = kwargs()
    changed = values["initial_request_bytes"] + b"\n"
    values["initial_request_bytes"] = changed
    calls = []
    with pytest.raises(FrontendPreflightError, match="byte_binding"):
        dispatch_after_preflight(dispatcher=lambda request: calls.append(request), **values)
    assert calls == []


def test_source_draft_schema_is_checked_before_any_initial_dispatch():
    values = kwargs()
    raw = json.loads(values["source_request_bytes"])
    raw["inventory_schema"] = {}
    body = {k: v for k, v in raw.items() if k != "request_sha256"}
    raw["request_sha256"] = digest(body)
    changed = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    values["source_request_bytes"] = changed
    values["expected_source_request_bytes_sha256"] = bytes_digest(changed)
    calls = []
    with pytest.raises(FrontendPreflightError, match="source inventory draft schema changed"):
        dispatch_after_preflight(dispatcher=lambda request: calls.append(request), **values)
    assert calls == []


def test_source_review_schema_is_checked_before_any_initial_dispatch():
    values = kwargs()
    raw = json.loads(values["source_review_request_bytes"])
    raw["review_schema"] = {}
    body = {k: v for k, v in raw.items() if k != "request_sha256"}
    raw["request_sha256"] = digest(body)
    changed = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    values["source_review_request_bytes"] = changed
    values["expected_source_review_request_bytes_sha256"] = bytes_digest(changed)
    calls = []
    with pytest.raises(FrontendPreflightError, match="source review response schema changed"):
        dispatch_after_preflight(dispatcher=lambda request: calls.append(request), **values)
    assert calls == []
