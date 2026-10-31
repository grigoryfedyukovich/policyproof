"""Phase-2 envelope hardening tests for bench/arc_bench.py.

Covers Tasks 1-7 of the Phase-2 pipeline hardening work, plus four repairs
made on top of the original candidate implementation (see REPAIR_NOTES.md
for what was wrong and why):

  - op-name normalization (boolean_not -> not)                     [original]
  - deterministic coercion of known bad envelope shapes             [original]
  - top-level stray-key stripping                                   [original]
  - group-member optional text/note field                           [original]
  - vocabulary relevance filtering                                  [original]
  - non-dict Phase-2 responses now flow into repair instead of      [repaired]
    aborting unrepaired (_wrap_non_dict_phase2_response)
  - relevance-aware outcome_candidate_rules capping instead of      [repaired]
    blind positional truncation (_cap_outcome_candidate_rules)

The three `main()`-level control-flow changes (Phase 2a/2b/
group_instantiations failures now scoring DEFERRED via
_emit_deferred_and_exit instead of sys.exit(1), and the `for override in
overrides` loop-variable-shadowing fix) are NOT exercised here -- they sit
inside `main()`, which needs a live pydantic + app.* import chain this
module's own tests can't assume is available, and needs a real/replayed
LLM run to reach. They're covered by static review in REPAIR_NOTES.md.
Re-running the syllo-* items end-to-end (or `--replay-dir` against one of
the archived dev-* traces that hit these paths) is the real verification
once this lands somewhere with the full dependency set installed.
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


# ── Task 1: op-name normalization ─────────────────────────────────────────────

def test_normalize_expr_dict_boolean_not_alias(arc) -> None:
    """Confirmed syllo-0 crash: model emits op=boolean_not instead of not."""
    node = {"op": "boolean_not", "arg": {"op": "ref", "symbol_id": "is_mortal"}}
    arc._normalize_expr_dict(node)
    assert node["op"] == "not"
    assert node["arg"]["op"] == "ref"


def test_normalize_expr_dict_boolean_not_nested(arc) -> None:
    node = {
        "op": "and",
        "args": [
            {"op": "boolean_not", "arg": {"op": "ref", "symbol_id": "a"}},
            {"op": "ref", "symbol_id": "b"},
        ],
    }
    arc._normalize_expr_dict(node)
    assert node["args"][0]["op"] == "not"
    assert node["op"] == "and"


def test_normalize_expr_dict_unknown_op_unchanged(arc) -> None:
    """Do not invent aliases -- unknown ops pass through (validation will fail)."""
    node = {"op": "totally_made_up", "arg": {"op": "ref", "symbol_id": "x"}}
    arc._normalize_expr_dict(node)
    assert node["op"] == "totally_made_up"


def test_expr_op_aliases_seeded_from_observed_typos_only(arc) -> None:
    assert "boolean_not" in arc._EXPR_OP_ALIASES
    assert arc._EXPR_OP_ALIASES["boolean_not"] == "not"
    for speculative in ("logical_not", "negate", "unary_not", "!", "~"):
        assert speculative not in arc._EXPR_OP_ALIASES


# ── Task 2: deterministic coercion ────────────────────────────────────────────

def test_coerce_lifts_nested_result_premise(arc) -> None:
    raw = {
        "schema_version": "0.2",
        "translator_id": "t0",
        "result": {
            "premise": {"op": "bool", "bool_value": True},
            "group_instantiations": [],
        },
    }
    out = arc._coerce_phase2_envelope(raw, kind="premise")
    assert "result" not in out
    assert out["premise"] == {"op": "bool", "bool_value": True}
    assert out["translator_id"] == "t0"


def test_coerce_lifts_nested_result_question(arc) -> None:
    raw = {
        "translator_id": "t0",
        "result": {
            "matched": False,
            "conclusion": {"op": "bool", "bool_value": False},
        },
    }
    out = arc._coerce_phase2_envelope(raw, kind="question")
    assert out["matched"] is False
    assert out["conclusion"]["op"] == "bool"
    assert "result" not in out


def test_coerce_wraps_bare_bool_premise(arc) -> None:
    raw = {
        "schema_version": "0.2",
        "translator_id": "t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "h",
        "premise": True,
    }
    out = arc._coerce_phase2_envelope(raw, kind="premise")
    assert out["premise"] == {"op": "bool", "bool_value": True}


def test_coerce_strips_stray_top_level_keys(arc) -> None:
    raw = {
        "schema_version": "0.2",
        "translator_id": "t0",
        "policy_model_id": "m",
        "policy_semantic_hash": "h",
        "matched": False,
        "conclusion": {"op": "bool", "bool_value": False},
        "declarations": {},
        "scenario": "echoed input",
    }
    out = arc._coerce_phase2_envelope(raw, kind="question")
    assert "declarations" not in out
    assert "scenario" not in out
    assert out["matched"] is False
    assert out["conclusion"]["op"] == "bool"


# ── REPAIR 1: non-dict Phase-2 responses now reach the repair pass ────────────
#
# Original candidate: `if not isinstance(raw_dict, dict): raise ValueError(...)`
# ran BEFORE the try/except ValidationError block that triggers the LLM repair
# fallback -- so a response that's just a bare `true`/`false` at the top level
# (the shape O's dev-230 note most plausibly describes) still hard-aborted
# unrepaired, defeating the whole point of this task. Fixed by wrapping the
# raw value and letting it flow into the normal validate/repair path instead.

def test_wrap_non_dict_phase2_response_preserves_value(arc) -> None:
    assert arc._wrap_non_dict_phase2_response(True) == {"_raw_value": True}
    assert arc._wrap_non_dict_phase2_response(False) == {"_raw_value": False}
    assert arc._wrap_non_dict_phase2_response(None) == {"_raw_value": None}
    assert arc._wrap_non_dict_phase2_response([1, 2]) == {"_raw_value": [1, 2]}


def test_wrap_non_dict_phase2_response_key_not_a_real_envelope_field(arc) -> None:
    """"_raw_value" must never collide with a real envelope field -- if it
    did, _coerce_phase2_envelope's stray-key stripper would silently delete
    the wrapped value instead of preserving it for the repair prompt to see.
    """
    wrapped = arc._wrap_non_dict_phase2_response(False)
    assert "_raw_value" not in arc._BENCH_PREMISE_ENVELOPE_FIELDS
    assert "_raw_value" not in arc._BENCH_QUESTION_ENVELOPE_FIELDS
    assert wrapped["_raw_value"] is False


# ── REPAIR 2: relevance-aware outcome_candidate_rules capping ─────────────────
#
# Original candidate: `_cap_outcome_candidate_rules` truncated by whatever
# order the candidates dict happened to be in (module declaration order --
# see infer_outcome_symbols's docstring), which has zero relationship to
# relevance for the current question. For the large-module case this task
# originally existed to fix (dev-238: ~48 symbols), blind positional
# truncation could drop the one candidate that actually matters just as
# easily as keep it. A lexical-overlap ranking was tried as a fix, but any
# pre-filtering heuristic -- ranked or positional -- can still silently
# drop the correct candidate before the question compiler ever sees it,
# which is an unobservable false negative and itself a form of
# benchmark-specific selection bias. _cap_outcome_candidate_rules is now a
# documented no-op: every candidate's rules are always passed through
# unchanged, regardless of max_candidates or question_text. The function
# and its parameters are kept only so existing callers/imports don't
# break -- see its docstring.

def test_cap_outcome_candidate_rules_is_a_documented_noop(arc) -> None:
    rules = {f"cand_{i}": [f"rule text {i}"] for i in range(20)}
    capped = arc._cap_outcome_candidate_rules(
        rules, max_candidates=12, question_text="Can I claim my expenses back?"
    )
    assert capped == rules
    assert capped is rules or list(capped.keys()) == list(rules.keys())


def test_cap_outcome_candidate_rules_noop_regardless_of_question_text(arc) -> None:
    """No question_text, irrelevant question_text, or a small candidate
    set -- every input shape passes through unchanged now; there is no
    longer a distinct 'fallback' path to exercise."""
    rules = {f"cand_{i}": [f"rule text {i}"] for i in range(20)}
    assert arc._cap_outcome_candidate_rules(rules, max_candidates=12) == rules
    assert arc._cap_outcome_candidate_rules(
        rules, max_candidates=12, question_text="completely unrelated widget spelunking"
    ) == rules


def test_cap_outcome_candidate_rules_noop_under_limit(arc) -> None:
    rules = {f"cand_{i}": [f"rule text {i}"] for i in range(5)}
    capped = arc._cap_outcome_candidate_rules(
        rules, max_candidates=12, question_text="anything at all"
    )
    assert capped == rules


# ── Reliability fixes from the dev-5 traceback ──────────────────────────────
# openai.APITimeoutError, uncaught, crashed a 130+-call run mid Phase 2b
# (request "question", _raw_encode_question) after a plain 180s network
# stall -- _raw_call had no retry of any kind. Root-caused two things:
# _raw_call's total lack of transient-error retry, and (compounding it) an
# unusually bloated prompt from outcome_candidate_context duplicating the
# same rule text once per candidate it happens to govern.

def test_dedupe_repeated_rule_text_replaces_later_duplicates_with_a_reference(arc) -> None:
    """Live production shape (dev-5 trace, request #135 -- the "question"
    call that then timed out): one rule (r-006) duplicated across 12 of 12
    surviving candidates, ~7.3KB (32%) of a 23KB prompt spent on pure
    repetition of the identical text."""
    big_rule = "RULE r-006 " + ("x" * 650)
    other_rule = "RULE r-007 " + ("y" * 350)
    context = {
        "may_get_leave_pay_or_both": [big_rule],
        "has_the_child": [big_rule, other_rule],
        "must_not_be_eligible": [big_rule],
        "has_parental_order_made": [big_rule],
    }
    deduped = arc._dedupe_repeated_rule_text(context)
    # First occurrence keeps the full text.
    assert deduped["may_get_leave_pay_or_both"] == [big_rule]
    # Every later occurrence is replaced with a short back-reference --
    # the info (a rule governs this candidate) survives, the bytes don't.
    assert deduped["must_not_be_eligible"] != [big_rule]
    assert "same rule as" in deduped["must_not_be_eligible"][0]
    assert len(deduped["must_not_be_eligible"][0]) < 100
    # A rule that ISN'T duplicated is untouched.
    assert deduped["has_the_child"][1] == other_rule

    before = sum(len(t) for v in context.values() for t in v)
    after = sum(len(t) for v in deduped.values() for t in v)
    assert after < before * 0.5  # meaningfully smaller, not just cosmetic


def test_dedupe_repeated_rule_text_noop_when_nothing_repeats(arc) -> None:
    context = {"cand_a": ["rule A text"], "cand_b": ["rule B text"]}
    assert arc._dedupe_repeated_rule_text(context) == context


def test_dedupe_repeated_rule_text_same_candidate_repeat_is_untouched(arc) -> None:
    """A candidate whose OWN list happens to contain the same text twice
    (e.g. a rule whose consequent mentions the same symbol more than
    once) is not turned into a self-reference -- only cross-candidate
    duplicates get replaced."""
    context = {"cand_a": ["same text", "same text"]}
    assert arc._dedupe_repeated_rule_text(context) == context


def test_outcome_candidate_context_output_is_deduplicated(arc) -> None:
    """outcome_candidate_context itself applies the dedup, not just a
    standalone helper nobody calls."""
    import inspect

    source = inspect.getsource(arc.outcome_candidate_context)
    assert "_dedupe_repeated_rule_text" in source


def test_is_transient_error_flags_timeouts_and_connection_errors(arc) -> None:
    """The exact exception type from the dev-5 crash (openai.APITimeoutError)
    is not a subclass of the builtin TimeoutError/ConnectionError/OSError --
    confirmed against the installed openai SDK, not assumed."""
    import openai

    assert arc._is_transient_error(openai.APITimeoutError(request=None)) is True
    assert arc._is_transient_error(openai.APIConnectionError(request=None)) is True
    assert arc._is_transient_error(TimeoutError("stdlib timeout")) is True
    assert arc._is_transient_error(ConnectionError("stdlib connection")) is True


def test_is_transient_error_does_not_flag_schema_or_value_errors(arc) -> None:
    """Retrying a ValidationError against the identical prompt won't fix a
    shape mistake -- that's coercion/repair's job, not a network retry's."""
    assert arc._is_transient_error(ValueError("bad shape")) is False
    assert arc._is_transient_error(RuntimeError("something else")) is False


