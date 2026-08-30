"""Benchmark-leakage guards for bench/arc_bench.py.

Covers the v20 isolation work:
  - Phase 1 defaults to the full source document, not gold annotator spans
  - oracle-spans is explicit and tagged
  - document mode never falls back to gold spans
  - --vocab-learn is blocked on the eval split
  - LLM payloads cannot carry gold keys or cross-phase fields
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _load_arc_bench():
    spec = importlib.util.spec_from_file_location(
        "arc_bench", _REPO_ROOT / "bench" / "arc_bench.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


try:
    import pytest
except ImportError:  # pragma: no cover
    pytest = None  # type: ignore[assignment]


def _raises(exc_type, match: str, fn):
    try:
        fn()
    except exc_type as exc:
        if match.lower() not in str(exc).lower():
            raise AssertionError(f"expected {match!r} in {exc!r}") from exc
        return
    raise AssertionError(f"expected {exc_type.__name__}")


if pytest is not None:
    @pytest.fixture(scope="module")
    def arc():
        return _load_arc_bench()


def test_document_source_ignores_gold_spans(arc) -> None:
    text, label, oracle = arc.resolve_evidence_source(
        evidence_source="document",
        evidences=["<p>gold span that supports the answer</p>"],
        document_text="full policy document about surnames",
        max_chars=10_000,
    )
    assert oracle is False
    assert "gold span" not in text
    assert text == "full policy document about surnames"
    assert "no gold spans" in label


def test_document_source_does_not_fallback_to_spans(arc) -> None:
    text, label, oracle = arc.resolve_evidence_source(
        evidence_source="document",
        evidences=["annotator span that would leak retrieval"],
        document_text="   ",
        max_chars=10_000,
    )
    assert text == ""
    assert oracle is False
    assert "missing" in label


def test_oracle_spans_opt_in(arc) -> None:
    text, label, oracle = arc.resolve_evidence_source(
        evidence_source="oracle-spans",
        evidences=["<b>relevant</b> clause", "second span"],
        document_text="much longer unrelated document",
        max_chars=10_000,
    )
    assert oracle is True
    assert "relevant clause" in text
    assert "second span" in text
    assert "unrelated document" not in text
    assert "oracle" in label


def test_oracle_spans_fallback_when_item_has_none(arc) -> None:
    text, label, oracle = arc.resolve_evidence_source(
        evidence_source="oracle-spans",
        evidences=[],
        document_text="only the document",
        max_chars=10_000,
    )
    assert oracle is False
    assert text == "only the document"


def test_max_chars_truncates(arc) -> None:
    text, _, oracle = arc.resolve_evidence_source(
        evidence_source="document",
        evidences=[],
        document_text="abcdefghij",
        max_chars=4,
    )
    assert text == "abcd"
    assert oracle is False


def test_unknown_evidence_source_raises(arc) -> None:
    def _go():
        arc.resolve_evidence_source(
            evidence_source="hints",
            evidences=["x"],
            document_text="y",
            max_chars=10,
        )
    _raises(ValueError, "unknown --evidence-source", _go)


def test_vocab_learn_blocked_on_dev(arc) -> None:
    reason = arc.vocab_learn_block_reason(
        vocab_learn=True, split="dev", allow_eval_vocab_learn=False,
    )
    assert reason is not None
    assert "leakage" in reason


def test_vocab_learn_allowed_on_train(arc) -> None:
    assert arc.vocab_learn_block_reason(
        vocab_learn=True, split="train", allow_eval_vocab_learn=False,
    ) is None


def test_vocab_learn_dev_override(arc) -> None:
    assert arc.vocab_learn_block_reason(
        vocab_learn=True, split="dev", allow_eval_vocab_learn=True,
    ) is None


def test_vocab_learn_off_is_fine(arc) -> None:
    assert arc.vocab_learn_block_reason(
        vocab_learn=False, split="dev", allow_eval_vocab_learn=False,
    ) is None


def test_payload_rejects_gold_keys(arc) -> None:
    _raises(
        arc.BenchmarkLeakError,
        "held-out field",
        lambda: arc.assert_no_benchmark_leak(
            {"text": "policy", "gold": "yes"},
            trace_label="formalize",
            leak_strings=[],
        ),
    )


def test_payload_rejects_nested_answers(arc) -> None:
    _raises(
        arc.BenchmarkLeakError,
        "answers",
        lambda: arc.assert_no_benchmark_leak(
            {"envelope": {"answers": [["yes", []]]}},
            trace_label="formalize",
            leak_strings=[],
        ),
    )


def test_formalize_payload_rejects_question(arc) -> None:
    _raises(
        arc.BenchmarkLeakError,
        "question",
        lambda: arc.assert_no_benchmark_leak(
            {"text": "policy", "question": "Can I claim?"},
            trace_label="formalize",
            leak_strings=[],
        ),
    )


def test_scenario_payload_rejects_question(arc) -> None:
    _raises(
        arc.BenchmarkLeakError,
        "question",
        lambda: arc.assert_no_benchmark_leak(
            {"scenario": "I am 18", "question": "May I apply?"},
            trace_label="scenario",
            leak_strings=[],
        ),
    )


def test_question_payload_rejects_scenario(arc) -> None:
    _raises(
        arc.BenchmarkLeakError,
        "scenario",
        lambda: arc.assert_no_benchmark_leak(
            {"question": "May I apply?", "scenario": "I am 18"},
            trace_label="question",
            leak_strings=[],
        ),
    )


def test_clean_formalize_payload_ok(arc) -> None:
    arc.assert_no_benchmark_leak(
        {"text": "If you have consent you may change the surname.",
         "span_ids": ["s0"]},
        trace_label="formalize",
        leak_strings=["Her Majesty's Revenue and Customs"],
    )


def test_wh_value_gold_string_rejected_on_question(arc) -> None:
    _raises(
        arc.BenchmarkLeakError,
        "gold string",
        lambda: arc.assert_no_benchmark_leak(
            {"question": "Who do I contact?",
             "note": "Contact Her Majesty's Revenue and Customs for a form."},
            trace_label="question",
            leak_strings=["Her Majesty's Revenue and Customs"],
        ),
    )


def test_wh_value_gold_in_policy_text_is_allowed(arc) -> None:
    # Policy documents legitimately contain the WH_VALUE span.
    arc.assert_no_benchmark_leak(
        {"text": "Contact Her Majesty's Revenue and Customs for a form."},
        trace_label="formalize",
        leak_strings=["Her Majesty's Revenue and Customs"],
    )


def test_wh_value_gold_in_outcome_candidate_rules_is_allowed(arc) -> None:
    """Live production crash (dev-0 traceback): the gold answer "within 10
    days" is the source document's own stated deadline, correctly
    formalized into a rule during Phase 1. outcome_candidate_rules
    honestly surfaces that compiled rule's rendered text for Phase 2b to
    reason over -- the same false-positive risk Phase 1 payloads are
    exempted from entirely, just one hop later in the pipeline."""
    arc.assert_no_benchmark_leak(
        {
            "question": "How long does the court have to respond?",
            "outcome_candidates": ["must_respond_within_10_days"],
            "outcome_candidate_rules": {
                "must_respond_within_10_days": [
                    "RULE r-019: the court must respond within 10 days of "
                    "receiving your application.",
                ],
            },
        },
        trace_label="question",
        leak_strings=["within 10 days"],
    )


def test_wh_value_gold_in_policy_vocabulary_is_allowed(arc) -> None:
    """Same reasoning as outcome_candidate_rules, for the scenario phase:
    policy_vocabulary is also compiled-from-document content, and a
    vocabulary label can coincide with a document-derived gold answer."""
    arc.assert_no_benchmark_leak(
        {
            "scenario": "The applicant is a first-time buyer.",
            "policy_vocabulary": {
                "symbols": {"must_respond_within_10_days": "must respond within 10 days"},
            },
        },
        trace_label="scenario",
        leak_strings=["within 10 days"],
    )


def test_gold_string_pasted_directly_into_question_is_still_rejected(arc) -> None:
    """The outcome_candidate_rules/policy_vocabulary exemption must NOT
    weaken protection for a genuine leak sitting anywhere ELSE in the same
    payload -- a gold string pasted directly into "question" itself is
    exactly the leak vector this scan exists to catch, and coexisting
    honest outcome_candidate_rules content must not shield it."""
    _raises(
        arc.BenchmarkLeakError,
        "gold string",
        lambda: arc.assert_no_benchmark_leak(
            {
                "question": "Is the answer within 10 days? Please confirm.",
                "outcome_candidate_rules": {
                    "must_respond_within_10_days": ["RULE r-019: ... within 10 days ..."],
                },
            },
            trace_label="question",
            leak_strings=["within 10 days"],
        ),
    )


def test_gold_key_leak_still_rejected_alongside_document_derived_fields(arc) -> None:
    """The unconditional forbidden-KEY check (_withheld_key_path /
    _FORBIDDEN_GOLD_PAYLOAD_KEYS) is untouched by the
    outcome_candidate_rules/policy_vocabulary exemption -- a real gold KEY
    leak is caught regardless of what else is in the payload."""
    _raises(
        arc.BenchmarkLeakError,
        "held-out field",
        lambda: arc.assert_no_benchmark_leak(
            {
                "question": "How long?",
                "answers": ["within 10 days"],
                "outcome_candidate_rules": {},
            },
            trace_label="question",
            leak_strings=["within 10 days"],
        ),
    )


def test_yes_no_gold_not_collected_as_scan_string(arc) -> None:
    item = {"answers": [["yes", ["if you have consent"]]]}
    assert arc.collect_held_out_leak_strings(item) == []


def test_long_gold_answer_is_collected(arc) -> None:
    item = {"answers": [["within 10 working days", []]]}
    assert arc.collect_held_out_leak_strings(item) == ["within 10 working days"]


if __name__ == "__main__":
    loaded = _load_arc_bench()
    failed = 0
    for name, fn in list(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn(loaded)
            print(f"ok  {name}")
        except Exception as exc:
            failed += 1
            print(f"FAIL {name}: {exc}")
    raise SystemExit(failed)
