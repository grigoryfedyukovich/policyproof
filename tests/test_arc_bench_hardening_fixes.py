"""Regression tests for a set of bugs found reviewing an externally-applied
patch set to arc_bench.py (commented "FIX Prompt 1/4" .. "FIX Prompt 4/4"),
cross-checked against live dev-2/dev-19 Gemini traces:

1. WEAK_MODEL_PATTERNS gained bare "1b"/"2b"/"3b" substrings, which
   false-positive on e.g. "llama-32b" and "mixtral-8x22b" (both contain
   "2b" as consecutive characters) and are redundant with the pre-existing,
   correct regex-based size threshold check two lines below.
2. _is_transient_error started including openai.APIStatusError, the base
   class of every status-carrying openai exception including
   BadRequestError (400) and AuthenticationError (401) -- neither is
   transient, so a permanently-broken request now retried max_attempts
   times uselessly before failing instead of failing fast.
3. sys.exit(...) was replaced with `raise BenchConfigError(...)` at 8 call
   sites for ordinary usage errors, but nothing ever caught
   BenchConfigError -- every one of those cases produced a raw Python
   traceback instead of the clean one-line message + exit(1) they used to
   give.
4. _filter_vocabulary_for_text grew an "is_scenario_like" heuristic that
   was dead code for its intended purpose (the scenario call site already
   bypasses the function entirely) and could silently skip filtering for
   long, first-person-phrased QUESTIONS too, contradicting its own comment
   ("keep filtering but less aggressive" for questions).
5. The --item path-traversal check's regex was mathematically redundant
   with itself, and the surrounding branch was dead weight: sanitization
   happens unconditionally afterward regardless of what that branch does.
6. _blob_for_leak_scan silently lost its case-insensitive key match with a
   comment claiming a "top level only" behavior the code doesn't actually
   have (it still recurses and filters by key name at every depth).
7. _is_transient_error didn't recognize app.llm.provider.ProviderCallError
   at all -- gemini_provider.py wraps an exhausted-retry-budget failure as
   ProviderCallError(reason=..., retryable=bool), but ProviderCallError
   carries no status_code and isn't a TimeoutError/ConnectionError/OSError
   subclass, so a sustained rate limit (retryable=True) was never
   recognized as transient and crashed the run on the first occurrence
   instead of getting _raw_call's own retry budget.
"""
from __future__ import annotations

from _arc_source import arc_bench_source, arc_bench_tree
import importlib.util
import sys
from pathlib import Path

import pytest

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


@pytest.fixture(scope="module")
def arc():
    return _load_arc_bench()


# ── 1. WEAK_MODEL_PATTERNS ───────────────────────────────────────────────────

def test_weak_model_patterns_does_not_false_positive_on_large_models(arc) -> None:
    # "2b" is a substring of both "32b" and "8x22b" -- large, capable
    # models that must NOT be flagged as weak.
    for name in ("llama-32b-instruct", "mixtral-8x22b"):
        assert not any(p in name.lower() for p in arc.WEAK_MODEL_PATTERNS), name


def test_weak_model_patterns_is_just_coder(arc) -> None:
    # The numeric-size patterns were redundant with the regex-based
    # WEAK_SIZE_THRESHOLD_B check in _warn_if_weak_model anyway.
    assert arc.WEAK_MODEL_PATTERNS == ["coder"]


def test_warn_if_weak_model_still_catches_small_models_via_size_regex(
    arc, capsys: pytest.CaptureFixture[str],
) -> None:
    arc._warn_if_weak_model("qwen2.5:1.5b")
    out = capsys.readouterr().out
    assert "may struggle" in out
    assert "parameters" in out  # caught by size, not mislabeled "coder variant"
    assert "coder variant" not in out


def test_warn_if_weak_model_does_not_warn_on_large_model(
    arc, capsys: pytest.CaptureFixture[str],
) -> None:
    arc._warn_if_weak_model("mixtral-8x22b-instruct")
    assert capsys.readouterr().out == ""


# ── 2. _is_transient_error ───────────────────────────────────────────────────

def _fake_status_error(cls_name: str, status_code: int, arc=None):
    import httpx
    import openai

    cls = getattr(openai, cls_name)
    request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    response = httpx.Response(status_code, request=request, json={"error": {"message": "x"}})
    return cls(f"Error code: {status_code}", response=response, body=None)