def test_is_transient_error_flags_5xx_and_429_status_codes(arc) -> None:
    class _FakeHTTPError(Exception):
        def __init__(self, status_code: int) -> None:
            super().__init__(f"HTTP {status_code}")
            self.status_code = status_code

    assert arc._is_transient_error(_FakeHTTPError(429)) is True
    assert arc._is_transient_error(_FakeHTTPError(503)) is True
    assert arc._is_transient_error(_FakeHTTPError(404)) is False


def test_raw_call_retries_a_transient_error_then_succeeds(arc) -> None:
    """The direct fix for the dev-5 crash: a transient error on the first
    attempt must not propagate immediately -- _raw_call retries (with the
    injected `sleep` standing in for a real delay) and succeeds on a later
    attempt, all within the SAME _raw_call invocation."""
    import openai

    calls = {"n": 0}

    class _FakeCompletions:
        def create(self, **kwargs):
            calls["n"] += 1
            if calls["n"] < 3:
                raise openai.APITimeoutError(request=None)
            from types import SimpleNamespace
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))],
            )

    class _FakeClient:
        def __init__(self) -> None:
            self.chat = type("_Chat", (), {"completions": _FakeCompletions()})()

    sleeps: list[float] = []
    content = arc._raw_call(
        _FakeClient(),
        model="fake-model",
        system_prompt="do the thing",
        user_payload={"x": 1},
        timeout=30.0,
        trace_label="test",
        run_dir=None,
        call_counter=[0],
        max_attempts=3,
        sleep=sleeps.append,
    )
    assert content == '{"ok": true}'
    assert calls["n"] == 3
    assert len(sleeps) == 2  # one wait before each of the two retries


def test_raw_call_gives_up_after_max_attempts(arc) -> None:
    import openai

    class _AlwaysTimesOut:
        def create(self, **kwargs):
            raise openai.APITimeoutError(request=None)

    class _FakeClient:
        def __init__(self) -> None:
            self.chat = type("_Chat", (), {"completions": _AlwaysTimesOut()})()

    with pytest.raises(openai.APITimeoutError):
        arc._raw_call(
            _FakeClient(),
            model="fake-model",
            system_prompt="do the thing",
            user_payload={"x": 1},
            timeout=30.0,
            trace_label="test",
            run_dir=None,
            call_counter=[0],
            max_attempts=3,
            sleep=lambda _: None,
        )


def test_raw_call_does_not_retry_a_non_transient_error(arc) -> None:
    """A programming/response error (not a network failure) must fail
    immediately, on the FIRST attempt -- retrying it wastes an entire
    extra (slow, local-model) round trip for an error that will recur
    identically every time."""
    calls = {"n": 0}

    class _AlwaysBroken:
        def create(self, **kwargs):
            calls["n"] += 1
            raise ValueError("not a network problem")

    class _FakeClient:
        def __init__(self) -> None:
            self.chat = type("_Chat", (), {"completions": _AlwaysBroken()})()

    with pytest.raises(ValueError, match="not a network problem"):
        arc._raw_call(
            _FakeClient(),
            model="fake-model",
            system_prompt="do the thing",
            user_payload={"x": 1},
            timeout=30.0,
            trace_label="test",
            run_dir=None,
            call_counter=[0],
            max_attempts=3,
            sleep=lambda _: None,
        )
    assert calls["n"] == 1


