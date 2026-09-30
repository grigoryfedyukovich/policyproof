"""Benchmark-leakage guards for bench/arc_bench.py.

Covers the v20 isolation work:
  - Phase 1 defaults to the full source document, not gold annotator spans
  - oracle-spans is explicit and tagged
  - document mode never falls back to gold spans
  - --vocab-learn is blocked unconditionally, on every split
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


def test_oracle_spans_rejected_even_though_recognized(arc) -> None:
    """oracle-spans is a recognized value (not an 'unknown --evidence-source'
    typo) but is explicitly refused with its own clear message -- distinct
    from test_unknown_evidence_source_raises below, which covers a value
    that isn't recognized at all. Regression guard: EVIDENCE_SOURCE_CHOICES
    was narrowed to just ('document',) for argparse's own --evidence-source
    choices list, which made this specific BenchConfigError unreachable
    (the generic 'unknown value' check caught 'oracle-spans' first) until
    _EVIDENCE_SOURCE_KNOWN was split out for this validity check.
    """
    def _go():
        arc.resolve_evidence_source(
            evidence_source="oracle-spans",
            evidences=["<b>relevant</b> clause"],
            document_text="the document",
            max_chars=10_000,
        )
    _raises(arc.BenchConfigError, "evaluation labels, not retrieval input", _go)


def test_oracle_spans_still_rejected_when_item_has_none(arc) -> None:
    """Same rejection regardless of whether the item even has evidence
    spans to opt into -- this is a request-shape refusal, not a fallback
    decision that depends on data availability."""
    def _go():
        arc.resolve_evidence_source(
            evidence_source="oracle-spans",
            evidences=[],
            document_text="only the document",
            max_chars=10_000,
        )
    _raises(arc.BenchConfigError, "evaluation labels, not retrieval input", _go)


def test_max_chars_refuses_oversized_document_instead_of_truncating(arc) -> None:
    """Regression guard: silently truncating a source document is itself a
    benchmark-integrity risk (the model sees a different, shorter document
    than the one the gold answer was written against, and the run gives no
    sign this happened). The strict-evaluation policy refuses to score a
    truncated document at all rather than truncating it."""
    def _go():
        arc.resolve_evidence_source(
            evidence_source="document",
            evidences=[],
            document_text="abcdefghij",
            max_chars=4,
        )
    _raises(arc.BenchConfigError, "refusing to score a truncated document", _go)


def test_max_chars_leaves_document_within_cap_untouched(arc) -> None:
    text, _, oracle = arc.resolve_evidence_source(
        evidence_source="document",
        evidences=[],
        document_text="abcd",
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
    assert "frozen" in reason


def test_vocab_learn_also_blocked_on_train(arc) -> None:
    """Regression guard: the former policy explicitly allowed vocab
    mutation on train (a legitimate offline vocabulary-building step).
    The current policy blocks --vocab-learn on every split unconditionally
    -- vocabulary growth now happens outside this evaluator entirely, so
    even train is refused."""
    reason = arc.vocab_learn_block_reason(
        vocab_learn=True, split="train", allow_eval_vocab_learn=False,
    )
    assert reason is not None
    assert "frozen" in reason


def test_vocab_learn_override_flag_cannot_unblock_it(arc) -> None:
    """Regression guard: --allow-eval-vocab-learn used to let dev-split
    vocab-learn through. It's now a deprecated no-op -- passing it must
    not change the outcome."""
    reason = arc.vocab_learn_block_reason(
        vocab_learn=True, split="dev", allow_eval_vocab_learn=True,
    )
    assert reason is not None
    assert "frozen" in reason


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


def test_wh_value_gold_in_outcome_modal_families_is_allowed(arc) -> None:
    """Regression for dev-271: modal-family action_name is source-derived.

    The Phase-1 policy says payslips must show "pay after deductions". The
    progressive question payload carries that wording in outcome_modal_families
    so the question model can choose the same action's modal sibling. This is
    honest document-derived content, not held-out-answer leakage.
    """
    arc.assert_no_benchmark_leak(
        {
            "question": "Is there anything else that I need to include?",
            "outcome_modal_families": [
                {
                    "action_stem": "payslips_show_pay_after_deductions_net_wages",
                    "action_name": "Payslips show pay after deductions (‘net’ wages)",
                    "source_symbols": [
                        "must_payslips_show_pay_after_deductions_net_wages"
                    ],
                    "query_symbols": {
                        "obligation":
                            "must_payslips_show_pay_after_deductions_net_wages"
                    },
                }
            ],
        },
        trace_label="question",
        leak_strings=["pay after deductions"],
    )



def test_wh_value_gold_in_outcome_candidates_is_allowed(arc) -> None:
    """Outcome ids are deterministic Phase-1/source-derived metadata too."""
    arc.assert_no_benchmark_leak(
        {
            "question": "What is required?",
            "outcome_candidates": ["must_supercalifragilisticexpialidocious"],
        },
        trace_label="question",
        leak_strings=["supercalifragilisticexpialidocious"],
    )


def test_gold_overlap_in_secondary_candidate_artifacts_is_allowed(arc) -> None:
    gold = "pay after deductions"
    arc.assert_no_benchmark_leak(
        {
            "scenario": "I am paid hourly.",
            "candidate_premise": {"op": "enum", "enum_member": gold},
            "policy_vocabulary": {},
        },
        trace_label="scenario_semantic_audit",
        leak_strings=[gold],
    )
    arc.assert_no_benchmark_leak(
        {
            "question": "What else must the payslip show?",
            "candidate_conclusion": {"op": "enum", "enum_member": gold},
            "outcome_candidate_rules": {},
        },
        trace_label="question_semantic_audit",
        leak_strings=[gold],
    )
    arc.assert_no_benchmark_leak(
        {
            "original_text": "I am paid hourly.",
            "candidate_envelope": {
                "unsupported_fragments": [{"text": gold, "reason": "source wording"}]
            },
            "validation_error": [{"msg": f"invalid source value {gold}"}],
        },
        trace_label="scenario_repair",
        leak_strings=[gold],
    )


def test_gold_overlap_in_refine_phase_derived_fields_is_allowed(arc) -> None:
    gold = "pay after deductions"
    arc.assert_no_benchmark_leak(
        {
            "question": "What else must the payslip show?",
            "outcome_candidate_rules": {},
            "existing_question": {
                "unsupported_fragments": [{"text": gold, "reason": "source-backed"}]
            },
            "refine_targets": [{"text": gold, "reason": "re-check source unit"}],
        },
        trace_label="refine_question",
        leak_strings=[gold],
    )
    arc.assert_no_benchmark_leak(
        {
            "scenario": "I am paid hourly.",
            "policy_vocabulary": {},
            "existing_scenario": {
                "unsupported_fragments": [{"text": gold, "reason": "source-backed"}]
            },
            "refine_diagnostics": [{"reason": gold}],
        },
        trace_label="refine_scenario",
        leak_strings=[gold],
    )


def test_secondary_exemption_does_not_hide_gold_in_original_text(arc) -> None:
    gold = "pay after deductions"
    _raises(
        arc.BenchmarkLeakError,
        "gold string",
        lambda: arc.assert_no_benchmark_leak(
            {
                "original_text": f"The answer is {gold}",
                "candidate_envelope": {"unsupported_fragments": []},
            },
            trace_label="question_repair",
            leak_strings=[gold],
        ),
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


# ── strip_html: block-level structure preservation ─────────────────────────
# Live production bug (dev-5 trace + gov.uk "Statutory Parental Bereavement
# Pay and Leave" source document, confirmed by re-fetching it): strip_html
# used to replace EVERY HTML tag -- headings, paragraph breaks, list items,
# alike -- with a single space, then collapse ALL whitespace (including any
# newlines) down to one more space. An entire multi-heading, multi-
# paragraph, multi-bullet section of a real document collapsed into one
# run-on string with no periods or newlines anywhere -- discourse.py's own
# paragraph/list-item segmentation (split_sentences's blank-line paragraph
# split; _join_soft_linebreaks's real-newline list-item detection) had
# nothing left to find a boundary on, and several logically independent
# eligibility rules got merged into one incoherent discourse tree.

def test_strip_html_separates_heading_from_following_paragraph(arc) -> None:
    """Reproduces the exact byte-for-byte trace fragment
    ("...for the child An employee may be eligible...") that motivated
    this fix, confirmed live before touching any code."""
    html = (
        "<h3>If the employee was not the child's parent but had day to "
        "day responsibility for the child</h3>"
        "<p>An employee may be eligible if they or their partner had:</p>"
    )
    result = arc.strip_html(html)
    assert "child\n\nAn employee" in result
    assert "child An employee" not in result  # the old, broken behavior


def test_strip_html_separates_consecutive_list_items(arc) -> None:
    """The other half of the same trace fragment
    ("...date of the death day to day responsibility...")."""
    html = (
        "<ul><li>the child or baby living with them at their home for 4 "
        "continuous weeks, ending with the date of the death</li>"
        "<li>day to day responsibility for the child or baby's care "
        "during that time</li></ul>"
    )
    result = arc.strip_html(html)
    assert "date of the death\nday to day" in result
    assert "date of the death day to day" not in result  # the old, broken behavior


def test_strip_html_list_items_get_a_single_newline_not_a_blank_line(arc) -> None:
    """Consecutive list items must NOT be separated by a blank line --
    that would read as "list ended" rather than "next item", exactly the
    off-by-one this fix had to avoid while adding the newline in the
    first place."""
    html = "<ul><li>first item</li><li>second item</li></ul>"
    result = arc.strip_html(html)
    assert "first item\nsecond item" in result
    assert "first item\n\nsecond item" not in result


def test_strip_html_inline_tags_still_become_a_space(arc) -> None:
    """Non-block tags (formatting, links) keep the original behavior --
    replaced with a space so adjacent words don't glue together."""
    result = arc.strip_html("<p>Contact <strong>HMRC</strong> for a form.</p>")
    assert "Contact HMRC for a form." in result