def test_is_transient_error_true_for_connection_and_timeout(arc) -> None:
    import openai

    request_error = openai.APIConnectionError(
        request=__import__("httpx").Request("POST", "https://api.openai.com/v1/chat/completions"),
    )
    assert arc._is_transient_error(request_error) is True


def test_is_transient_error_true_for_rate_limit_and_5xx_via_status_code(arc) -> None:
    assert arc._is_transient_error(_fake_status_error("RateLimitError", 429)) is True
    assert arc._is_transient_error(_fake_status_error("InternalServerError", 503)) is True


def test_is_transient_error_false_for_bad_request_400(arc) -> None:
    """The confirmed bug: APIStatusError swept in BadRequestError (400),
    a permanently-broken request that retrying will never fix."""
    assert arc._is_transient_error(_fake_status_error("BadRequestError", 400)) is False


def test_is_transient_error_false_for_authentication_401(arc) -> None:
    """A bad/expired API key is never fixed by retrying either."""
    assert arc._is_transient_error(_fake_status_error("AuthenticationError", 401)) is False


def test_is_transient_error_false_for_not_found_404(arc) -> None:
    assert arc._is_transient_error(_fake_status_error("NotFoundError", 404)) is False


def test_is_transient_error_false_for_plain_value_error(arc) -> None:
    assert arc._is_transient_error(ValueError("not a network error")) is False


def test_is_transient_error_true_for_provider_call_error_retryable(arc) -> None:
    """Regression (dev-261): a sustained Gemini rate limit exhausted
    gemini_provider.py's own internal retry budget and surfaced as
    ProviderCallError(reason="rate_limit", retryable=True) -- exactly the
    crash trace's app.llm.provider.ProviderCallError: structured-output
    provider failed: rate_limit. ProviderCallError has no status_code and
    isn't a builtin TimeoutError/ConnectionError/OSError, so without this
    fix it matched none of the other checks and _raw_call's retry loop
    treated an explicitly-flagged-retryable failure as an immediate,
    unretried crash."""
    from app.llm.provider import ProviderCallError

    error = ProviderCallError(
        "structured-output provider failed: rate_limit",
        reason="rate_limit",
        retryable=True,
    )
    assert arc._is_transient_error(error) is True


def test_is_transient_error_false_for_provider_call_error_non_retryable(arc) -> None:
    """The flip side: ProviderCallError's own retryable=False (e.g. a bad
    API key, or a schema the provider will never accept) must still fail
    fast, not get retried max_attempts times uselessly -- same reasoning
    as the openai BadRequestError/AuthenticationError cases above, now
    also covered for the provider-neutral exception type."""
    from app.llm.provider import ProviderCallError

    error = ProviderCallError(
        "structured-output provider failed: authentication",
        reason="authentication",
        retryable=False,
    )
    assert arc._is_transient_error(error) is False


# ── 3. BenchConfigError is caught at the top level ───────────────────────────

def test_bench_config_error_class_exists_and_is_a_runtime_error(arc) -> None:
    assert issubclass(arc.BenchConfigError, RuntimeError)


def test_load_split_raises_bench_config_error_not_sys_exit(arc, tmp_path) -> None:
    with pytest.raises(arc.BenchConfigError, match="file not found"):
        arc.load_split(str(tmp_path), "dev")


def test_find_item_raises_bench_config_error_not_sys_exit(arc) -> None:
    with pytest.raises(arc.BenchConfigError, match="no item with id"):
        arc.find_item([{"id": "dev-0"}], "dev-999")


def test_main_entrypoint_catches_bench_config_error_cleanly(arc) -> None:
    """Regression guard for the confirmed bug: BenchConfigError was raised
    at 8 call sites but never caught anywhere, so an ordinary usage error
    (missing file, bad --item, ...) produced a raw traceback instead of a
    clean message + exit. Exit code is 2 (usage/configuration error), not
    the generic 1, matching the __main__ guard's current convention. This
    asserts the source-level shape of the fix (a try/except around main()
    at the __main__ guard) rather than invoking main() itself, since
    main() has substantial side effects (argument parsing, network calls)
    out of scope here.
    """
    src = arc_bench_source(Path(arc.__file__))
    tail = src[src.rindex('if __name__ == "__main__":'):]
    assert "except BenchConfigError" in tail
    assert "sys.exit(2)" in tail


# ── 4. _filter_vocabulary_for_text ───────────────────────────────────────────

def _vocab(symbols):
    return {"enums": [], "symbols": symbols, "aliases": [], "groups": []}