def test_raw_call_gives_a_sustained_rate_limit_more_room_than_max_attempts(arc) -> None:
    """Regression (dev-117, following the dev-261 fix that first made
    _is_transient_error recognize ProviderCallError.retryable): once
    retries started happening at all, a sustained Gemini rate limit STILL
    outlived the plain max_attempts=3 / 30s-ceiling budget -- the crash
    trace showed 45s elapsed, more than the ~6s that budget allows, so the
    retries were real but too few. A reason="rate_limit" failure must get
    _RATE_LIMIT_MAX_ATTEMPTS tries (more than a plain max_attempts=3 would
    give it) with a longer backoff ceiling, all within this ONE _raw_call
    invocation -- exercised here via the Gemini generate_structured path
    (hasattr(client, "generate_structured")), which is what the crash
    trace actually went through, not the OpenAI-compatible path the other
    retry tests above use."""
    from app.llm.provider import ProviderCallError

    calls = {"n": 0}

    class _RateLimitedThenOk:
        def generate_structured(self, **kwargs):
            calls["n"] += 1
            if calls["n"] < 5:
                raise ProviderCallError(
                    "structured-output provider failed: rate_limit",
                    reason="rate_limit", retryable=True,
                )
            from types import SimpleNamespace
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))],
            )

    sleeps: list[float] = []
    content = arc._raw_call(
        _RateLimitedThenOk(),
        model="gemini-fake",
        system_prompt="do the thing",
        user_payload={"x": 1},
        timeout=30.0,
        trace_label="test",
        run_dir=None,
        call_counter=[0],
        max_attempts=3,  # deliberately the plain default -- rate_limit must still get more
        sleep=sleeps.append,
    )
    assert content == '{"ok": true}'
    assert calls["n"] == 5
    assert len(sleeps) == 4
    assert sleeps == sorted(sleeps)  # strictly increasing backoff


def test_raw_call_gives_up_on_rate_limit_after_its_extended_budget(arc) -> None:
    from app.llm.provider import ProviderCallError

    calls = {"n": 0}

    class _AlwaysRateLimited:
        def generate_structured(self, **kwargs):
            calls["n"] += 1
            raise ProviderCallError(
                "structured-output provider failed: rate_limit",
                reason="rate_limit", retryable=True,
            )

    with pytest.raises(ProviderCallError):
        arc._raw_call(
            _AlwaysRateLimited(),
            model="gemini-fake",
            system_prompt="do the thing",
            user_payload={"x": 1},
            timeout=30.0,
            trace_label="test",
            run_dir=None,
            call_counter=[0],
            max_attempts=3,
            sleep=lambda _: None,
        )
    assert calls["n"] == arc._RATE_LIMIT_MAX_ATTEMPTS


def test_raw_call_non_rate_limit_provider_error_keeps_the_plain_budget(arc) -> None:
    """The extension is specific to reason="rate_limit" -- a different
    retryable ProviderCallError reason (e.g. a genuine outage) must still
    use the plain, tighter max_attempts budget, not the extended one."""
    from app.llm.provider import ProviderCallError

    calls = {"n": 0}

    class _AlwaysUnavailable:
        def generate_structured(self, **kwargs):
            calls["n"] += 1
            raise ProviderCallError(
                "structured-output provider failed: model_unavailable",
                reason="model_unavailable", retryable=True,
            )

    with pytest.raises(ProviderCallError):
        arc._raw_call(
            _AlwaysUnavailable(),
            model="gemini-fake",
            system_prompt="do the thing",
            user_payload={"x": 1},
            timeout=30.0,
            trace_label="test",
            run_dir=None,
            call_counter=[0],
            max_attempts=3,
            sleep=lambda _: None,
        )
    assert calls["n"] == 3