def test_strip_html_collapses_only_horizontal_whitespace(arc) -> None:
    """Excess blank lines and stray horizontal whitespace from the source
    markup are still cleaned up -- this fix adds newlines back, it
    doesn't stop cleaning up messy ones already there."""
    html = "<p>First   paragraph.</p>\n\n\n\n<p>Second paragraph.</p>"
    result = arc.strip_html(html)
    assert "First paragraph." in result
    assert "\n\n\n" not in result


def test_collect_held_out_leak_strings_stays_single_line_for_a_multi_block_answer(arc) -> None:
    """Regression: the gold-answer string returned here is matched with a
    plain substring check against a json.dumps()'d payload blob
    (assert_no_benchmark_leak), where a literal newline is escaped to the
    two-character sequence "\\n" and would never match a raw newline byte
    on this side. Any newline strip_html's structure-preserving fix might
    introduce here must be collapsed back to a space."""
    item = {"answers": [["<p>within</p><p>10 working days</p>", []]]}
    result = arc.collect_held_out_leak_strings(item)
    assert result == ["within 10 working days"]
    assert "\n" not in result[0]


def test_strip_html_then_discourse_split_separates_independent_rules(arc) -> None:
    """End-to-end confirmation, through the REAL discourse parser: the
    exact section structure (heading, eligibility list, a second "unless"
    exception, and a subsection heading introducing an independent rule)
    from the gov.uk source document that produced dev-5's incoherent rule
    must now split into separate top-level trees instead of one merged
    18-leaf tree. The precise leaf-level attachment doesn't need to be
    perfect for this test -- only that the SUBSECTION HEADING boundary
    (the root cause) is now respected, unlike before this fix."""
    from app.policy_builder.discourse import process_text  # noqa: PLC0415

    html = (
        "<h2>If you were the child's parent or the parent's partner</h2>"
        "<p>An employee will be eligible if, at the time of the child's "
        "death or stillbirth, they were:</p>"
        "<ul><li>the child's or baby's parent</li>"
        "<li>the partner of the child's or baby's parent</li></ul>"
        "<h3>If the employee was not the child's parent but had day to "
        "day responsibility for the child</h3>"
        "<p>An employee may be eligible if they or their partner had:</p>"
        "<ul><li>the child or baby living with them at their home for 4 "
        "continuous weeks</li>"
        "<li>day to day responsibility for the child or baby's care</li></ul>"
    )
    plain = arc.strip_html(html)
    trees = process_text(plain)
    # Before this fix: ONE tree covering the whole section. After: the
    # subsection heading starts a genuinely separate tree.
    assert len(trees) > 1
    surfaces = [t.surface for t in trees]
    assert any("day to day responsibility for the child" in s for s in surfaces[1:])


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