def _sym(symbol_id, name="", description="", aliases=None):
    return {
        "symbol_id": symbol_id,
        "name": name or symbol_id,
        "description": description,
        "aliases": aliases or [],
        "sort": {"kind": "Bool"},
    }


def test_filter_vocabulary_matches_on_description_tokens_too(arc) -> None:
    """The genuinely good, independent half of the original patch: broaden
    the token-overlap surface to include the symbol's description, not
    just its id/name/aliases."""
    vocab = _vocab([
        _sym("x1", name="Eligible", description="whether the claimant is a full-time student"),
    ])
    out = arc._filter_vocabulary_for_text(vocab, "I am a full-time student and want to know")
    assert [s["symbol_id"] for s in out["symbols"]] == ["x1"]


def test_filter_vocabulary_still_filters_a_long_first_person_question(arc) -> None:
    """Regression guard for the confirmed bug: a long, first-person-phrased
    QUESTION must still be filtered (this function is still called for
    question encoding) -- it must not silently skip filtering just because
    the text happens to contain 'I am'/'my' and run over 80 chars, which
    is exactly the shape a real question can take.
    """
    vocab = _vocab([
        _sym("relevant_symbol", description="claiming housing benefit"),
        _sym("irrelevant_symbol", description="totally unrelated tax rebate scheme"),
    ])
    question = (
        "Given that I am currently unemployed and my only income is a small "
        "pension, would I be entitled to claim housing benefit from my council?"
    )
    assert len(question) > 80
    out = arc._filter_vocabulary_for_text(vocab, question)
    kept = {s["symbol_id"] for s in out["symbols"]}
    assert "relevant_symbol" in kept
    assert "irrelevant_symbol" not in kept


def test_filter_vocabulary_falls_back_to_unfiltered_if_nothing_matches(arc) -> None:
    vocab = _vocab([_sym("x1", description="totally unrelated")])
    out = arc._filter_vocabulary_for_text(vocab, "something with no overlap at all")
    assert out is vocab or out["symbols"] == vocab["symbols"]


def test_scenario_translate_uses_question_blind_structural_vocabulary(arc) -> None:
    """The progressive scenario pass uses the structural, question-blind
    vocabulary projection rather than the old full modal universe.

    Source-level check since exercising the function itself needs a live LLM
    client / PolicyModule fixture.
    """
    src = arc_bench_source(Path(arc.__file__))
    start = src.index("def _raw_translate_scenario(")
    body = src[start:start + 4000]
    assert "filtered_vocab = initial_scenario_vocabulary(module, full_vocab)" in body
    assert "filtered_vocab = full_vocab" not in body


# ── 5. --item path-traversal check ───────────────────────────────────────────

def test_item_path_traversal_check_has_no_dead_regex_branch(arc) -> None:
    """The re.fullmatch(...) + nested-if that did nothing beyond the inner
    check (sanitization happened unconditionally afterward regardless) is
    gone -- just the direct traversal check remains.
    """
    src = arc_bench_source(Path(arc.__file__))
    assert "re.fullmatch(r\"[A-Za-z0-9._-]+(?:[A-Za-z0-9._-]+)*\"" not in src
    assert 'if "/" in args.item or "\\\\" in args.item or ".." in args.item:' in src


# ── 6. _blob_for_leak_scan ───────────────────────────────────────────────────

def test_blob_for_leak_scan_drops_document_derived_keys_case_insensitively(arc) -> None:
    payload = {
        "scenario": "text",
        "Policy_Vocabulary": {"symbols": []},
        "outcome_candidate_rules": {"x": "y"},
    }
    blob = arc._blob_for_leak_scan(payload)
    assert "scenario" in blob
    assert "Policy_Vocabulary" not in blob
    assert "outcome_candidate_rules" not in blob


def test_blob_for_leak_scan_drops_document_derived_keys_at_any_depth(arc) -> None:
    payload = {"outer": {"nested": {"policy_vocabulary": {"symbols": ["should not appear"]}}}}
    blob = arc._blob_for_leak_scan(payload)
    assert "policy_vocabulary" not in blob["outer"]["nested"]


def test_blob_for_leak_scan_recurses_into_lists(arc) -> None:
    payload = {"items": [{"policy_vocabulary": {"x": 1}, "scenario": "keep me"}]}
    blob = arc._blob_for_leak_scan(payload)
    assert "policy_vocabulary" not in blob["items"][0]
    assert blob["items"][0]["scenario"] == "keep me"