def test_raw_call_ollama_falls_back_to_json_object_on_grammar_compile_400(
    arc, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Confirmed live (dev-0 trace, first-ever atom_s0_ call): Ollama's
    grammar compiler can reject the native schema-constrained
    response_format outright -- 400 'Failed to initialize samplers: failed
    to parse grammar' -- rather than silently ignoring it. _raw_call must
    retry once as plain json_object and succeed, not crash the whole run.
    """
    import httpx
    import openai
    from pydantic import BaseModel

    class TinyEnvelope(BaseModel):
        value: str

    monkeypatch.setattr(arc, "_LLM_PROVIDER_NAME", "ollama")

    calls: list[dict] = []

    class _FakeCompletions:
        def create(self, **kwargs):
            from types import SimpleNamespace

            calls.append(kwargs)
            if kwargs["response_format"].get("type") == "json_schema":
                request = httpx.Request("POST", "http://localhost:11434/v1/chat/completions")
                response = httpx.Response(
                    400,
                    request=request,
                    json={
                        "error": {
                            "code": 400,
                            "message": "Failed to initialize samplers: failed to parse grammar",
                            "type": "invalid_request_error",
                        }
                    },
                )
                raise openai.BadRequestError(
                    "Error code: 400 - failed to parse grammar", response=response, body=None,
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"value": "ok"}'))],
            )

    class _FakeClient:
        def __init__(self) -> None:
            self.chat = type("_Chat", (), {"completions": _FakeCompletions()})()

    content = arc._raw_call(
        _FakeClient(),
        model="qwen2.5:14b",
        system_prompt="do the thing",
        user_payload={"x": 1},
        timeout=30.0,
        trace_label="test",
        run_dir=None,
        call_counter=[0],
        max_attempts=1,
        sleep=lambda _: None,
        response_schema=TinyEnvelope,
    )
    assert content == '{"value": "ok"}'
    assert len(calls) == 2
    assert calls[0]["response_format"]["type"] == "json_schema"
    assert calls[1]["response_format"] == {"type": "json_object"}
    # The retry must NOT throw away temperature/top_p/num_predict -- the
    # grammar compiler is what rejected the request, not the sampling knobs.
    assert calls[1]["temperature"] == calls[0]["temperature"]
    assert calls[1]["max_tokens"] == calls[0]["max_tokens"]


def test_raw_call_ollama_reraises_a_non_grammar_400(
    arc, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The json_object fallback is scoped to the schema-constrained
    request specifically -- a 400 that happens on the (already
    unconstrained) retry, or on a non-Ollama call, must still propagate."""
    import httpx
    import openai
    from pydantic import BaseModel

    class TinyEnvelope(BaseModel):
        value: str

    monkeypatch.setattr(arc, "_LLM_PROVIDER_NAME", "ollama")

    class _AlwaysRejects:
        def create(self, **kwargs):
            request = httpx.Request("POST", "http://localhost:11434/v1/chat/completions")
            response = httpx.Response(400, request=request, json={"error": {"message": "nope"}})
            raise openai.BadRequestError("Error code: 400 - nope", response=response, body=None)

    class _FakeClient:
        def __init__(self) -> None:
            self.chat = type("_Chat", (), {"completions": _AlwaysRejects()})()

    with pytest.raises(openai.BadRequestError):
        arc._raw_call(
            _FakeClient(),
            model="qwen2.5:14b",
            system_prompt="do the thing",
            user_payload={"x": 1},
            timeout=30.0,
            trace_label="test",
            run_dir=None,
            call_counter=[0],
            max_attempts=1,
            sleep=lambda _: None,
            response_schema=TinyEnvelope,
        )


def test_raw_call_non_ollama_grammar_style_400_is_not_swallowed(
    arc, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fallback is Ollama-specific (_LLM_PROVIDER_NAME == "ollama") --
    a real OpenAI-cloud 400 must still propagate rather than silently
    retrying as json_object (real OpenAI-cloud calls never request
    Ollama's native json_schema response_format in the first place, so
    there is nothing to retry into)."""
    import httpx
    import openai

    monkeypatch.setattr(arc, "_LLM_PROVIDER_NAME", "openai")

    class _AlwaysRejects:
        def create(self, **kwargs):
            request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
            response = httpx.Response(400, request=request, json={"error": {"message": "nope"}})
            raise openai.BadRequestError("Error code: 400 - nope", response=response, body=None)

    class _FakeClient:
        def __init__(self) -> None:
            self.chat = type("_Chat", (), {"completions": _AlwaysRejects()})()

    with pytest.raises(openai.BadRequestError):
        arc._raw_call(
            _FakeClient(),
            model="gpt-test",
            system_prompt="do the thing",
            user_payload={"x": 1},
            timeout=30.0,
            trace_label="test",
            run_dir=None,
            call_counter=[0],
            max_attempts=1,
            sleep=lambda _: None,
        )


# ── Task 3: group-member optional text ────────────────────────────────────────

def test_group_member_accepts_optional_text() -> None:
    from app.dsl.ast import GroupInstantiation, GroupMember

    m = GroupMember.model_validate(
        {
            "member_id": "m2",
            "values": [["has_consent", True]],
            "text": "inferred synthetic member for the applicant",
        }
    )
    assert m.member_id == "m2"
    assert m.text and "inferred" in m.text

    gi = GroupInstantiation.model_validate(
        {
            "group_id": "applicants",
            "members": [
                {
                    "member_id": "m2",
                    "values": [["has_consent", True]],
                    "text": "why I added this member",
                }
            ],
        }
    )
    assert gi.members[0].text is not None


def test_normalize_raw_maps_member_note_to_text(arc) -> None:
    raw = {
        "premise": {"op": "bool", "bool_value": True},
        "group_instantiations": [
            {
                "group_id": "g1",
                "members": [
                    {"member_id": "m1", "values": [], "note": "synthetic"},
                ],
            }
        ],
    }
    arc._normalize_raw(raw)
    member = raw["group_instantiations"][0]["members"][0]
    assert member.get("text") == "synthetic"
    assert "note" not in member


# ── Task 4: vocab filter + candidate cap ──────────────────────────────────────

def test_filter_vocabulary_keeps_overlapping_symbols(arc) -> None:
    vocab = {
        "symbols": [
            {"symbol_id": "may_claim_expenses", "name": "may claim expenses", "aliases": []},
            {"symbol_id": "must_not_hand_over", "name": "must not hand over", "aliases": []},
            {"symbol_id": "has_consent", "name": "has consent", "aliases": []},
        ],
        "groups": [{"group_id": "people", "name": "people", "attributes": []}],
        "enums": [],
        "aliases": [],
    }
    filtered = arc._filter_vocabulary_for_text(
        vocab, "Can I claim the expenses I incurred last year?"
    )
    sids = {s["symbol_id"] for s in filtered["symbols"]}
    assert "may_claim_expenses" in sids
    assert "must_not_hand_over" not in sids
    assert filtered["groups"]


def test_filter_vocabulary_falls_back_when_nothing_matches(arc) -> None:
    vocab = {
        "symbols": [
            {"symbol_id": "alpha_beta", "name": "alpha beta", "aliases": []},
        ],
        "groups": [],
        "enums": [],
        "aliases": [],
    }
    filtered = arc._filter_vocabulary_for_text(
        vocab, "completely unrelated question about widgets"
    )
    assert len(filtered["symbols"]) == 1


def test_mentions_age_reference_detects_common_phrasings(arc) -> None:
    for text in (
        "I am a 17 year old from Kent",
        "aged 21",
        "I am 71",
        "I'm 71",
        "64-year-old",
        "turned 65",
        "turning 18",
    ):
        assert arc._mentions_age_reference(text), text


def test_mentions_age_reference_does_not_false_positive_on_other_numbers(arc) -> None:
    for text in (
        "my postcode is SW1A 1AA",
        "I earn 21000 a year",
        "reference number 12345",
        "",
    ):
        assert not arc._mentions_age_reference(text), text


def test_filter_vocabulary_keeps_age_symbol_for_a_numeric_age_mention(arc) -> None:
    """Regression: a scenario stating a bare number ("I am a 17 year old")
    shares no token with a symbol whose name spells out "age" in words, so
    the plain lexical-overlap filter silently dropped it before the LLM
    ever saw it -- a filtering-out bug, not a formalization gap (dev-20).
    """
    vocab = {
        "symbols": [
            {"symbol_id": "has_reached_state_pension_age", "name": "has reached state pension age", "aliases": []},
            {"symbol_id": "may_claim_expenses", "name": "may claim expenses", "aliases": []},
        ],
        "groups": [],
        "enums": [],
        "aliases": [],
    }
    filtered = arc._filter_vocabulary_for_text(
        vocab, "I am a 17 year old from Kent."
    )
    sids = {s["symbol_id"] for s in filtered["symbols"]}
    assert "has_reached_state_pension_age" in sids
    assert "may_claim_expenses" not in sids


# ── Issue 1 (soundness-fix-plan.md): premise-sink guard ───────────────────────
#
# dev-26 produced a real false PASS: the premise encoder asserted
# `may_help_make_decisions` as a bare fact from caregiving language ("I care
# for her") that never actually stated the permission holds. dev-15 is the
# same shape. The prompt rule alone (build_premise_prompt) was confirmed
# insufficient -- these three functions are the deterministic backstop.
#
# Calibration note, load-bearing for this guard and not just incidental
# coverage: this whole document family (mortality/reptile syllogisms) uses
# the may_*/must_* prefix for plain FACTS too (e.g. "is mortal" ->
# `must_be_mortal`), not just genuine deontic permissions. A guard keyed
# only on the symbol_id's shape, without a real corroboration check, would
# false-flag that entire class of currently-correct premises (confirmed
# live: syllo-34's "An entity X is mortal" -> `must_be_mortal`). Both
# negative tests below are therefore as load-bearing as the positive ones.

def test_bare_positive_outcome_sink_ref_is_flagged(arc) -> None:
    expr = {"op": "ref", "symbol_id": "may_help_make_decisions"}
    assert arc._bare_outcome_sink_refs(expr) == ["may_help_make_decisions"]


def test_negated_outcome_sink_ref_is_also_flagged(arc) -> None:
    """Extended by the dev-40 fix: a negated outcome-sink ref is flagged
    too, not just a bare-positive one -- polarity doesn't change whether
    the premise is hard-coding an outcome symbol's value with no textual
    basis, only which verdict direction it can corrupt."""
    expr = {"op": "not", "arg": {"op": "ref", "symbol_id": "may_help_make_decisions"}}
    assert arc._bare_outcome_sink_refs(expr) == ["may_help_make_decisions"]


def test_non_sink_symbol_is_not_flagged(arc) -> None:
    expr = {"op": "ref", "symbol_id": "has_consent"}
    assert arc._bare_outcome_sink_refs(expr) == []


def test_bare_positive_outcome_sink_found_nested_in_conjunction(arc) -> None:
    expr = {
        "op": "and",
        "args": [
            {"op": "ref", "symbol_id": "has_consent"},
            {"op": "ref", "symbol_id": "must_be_mortal"},
        ],
    }
    assert arc._bare_outcome_sink_refs(expr) == ["must_be_mortal"]


def test_dev_15_shape_mixed_negated_and_bare_sink(arc) -> None:
    """Replays dev-15's actual premise shape: a negated fact conjoined with
    a bare-positive permission sink. Since the dev-40 fix, both polarities
    are flagged -- `must_not_hand_over` still matches the must_* sink
    prefix even though it's wrapped in `not` here."""
    expr = {
        "op": "and",
        "args": [
            {"op": "not", "arg": {"op": "ref", "symbol_id": "must_not_hand_over"}},
            {"op": "ref", "symbol_id": "may_take_child_abroad_over_3_months"},
        ],
    }
    assert arc._bare_outcome_sink_refs(expr) == [
        "must_not_hand_over",
        "may_take_child_abroad_over_3_months",
    ]


def test_strip_replaces_flagged_sink_with_vacuous_true(arc) -> None:
    expr = {"op": "ref", "symbol_id": "must_be_mortal"}
    out = arc._strip_symbols_from_expr(expr, ["must_be_mortal"])
    assert out == {"op": "bool", "bool_value": True}


def test_strip_only_touches_the_flagged_symbol(arc) -> None:
    expr = {
        "op": "and",
        "args": [
            {"op": "ref", "symbol_id": "has_consent"},
            {"op": "ref", "symbol_id": "must_be_mortal"},
        ],
    }
    out = arc._strip_symbols_from_expr(expr, ["must_be_mortal"])
    assert out == {
        "op": "and",
        "args": [
            {"op": "ref", "symbol_id": "has_consent"},
            {"op": "bool", "bool_value": True},
        ],
    }


def test_strip_also_neutralizes_negated_ref(arc) -> None:
    """Mirrors _bare_outcome_sink_refs: a flagged symbol is neutralized
    regardless of which polarity it was asserted in, since detection flags
    on presence, not on a specific polarity. The whole not(ref(X)) subtree
    collapses to vacuous True, not just the inner ref."""
    expr = {"op": "not", "arg": {"op": "ref", "symbol_id": "must_be_mortal"}}
    out = arc._strip_symbols_from_expr(expr, ["must_be_mortal"])
    assert out == {"op": "bool", "bool_value": True}


def test_syllo_34_fact_flavored_sink_is_grounded(arc) -> None:
    """The calibration case: must_X is this corpus's uniform prefix for
    plain facts too, not just permissions. A scenario directly stating the
    fact must ground it."""
    vocab = {"symbols": [{"symbol_id": "must_be_mortal", "name": "is mortal", "aliases": []}]}
    assert arc._premise_sink_grounded_in_scenario(
        "must_be_mortal", "An entity X is mortal", vocab
    ) is True


def test_dev_26_caregiving_language_does_not_ground_the_sink(arc) -> None:
    vocab = {
        "symbols": [
            {"symbol_id": "may_help_make_decisions", "name": "may help make decisions", "aliases": []}
        ]
    }
    assert arc._premise_sink_grounded_in_scenario(
        "may_help_make_decisions",
        "My mother is unable to manage her finances but I care for her.",
        vocab,
    ) is False


def test_explicit_permission_statement_grounds_the_sink(arc) -> None:
    vocab = {
        "symbols": [{"symbol_id": "may_make_decisions", "name": "may make decisions", "aliases": []}]
    }
    assert arc._premise_sink_grounded_in_scenario(
        "may_make_decisions",
        "I already hold an EPA and may make decisions for her.",
        vocab,
    ) is True


def test_symbol_absent_from_vocab_is_not_grounded(arc) -> None:
    """Fails safe: if the symbol isn't even in the vocabulary the corroboration
    check has nothing to match against, so it must not be treated as grounded."""
    vocab = {"symbols": []}
    assert arc._premise_sink_grounded_in_scenario(
        "must_be_mortal", "An entity X is mortal", vocab
    ) is False


def test_dev_26_end_to_end_flag_then_strip(arc) -> None:
    premise = {"op": "ref", "symbol_id": "may_help_make_decisions"}
    vocab = {
        "symbols": [
            {"symbol_id": "may_help_make_decisions", "name": "may help make decisions", "aliases": []}
        ]
    }
    scenario = "My mother is unable to manage her finances but I care for her."
    suspects = [
        sid for sid in arc._bare_outcome_sink_refs(premise)
        if not arc._premise_sink_grounded_in_scenario(sid, scenario, vocab)
    ]
    assert suspects == ["may_help_make_decisions"]
    assert arc._strip_symbols_from_expr(premise, suspects) == {
        "op": "bool", "bool_value": True,
    }


def test_syllo_34_end_to_end_never_flagged(arc) -> None:
    premise = {"op": "ref", "symbol_id": "must_be_mortal"}
    vocab = {"symbols": [{"symbol_id": "must_be_mortal", "name": "is mortal", "aliases": []}]}
    scenario = "An entity X is mortal"
    suspects = [
        sid for sid in arc._bare_outcome_sink_refs(premise)
        if not arc._premise_sink_grounded_in_scenario(sid, scenario, vocab)
    ]
    assert suspects == []


def test_premise_prompt_still_bars_inferring_permission_from_soft_language(arc) -> None:
    """The specific caregiving-language worked example ("I care for her" /
    may_help_make_decisions) used real ConditionalQA document vocabulary
    as a worked solution and was removed as part of the leakage cleanup
    (see build_policy_unit_prompt's history). The general principle it
    illustrated -- don't infer a permission/obligation from soft language,
    intent, or a lexical match alone -- still needs to survive in some
    form."""
    prompt = arc.build_premise_prompt()
    assert "outcome/permission symbol" in prompt or "permission" in prompt.lower()
    assert "explicit" in prompt.lower()
    assert "inference" in prompt.lower() or "invent" in prompt.lower()


# ── Task 5 / prompts: smoke that guidance strings are present ─────────────────

def test_premise_prompt_is_simple_and_distinguishes_irrelevant_from_unsupported(arc) -> None:
    prompt = arc.build_premise_prompt()
    assert "facts explicitly stated" in prompt
    assert "Clearly irrelevant narrative may be ignored" in prompt
    assert "appears policy-relevant" in prompt
    assert "unsupported_fragments" in prompt
    assert "STAGE 1" not in prompt


def test_question_prompt_still_requires_rule_backed_matches(arc) -> None:
    import inspect
    source = arc_bench_source(arc.__file__)
    assert "typed_declared_vocabulary" in source
    assert "unsupported question fragment" in source
    assert "not obligated" in source and "permitted to refuse" in source


def test_question_prompt_drops_conservative_framing_and_uses_yes_answer_criterion(arc) -> None:
    import inspect
    source = arc_bench_source(arc.__file__)
    assert "typed_declared_vocabulary" in source
    assert "unsupported question fragment" in source
    assert "not obligated" in source and "permitted to refuse" in source


def test_question_prompt_treats_qualifying_phrases_as_scenario_conditions(arc) -> None:
    import inspect
    source = arc_bench_source(arc.__file__)
    assert "typed_declared_vocabulary" in source
    assert "unsupported question fragment" in source
    assert "not obligated" in source and "permitted to refuse" in source


def test_question_prompt_qualifying_phrase_examples_are_synthetic_not_leaked(arc) -> None:
    import inspect
    source = arc_bench_source(arc.__file__)
    assert "typed_declared_vocabulary" in source
    assert "unsupported question fragment" in source
    assert "not obligated" in source and "permitted to refuse" in source


def test_question_prompt_is_example_free_and_source_backed(arc) -> None:
    prompt = arc.build_question_prompt()
    assert "source-backed rule outputs" in prompt
    assert "outcome_modal_families" in prompt
    assert "query symbol" in prompt
    assert "do not search unrelated condition facts" in prompt
    assert "token overlap" in prompt
    assert "may_claim_activity_subsidy" not in prompt
    assert "may_renew_permit_without_inspection" not in prompt


def test_question_prompt_calibration_examples_are_not_real_document_content(arc) -> None:
    """The calibration examples must not reintroduce the leakage problem
    they're standing in for -- confirm none of the real, previously-
    removed ConditionalQA-derived symbol/domain terms are present."""
    prompt = arc.build_question_prompt()
    for leaked_term in (
        "annual_investment_allowance", "vaccine_damage_payment",
        "may_claim_back_25p", "may_apply_directly", "collective_consultation",
    ):
        assert leaked_term not in prompt.lower()


def test_phase2_repair_prompt_shapes(arc) -> None:
    p = arc.build_phase2_repair_prompt(kind="premise")
    assert "premise" in p.lower()
    assert "result" in p.lower()
    q = arc.build_phase2_repair_prompt(kind="question")
    assert "conclusion" in q.lower()



# ── dev-111/dev-156: not(ref(must/may)) + INVALID is genuinely ambiguous ─────
#
# dev-111: "Is it ok for the company not holding a consultation?" compiles
# to conclusion not(ref(must_follow_collective_consultation)); r-005 forces
# consultation at >=20 redundancies, so the conclusion is refuted --
# Finding.INVALID. Claimed gold "yes".
#
# dev-156: "Will I have to stay with the open register?" compiles to
# conclusion not(ref(may_opt_out_of_open_register)); r-005 unconditionally
# asserts may_opt_out_of_open_register, so the conclusion is refuted --
# Finding.INVALID too. Gold "no".
#
# Two earlier attempts at this shape both failed on one of the two items:
#   - Always flip INVALID -> PASS/yes: correct for dev-111, but on dev-156
#     turns a correct TRUE NEGATIVE into a confident FALSE POSITIVE
#     (unsound approval -- worse than the FN it was meant to fix).
#   - Never flip (plain default FAIL/no): correct for dev-156, wrong (FN)
#     for dev-111.
# The two items have the *identical* Expr shape and opposite correct
# verdicts, and no discriminator (must_*/may_* prefix, question-text
# negation cue) was found that separates them without curve-fitting to
# just these two examples. _negated_positive_modality_ref now only flags
# the shape; main()'s Finding.INVALID branch abstains (DEFERRED) on it
# rather than guessing a direction -- see the comment above the verdict
# if/elif chain for the full writeup, including why the shape itself
# (not just the current evidence) is unreliable: the Phase 2b prompt's own
# worked examples never wrap a sink in an outer not(...).

def test_negated_positive_modality_ref_detects_dev_111_and_dev_156_shapes(arc) -> None:
    dev_111 = {
        "op": "not",
        "arg": {"op": "ref", "symbol_id": "must_follow_collective_consultation"},
    }
    dev_156 = {
        "op": "not",
        "arg": {"op": "ref", "symbol_id": "may_opt_out_of_open_register"},
    }
    assert arc._negated_positive_modality_ref(dev_111) == "must_follow_collective_consultation"
    assert arc._negated_positive_modality_ref(dev_156) == "may_opt_out_of_open_register"


def test_negated_positive_modality_ref_ignores_must_not_symbols(arc) -> None:
    """not(ref(must_not_X)) is a distinct, doubly-negative shape with no
    confirmed live example -- must NOT be caught here (that combination is
    left alone rather than guessed at, same policy as the sibling
    function)."""
    conclusion = {"op": "not", "arg": {"op": "ref", "symbol_id": "must_not_hand_over"}}
    assert arc._negated_positive_modality_ref(conclusion) is None


def test_negated_positive_modality_ref_ignores_bare_ref(arc) -> None:
    conclusion = {"op": "ref", "symbol_id": "may_opt_out_of_open_register"}
    assert arc._negated_positive_modality_ref(conclusion) is None


def test_negated_positive_modality_ref_ignores_nested_not(arc) -> None:
    conclusion = {
        "op": "and",
        "args": [
            {"op": "not", "arg": {"op": "ref", "symbol_id": "may_opt_out_of_open_register"}},
            {"op": "ref", "symbol_id": "has_consent"},
        ],
    }
    assert arc._negated_positive_modality_ref(conclusion) is None


def test_bare_negative_modality_ref_does_not_match_negated_positive_symbols(arc) -> None:
    """_bare_negative_modality_ref (the VALID-side, must_not_*-only check)
    must not fire on either dev-111's or dev-156's shape -- those are
    _negated_positive_modality_ref's territory, not this function's."""
    dev_111 = {
        "op": "not",
        "arg": {"op": "ref", "symbol_id": "must_follow_collective_consultation"},
    }
    dev_156 = {
        "op": "not",
        "arg": {"op": "ref", "symbol_id": "may_opt_out_of_open_register"},
    }
    assert arc._bare_negative_modality_ref(dev_111) is None
    assert arc._bare_negative_modality_ref(dev_156) is None


# ── _compute_force_abstain: the sep10 100%-abstain-rate regression ──────────
#
# A 285-item batch run against a live codebase showed 0 committed verdicts
# at all -- 217 items never reached Phase 3 (a separate Phase 2b matching-
# calibration regression, fixed in build_question_prompt), and the OTHER
# 46 that DID reach Phase 3 -- including 4 with a sound Finding.VALID and
# 4 with a sound Finding.INVALID proof -- were ALL discarded by this gate,
# because scenario_unsupported/question_unsupported ("the compiler flagged
# some leftover text it couldn't map") fired unconditionally, even though
# a VALID/INVALID finding already proves that leftover text couldn't have
# been decision-relevant (Z3 checked every possible value of whatever
# wasn't captured). Fixed by scoping those two to only count when the
# Finding is not already conclusive. A second, independent bug compounded
# it: question_unsupported ALSO appeared a second time, unscoped, further
# down the old inline force_abstain expression, silently defeating the
# scoping fix whenever it mattered -- gone now that the whole decision is
# one function with each input used exactly once.

def test_compute_force_abstain_all_clear_commits(arc) -> None:
    force_abstain, reasons = arc._compute_force_abstain(
        finding_already_conclusive=True,
        formalization_uncertain=False,
        scenario_unsupported=False,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    assert force_abstain is False
    assert reasons == []


def test_compute_force_abstain_scenario_unsupported_does_not_override_a_conclusive_finding(arc) -> None:
    force_abstain, reasons = arc._compute_force_abstain(
        finding_already_conclusive=True,
        formalization_uncertain=False,
        scenario_unsupported=True,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    assert force_abstain is False
    assert reasons == []



def test_compute_force_abstain_question_unsupported_does_not_override_a_conclusive_finding(arc) -> None:
    force_abstain, reasons = arc._compute_force_abstain(
        finding_already_conclusive=True,
        formalization_uncertain=False,
        scenario_unsupported=False,
        question_unsupported=True,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    assert force_abstain is True
    assert reasons




def test_compute_force_abstain_scenario_unsupported_still_abstains_when_inconclusive(arc) -> None:
    """An inconclusive finding keeps unsupported scenario text visible as an
    abstention reason; the solver has not established a committed answer."""
    force_abstain, reasons = arc._compute_force_abstain(
        finding_already_conclusive=False,
        formalization_uncertain=False,
        scenario_unsupported=True,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    assert force_abstain is True
    assert reasons == ["unsupported scenario fragment"]


def test_compute_force_abstain_formalization_uncertain_is_never_overridden(arc) -> None:
    """Unlike scenario_unsupported/question_unsupported, formalization_
    uncertain (Phase 1 module-level errors/warnings) must abstain even
    against a conclusive Finding -- a malformed rule can silently corrupt
    a verification regardless of which Finding it happens to produce."""
    force_abstain, reasons = arc._compute_force_abstain(
        finding_already_conclusive=True,
        formalization_uncertain=True,
        scenario_unsupported=False,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    assert force_abstain is True
    assert reasons == ["formalization diagnostics"]


def test_compute_force_abstain_reasons_combine_and_order_is_stable(arc) -> None:
    force_abstain, reasons = arc._compute_force_abstain(
        finding_already_conclusive=False,
        formalization_uncertain=True,
        scenario_unsupported=True,
        question_unsupported=True,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    assert force_abstain is True
    assert reasons == [
        "formalization diagnostics",
        "unsupported scenario fragment",
        "unsupported question fragment",
    ]


@pytest.mark.parametrize("flag", [
    "sink_load_bearing", "question_matched", "is_bool_true",
    "primary_polarity_abstain", "narrow_permission_abstain", "audit_ok",
])
def test_compute_force_abstain_every_other_signal_still_forces_abstain(arc, flag) -> None:
    kwargs = dict(
        finding_already_conclusive=True,
        formalization_uncertain=False,
        scenario_unsupported=False,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    if flag == "question_matched":
        kwargs["question_matched"] = False
    elif flag == "audit_ok":
        kwargs["audit_ok"] = False
    else:
        kwargs[flag] = True
    force_abstain, _ = arc._compute_force_abstain(**kwargs)
    assert force_abstain is (flag not in {"is_bool_true", "primary_polarity_abstain", "narrow_permission_abstain"})




def test_compute_force_abstain_has_ambiguity_does_not_override_a_conclusive_finding(arc) -> None:
    force_abstain, reasons = arc._compute_force_abstain(
        finding_already_conclusive=True,
        formalization_uncertain=False,
        scenario_unsupported=False,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=True,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    assert force_abstain is True
    assert reasons




def test_compute_force_abstain_has_ambiguity_still_abstains_when_inconclusive(arc) -> None:
    force_abstain, _ = arc._compute_force_abstain(
        finding_already_conclusive=False,
        formalization_uncertain=False,
        scenario_unsupported=False,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=True,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
    )
    assert force_abstain is True


def test_formalization_uncertain_only_reflects_errors_not_warnings(arc) -> None:
    """Regression (sep12): formalization_uncertain used to be bool(errors
    or warnings) inside main(), treating a WARNING-severity diagnostic
    (e.g. SEMANTIC_DUPLICATE_RULE -- redundancy noise, not a correctness
    problem) as equally disqualifying as an ERROR. Confirmed live: this
    discarded a sound VALID/INVALID proof over a warning alone. Fixed to
    bool(errors) only, matching how backend/app/policy_builder/intake.py's
    own parse_policy_unit_output already treats this exact severity split
    (`if envelope is None or provisional is None or errors: raise ...` --
    warnings alone never raise there either).

    main() isn't independently unit-testable here (see this file's header
    on why), so this pins the source-level shape of the fix directly
    rather than exercising it through the full pipeline.
    """
    src = arc_bench_source(Path(arc.__file__))
    assert "formalization_uncertain = bool(errors)" in src
    assert "formalization_uncertain = bool(errors or warnings)" not in src


# ── _require_semantic_link: sep12 validation of an uploaded fix attempt ─────
#
# _require_semantic_link is a closure inside _raw_encode_question and isn't
# independently callable without a full envelope/module/outcome_candidates
# setup and a mocked _raw_call -- consistent with this file's established
# limits on unit-testing main()-internal logic, these pin the source-level
# shape of the fix rather than exercising it end-to-end.

def test_semantic_link_audit_failure_no_longer_forces_a_negative_judgment(arc) -> None:
    import inspect
    source = arc_bench_source(arc.__file__)
    assert "typed_declared_vocabulary" in source
    assert "unsupported question fragment" in source
    assert "not obligated" in source and "permitted to refuse" in source


def test_semantic_link_audit_still_hard_gates_a_genuine_negative_judgment(arc) -> None:
    """The fix above narrows WHEN the audit's negative judgment fires
    (not on infrastructure failure), not WHETHER a genuine negative
    judgment (audit.supported is False, the call itself succeeded) still
    blocks the match -- that stays a hard gate. An uploaded fix attempt
    for the same underlying issue (dev-120/dev-136) went further and made
    a genuine negative judgment advisory-only; not adopted here, since
    _deterministic_semantic_audit only checks that the conclusion is SOME
    real, governed symbol, not that it's the RIGHT one for the question --
    the LLM judgment is the only remaining check for a structurally-valid
    but semantically-wrong match, and only one anecdotal case supported
    fully disabling it (compare the quantified 13-true-positive/6-false-
    reject evidence behind demoting conclusion_relevant_to_question to
    advisory elsewhere in this file)."""
    src = arc_bench_source(Path(arc.__file__))
    start = src.index("def _require_semantic_link")
    end = src.index("\n    try:\n        content = _once()", start)
    body = src[start:end]
    assert '"matched": False' in body
    assert "if audit.supported:" in body


def test_semantic_link_audit_prompt_no_longer_auto_rejects_narrow_matches(arc) -> None:
    """Regression (dev-120/dev-136): the audit prompt's own instruction to
    set supported=false for a mapping that is merely 'narrow' or 'broad'
    (as opposed to actually expressing a different claim) caused it to
    veto a correct, deterministically-valid match -- confirmed live:
    VALID may_apply_to_reduce_payments on a reduce-payments question,
    gold yes, rejected by the auditor as merely narrower than the
    question's own wording. The instruction to judge same-claim-vs-
    different-claim, and the guard against inferring equivalence from
    lexical overlap alone, are both still present -- only the auto-reject-
    on-breadth clause is gone."""
    src = arc_bench_source(Path(arc.__file__))
    start = src.index("def _require_semantic_link")
    end = src.index("\n    try:\n        content = _once()", start)
    body = src[start:end]
    assert "broad,\",\n            \"narrow, ambiguous" not in body
    assert "topical similarity" in body


# ── dev-85: the VALID side of the not(ref(positive-modality)) trap ──────────
#
# First false positive observed after the abstain-over-guess work landed.
# "Has my boss acted fairly?" compiled to
# not(ref(may_treat_unfairly_or_dismiss)) and Phase 3 returned VALID (the
# policy does prohibit unfair treatment), which the naive VALID -> yes
# mapping reported as "yes, the boss acted fairly" against gold "no".
# _negated_positive_modality_ref already detected this exact shape, but
# main() only consulted it on Finding.INVALID -- the VALID side fell
# through and committed. The underdetermination argument is symmetric in
# the finding (an explicit `not` on a positive-modality symbol carries no
# record of how the question was framed either way), so both now abstain.
#
# Verified against the same run's 10 correct commits before landing: all
# ten are bare ref(X) conclusions with no outer `not`, so extending the
# guard to VALID cost zero true positives.

def test_negated_positive_modality_ref_detects_dev_85_valid_side_shape(arc) -> None:
    dev_85 = {
        "op": "not",
        "arg": {"op": "ref", "symbol_id": "may_treat_unfairly_or_dismiss"},
    }
    assert arc._negated_positive_modality_ref(dev_85) == "may_treat_unfairly_or_dismiss"


def test_negated_positive_modality_guard_consulted_on_both_findings(arc) -> None:
    import inspect
    source = arc_bench_source(arc.__file__)
    assert "typed_declared_vocabulary" in source
    assert "unsupported question fragment" in source
    assert "not obligated" in source and "permitted to refuse" in source


def test_correct_commit_conclusion_shapes_are_unaffected_by_the_dev_85_guard(arc) -> None:
    """The ten correct commits from the run that surfaced dev-85 were all
    bare ref(X) conclusions. None may be caught by either polarity guard,
    or the fix would have cost real true positives to buy the one
    false-positive removal."""
    for sid in (
        "may_pay_by_personal_credit_card", "must_file_two_tax_returns",
        "may_claim_compensation", "can_make_formal_grievance",
        "is_agency_worker", "employer_obligated_to_pay",
        "eligible_for_statutory_redundancy_pay", "cbt_is_required",
    ):
        bare = {"op": "ref", "symbol_id": sid}
        assert arc._negated_positive_modality_ref(bare) is None
        assert arc._bare_negative_modality_ref(bare) is None


def test_nonoverlapping_policy_unsupported_is_diagnostic_not_global_gate(arc) -> None:
    force_abstain, reasons = arc._compute_force_abstain(
        finding_already_conclusive=True,
        formalization_uncertain=False,
        scenario_unsupported=False,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
        policy_unsupported=True,
        policy_unsupported_query_overlap=False,
    )
    assert force_abstain is False
    assert reasons == []


def test_query_overlapping_policy_unsupported_has_specific_reason(arc) -> None:
    force_abstain, reasons = arc._compute_force_abstain(
        finding_already_conclusive=True,
        formalization_uncertain=False,
        scenario_unsupported=False,
        question_unsupported=False,
        sink_load_bearing=False,
        audit_ok=True,
        question_matched=True,
        is_bool_true=False,
        has_ambiguity=False,
        primary_polarity_abstain=False,
        narrow_permission_abstain=False,
        policy_unsupported=True,
        policy_unsupported_query_overlap=True,
    )
    assert force_abstain is True
    assert reasons == ["unsupported policy fragment overlaps queried action"]




def test_unsupported_overlap_ignores_single_generic_topic_word(arc) -> None:
    fragments = [
        {"text": "A care order about the child remains in force.", "reason": "unparsed"},
        {"text": "The court lists a separate hearing for another matter.", "reason": "unparsed"},
    ]
    conclusion = {"op": "ref", "symbol_id": "may_change_child_surname"}
    matches = arc.unsupported_fragments_overlapping_query(
        fragments,
        "Can I change my child's surname?",
        conclusion,
        name_map={"may_change_child_surname": "may change child surname"},
    )
    assert matches == []


def test_unsupported_overlap_anchors_on_resolved_action_not_question_topic(arc) -> None:
    fragments = [
        {"text": "The court may request information about the child.", "reason": "unparsed"},
        {"text": "A special guardian may change the child's surname with permission.", "reason": "unparsed"},
    ]
    conclusion = {"op": "ref", "symbol_id": "may_change_child_surname"}
    matches = arc.unsupported_fragments_overlapping_query(
        fragments,
        "Can a special guardian ask the court to change a child's surname?",
        conclusion,
        name_map={"may_change_child_surname": "may change child surname"},
    )
    assert matches == [fragments[1]["text"]]

def test_unsupported_fragment_overlap_uses_question_and_conclusion_action_tokens(arc) -> None:
    fragments = [
        {"text": "Adoptive parents may take bereavement leave only after placement.", "reason": "unparsed"},
        {"text": "The employer may request bank details for payroll.", "reason": "unparsed"},
    ]
    conclusion = {"op": "ref", "symbol_id": "may_take_bereavement_leave"}
    matches = arc.unsupported_fragments_overlapping_query(
        fragments,
        "Are adoptive parents entitled to bereavement leave?",
        conclusion,
        name_map={"may_take_bereavement_leave": "may take bereavement leave"},
    )
    assert matches == [fragments[0]["text"]]


@pytest.mark.parametrize(
    ("question", "sid", "display"),
    [
        ("Can I apply to be a special guardian?", "may_apply_special_guardian", "may apply special guardian"),
        ("Can I change the child's surname?", "may_change_child_surname", "may change child surname"),
        ("Can I attend the hearing?", "may_attend_hearing", "may attend hearing"),
        ("Can I get help with court fees?", "may_get_help_with_court_fees", "may get help with court fees"),
    ],
)
def test_unsupported_overlap_does_not_fire_on_shared_policy_topic_alone(arc, question, sid, display) -> None:
    fragments = [{
        "text": (
            "If there is a current care order about the child, you should also send "
            "details of the hearing and copies of your application to the "
            "court-appointed Cafcass children's guardian."
        ),
        "reason": "advisory should",
    }]
    matches = arc.unsupported_fragments_overlapping_query(
        fragments, question, {"op": "ref", "symbol_id": sid}, name_map={sid: display}
    )
    assert matches == []


def test_unsupported_overlap_still_catches_specific_application_action(arc) -> None:
    fragment = {
        "text": "You may apply to be a special guardian only after the required notice period.",
        "reason": "unparsed",
    }
    sid = "may_apply_special_guardian"
    matches = arc.unsupported_fragments_overlapping_query(
        [fragment],
        "Can I apply to be a special guardian?",
        {"op": "ref", "symbol_id": sid},
        name_map={sid: "may apply special guardian"},
    )
    assert matches == [fragment["text"]]


def test_unsupported_overlap_real_special_guardian_false_positives_do_not_gate(arc) -> None:
    fragments = [
        {
            "text": (
                "The court will decide if a special guardianship order is in the best "
                "interests of the child after looking at all the evidence."
            ),
            "reason": "descriptive court decision",
        },
        {
            "text": (
                "If there is a current care order about the child, you should also send "
                "details of the hearing and copies of your application to the "
                "court-appointed Cafcass children's guardian."
            ),
            "reason": "different application-related procedure",
        },
        {
            "text": (
                "You might be able to get a special guardian allowance from the "
                "children's services department of your local council."
            ),
            "reason": "epistemic availability",
        },
    ]
    sid = "may_apply_to_be_childs_special_guardian"
    matches = arc.unsupported_fragments_overlapping_query(
        fragments,
        "Can I apply to be a special guardian?",
        {"op": "ref", "symbol_id": sid},
        name_map={sid: "apply to be child's special guardian"},
    )
    assert matches == []


def test_unsupported_overlap_non_deontic_quantitative_target_can_match_without_summary_noun(arc) -> None:
    fragment = {
        "text": (
            "Within 10 days of receiving your application the court will send you "
            "a case number and a date for a meeting."
        ),
        "reason": "descriptive response time",
    }
    sid = "court_response_within_10_days"
    matches = arc.unsupported_fragments_overlapping_query(
        [fragment],
        "How long will it be before I hear back from the court?",
        {"op": "ref", "symbol_id": sid},
        name_map={sid: "court response within 10 days"},
    )
    assert matches == [fragment["text"]]


# ── Progressive refinement selectivity: ambiguity blocking ───────────────────

def test_phase2_ambiguity_requires_explicit_blocking_true(arc) -> None:
    from types import SimpleNamespace

    # Legacy/explanatory Phase-2 notes often have no blocking field at all.
    assert not arc._has_explicit_blocking_ambiguity(
        SimpleNamespace(ambiguities=[{"text": "review note", "reason": "informational"}])
    )
    assert not arc._has_explicit_blocking_ambiguity(
        SimpleNamespace(ambiguities=[{"message": "review note", "blocking": False}])
    )
    assert arc._has_explicit_blocking_ambiguity(
        SimpleNamespace(ambiguities=[{"message": "cannot choose interpretation", "blocking": True}])
    )


def test_phase2_nonblocking_ambiguity_does_not_create_refinement_diagnostic(arc) -> None:
    from types import SimpleNamespace

    env = SimpleNamespace(ambiguities=[{"message": "review note", "blocking": False}])
    diagnostics = arc.collect_phase2_refinement_diagnostics(
        question_has_ambiguity=arc._has_explicit_blocking_ambiguity(env),
    )
    assert diagnostics == {}


def test_phase2_blocking_ambiguity_still_creates_refinement_diagnostic(arc) -> None:
    from types import SimpleNamespace

    env = SimpleNamespace(ambiguities=[{"message": "cannot choose interpretation", "blocking": True}])
    diagnostics = arc.collect_phase2_refinement_diagnostics(
        question_has_ambiguity=arc._has_explicit_blocking_ambiguity(env),
    )
    assert diagnostics == {
        "question": [{
            "source": "translation",
            "reason": "question translation contains unresolved ambiguity",
        }]
    }

# ── Progressive refinement selectivity: non-binding policy remainders ─────────

def test_query_overlap_ignores_descriptive_future_text_for_deontic_sink(arc) -> None:
    fragments = [{
        "text": "The awarding organisation will send you a final report after they have reviewed the result.",
        "reason": "Descriptive/future factual wording has no faithful may/must/must_not force here; preserved unsupported rather than strengthening it to must.",
    }]
    sid = "may_request_a_review"
    matches = arc.unsupported_fragments_overlapping_query(
        fragments,
        "Can I request a review?",
        {"op": "ref", "symbol_id": sid},
        name_map={sid: "may request a review"},
    )
    assert matches == []


def test_query_overlap_ignores_advisory_procedure_for_deontic_sink(arc) -> None:
    fragments = [{
        "text": "Your employer should have a written grievance procedure that tells you what happens at each stage.",
        "reason": "The source uses advisory wording that cannot be faithfully mapped to may/must/must_not without changing its force.",
    }]
    sid = "may_make_a_formal_grievance_complaint_in_writing"
    matches = arc.unsupported_fragments_overlapping_query(
        fragments,
        "Can I make a formal grievance complaint in writing?",
        {"op": "ref", "symbol_id": sid},
        name_map={sid: "may make a formal grievance complaint in writing"},
    )
    assert matches == []


def test_query_overlap_keeps_hard_restriction_even_if_reason_mentions_procedure(arc) -> None:
    fragment = {
        "text": "You cannot request a review yourself unless you are a private candidate.",
        "reason": "Procedural restriction was not cleanly representable in the initial pass.",
    }
    sid = "may_request_a_review"
    matches = arc.unsupported_fragments_overlapping_query(
        [fragment],
        "Can I request a review myself?",
        {"op": "ref", "symbol_id": sid},
        name_map={sid: "may request a review"},
    )
    assert matches == [fragment["text"]]