def test_payload_rejects_annotator_evidence_key(arc) -> None:
    _raises(
        arc.BenchmarkLeakError,
        "held-out field",
        lambda: arc.assert_no_benchmark_leak(
            {"text": "policy", "evidences": ["annotator-selected support span"]},
            trace_label="formalize_car",
            leak_strings=[],
        ),
    )


def test_payload_rejects_dataset_identity_metadata(arc) -> None:
    for key, value in (
        ("item_id", "dev-17"),
        ("document_url", "https://benchmark.example/item"),
        ("url", "https://benchmark.example/item"),
        ("document_title", "Benchmark document title"),
    ):
        _raises(
            arc.BenchmarkLeakError,
            "held-out field",
            lambda key=key, value=value: arc.assert_no_benchmark_leak(
                {"text": "policy", key: value},
                trace_label="formalize_car",
                leak_strings=[],
            ),
        )


def test_query_guided_refinement_is_allowed_but_warned(arc, monkeypatch) -> None:
    messages: list[str] = []
    monkeypatch.setattr(arc, "warn", messages.append)

    arc._note_query_guided_refinement(refine_bundle="work/item", apply_refine=None)
    assert any("full --consume-bundle pipeline" in message for message in messages)
    assert any("pre-refinement verdict" in message for message in messages)

    messages.clear()
    arc._note_query_guided_refinement(refine_bundle=None, apply_refine="work/item")
    assert any("adaptive to this item" in message for message in messages)

    messages.clear()
    arc._note_query_guided_refinement(refine_bundle=None, apply_refine=None)
    assert messages == []
