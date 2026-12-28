import pytest
from app.compiler.evaluator import evaluate

from bench.policy_disagreement.syntax_recovery import closing_insertions, conditional

FIELDS = dict.fromkeys(("a", "b", "c"), bool)


def test_single_close_enumerates_two_meanings_and_preserves_original_text():
    source = "(a or b and c"
    candidates = [attempt for attempt in closing_insertions(source, FIELDS) if attempt.expression]
    assert len(candidates) >= 2
    assert all(
        item.text[: item.offset] + item.text[item.offset + 1 :] == source for item in candidates
    )
    assert {
        evaluate(item.expression, {"a": True, "b": False, "c": False}) for item in candidates
    } == {False, True}


@pytest.mark.parametrize("source", ("((a", "a)", "a and b", "(a # discard this"))
def test_unrelated_or_multiple_syntax_edits_are_not_attempted(source):
    with pytest.raises(ValueError):
        list(closing_insertions(source, FIELDS))


def test_explicit_conditional_uses_original_context_and_typed_branches():
    parsed = conditional("c and (if a then (b or c) else (not b))", FIELDS)
    for a in (False, True):
        for b in (False, True):
            for c in (False, True):
                row = {"a": a, "b": b, "c": c}
                expected = c and ((b or c) if a else not b)
                assert parsed.branch_value(row) is expected
                assert evaluate(parsed.lowered, row) is expected


@pytest.mark.parametrize(
    "source",
    (
        "c and if a then b else c",
        "if a then 7 else c",
        "(if a then b else (if c then a else b))",
        "(if (a then b) else c)",
    ),
)
def test_ambiguous_conditional_and_non_boolean_branches_remain_unsupported(source):
    with pytest.raises(ValueError):
        conditional(source, FIELDS)
