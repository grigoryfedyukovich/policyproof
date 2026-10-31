"""Raw LLM call machinery: token accounting, JSON salvage, retries, ``_raw_call``."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from . import bench_errors, console, leakguard, phase_fills, state, workfiles

# A single call slower than this gets a visible ⚠ marker next to its
# elapsed-time field, so an anomaly is scannable without doing arithmetic
# on timestamps. Not a timeout — purely a display threshold. Chosen well
# above normal local-model latency (single-digit seconds even for the
# longest rendered prompts) so it only fires on genuine outliers.
_SLOW_CALL_WARN_SECONDS = 30.0


def _estimate_tokens_from_text(text: str) -> int:
    """Rough token count when the provider does not report usage.

    ~4 characters per token is a common rule of thumb for English + JSON
    mixed prompts. Intentionally coarse — good enough for aggregate cost
    visibility, not for billing.
    """
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _extract_token_usage(
    *,
    response: Any,
    prompt_text: str,
    completion_text: str,
    replayed: bool,
) -> dict[str, int | bool]:
    """Pull prompt/completion/total tokens from a chat completion response.

    Handles OpenAI-compatible ``response.usage`` objects (attribute or dict)
    and Ollama-style fields when present. Falls back to character-based
    estimates when usage is missing (replay, some local servers).
    """
    prompt_t: int | None = None
    completion_t: int | None = None
    total_t: int | None = None

    usage = None if response is None else getattr(response, "usage", None)
    if usage is not None:
        if isinstance(usage, dict):
            prompt_t = usage.get("prompt_tokens") or usage.get("input_tokens")
            completion_t = usage.get("completion_tokens") or usage.get("output_tokens")
            total_t = usage.get("total_tokens")
        else:
            prompt_t = getattr(usage, "prompt_tokens", None) or getattr(usage, "input_tokens", None)
            completion_t = getattr(usage, "completion_tokens", None) or getattr(usage, "output_tokens", None)
            total_t = getattr(usage, "total_tokens", None)

    # Some local servers put token counts on the response root (e.g. Ollama).
    if response is not None and prompt_t is None:
        prompt_t = getattr(response, "prompt_eval_count", None)
        if completion_t is None:
            completion_t = getattr(response, "eval_count", None)

    estimated = False
    if prompt_t is None:
        prompt_t = _estimate_tokens_from_text(prompt_text)
        estimated = True
    if completion_t is None:
        completion_t = _estimate_tokens_from_text(completion_text)
        estimated = True
    if total_t is None:
        total_t = int(prompt_t) + int(completion_t)

    return {
        "prompt_tokens": int(prompt_t),
        "completion_tokens": int(completion_t),
        "total_tokens": int(total_t),
        "estimated": bool(estimated or replayed),
    }


# Matches a response that's ENTIRELY wrapped in a single ``` / ```json
# fence (leading/trailing whitespace tolerated) -- e.g. a local model that
# ignores "no markdown" and answers with:
#   ```json
#   {"atoms": [...]}
#   ```
_MARKDOWN_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?```\s*$", re.DOTALL)


def _strip_markdown_fence(content: str) -> str:
    """Strip a wrapping ``` / ```json code fence some models add despite
    every system prompt in this file ending with "no prose, no markdown".

    Deliberately narrow: only strips a fence that wraps the WHOLE response.
    Does not try to extract JSON embedded in surrounding prose -- that's a
    much less certain transformation (which sentence is the "real" answer
    when there's prose before *and* after the fence?) and is better left to
    the repair pass, which gets to see the model's actual words and decide.
    A response with no fence is returned unchanged.
    """
    if not isinstance(content, str):
        return content
    match = _MARKDOWN_FENCE_RE.match(content)
    return match.group(1).strip() if match else content


def _is_gemma_model(model: str) -> bool:
    """True for Gemma 4 / Gemma 12B-class Ollama tags (gemma4:12b, gemma4:e4b, …).

    Confirmed live on a 285-item car_monolithic run (gemma4:12b via Ollama):
    every Phase-1 AtomListEnvelope call failed schema validation, most with
    empty message.content while still burning ~4096 completion tokens. Gemma 4
    is a thinking model on recent Ollama builds; thinking consumes num_predict
    and the OpenAI-compat client only surfaces message.content. Pairing that
    with native json_schema constrained decoding made it worse (empty JSON,
    or think=false causing format to be ignored -- ollama/ollama#15260).
    """
    return "gemma" in (model or "").casefold()


def _ollama_num_predict(model: str) -> int:
    """Output-token cap for one Ollama call.

    Honors OLLAMA_NUM_PREDICT when set. Gemma 4 thinking + CAR atom lists
    routinely exhaust the 4096 default before any JSON lands in content, so
    Gemma gets a higher floor unless the env already asked for more.
    """
    from app.llm.config import DEFAULT_OLLAMA_NUM_PREDICT  # noqa: PLC0415

    raw = os.getenv("OLLAMA_NUM_PREDICT")
    if raw and raw.strip():
        try:
            cap = int(raw.strip())
        except ValueError:
            cap = DEFAULT_OLLAMA_NUM_PREDICT
    else:
        cap = DEFAULT_OLLAMA_NUM_PREDICT
    if _is_gemma_model(model):
        return max(cap, 16384)
    return cap


def _ollama_think_flag(model: str) -> bool | None:
    """Value for Ollama's native ``think`` field, or None to omit it.

    Gemma 4 defaults to thinking ON. Leaving it on emptied content in the
    Sep22 local run. Sending think=false *together with* json_schema/format
    is a known Gemma 4 bug (format silently ignored). Callers that need
    JSON should therefore send think=false AND json_object, not json_schema.
    """
    if _is_gemma_model(model):
        return False
    return None


_GEMMA_JSON_ONLY_SUFFIX = """
LOCAL MODEL CONTRACT (Gemma / Ollama):
Reply with ONE JSON object and nothing else. First character must be '{'.
No markdown, no headings, no 'Based on the text', no thinking preamble.
For CAR extraction the object MUST be {"atoms":[...]} where each atom is
{"kind":"mixed"|"condition"|"action"|"procedure",
 "condition": null or {"label":"<2-8 words>","polarity":"positive"|"negative"},
 "action": null or {"label":"<2-8 words>","modality":"may"|"must"|"must_not"},
 "relation": null or "enables"|"necessary"|"prohibits"|"obligation"|"exception"|"alternative",
 "unsupported": null}.
""".strip()


def _chat_message_text(response: Any) -> str:
    """Final assistant text from an OpenAI-compat chat completion.

    Prefers message.content. When that is empty (Gemma 4 thinking models on
    Ollama: tokens land in message.thinking / model_extra instead), fall
    back to the thinking/reasoning field so the rest of the pipeline still
    sees *something* to coerce or repair instead of EOF-on-empty-string.
    """
    if response is None:
        return ""
    try:
        msg = response.choices[0].message
    except (AttributeError, IndexError, TypeError):
        return ""
    content = getattr(msg, "content", None)
    if isinstance(content, str) and content.strip():
        return content
    for attr in ("thinking", "reasoning"):
        extra = getattr(msg, attr, None)
        if isinstance(extra, str) and extra.strip():
            return extra
    extra_map = getattr(msg, "model_extra", None)
    if isinstance(extra_map, dict):
        for key in ("thinking", "reasoning", "reasoning_content"):
            val = extra_map.get(key)
            if isinstance(val, str) and val.strip():
                return val
    return content if isinstance(content, str) else ""


def _extract_json_value(content: str) -> Any | None:
    """Best-effort JSON value from a local-model completion.

    Gemma 12B often wraps a JSON object in markdown, a '{thought}{...}'
    preamble, or trailing prose. Strict json.loads of the whole string
    then fails even when a usable object is sitting in the middle.
    Returns None when nothing parseable is found -- callers still fail
    schema validation rather than inventing an empty envelope.
    """
    if not isinstance(content, str) or not content.strip():
        return None
    text = _strip_markdown_fence(content).strip()
    text = re.sub(r"^\{thought\}[^{}\[\]]*", "", text, count=1, flags=re.IGNORECASE)
    text = re.sub(r"</?think>", "", text, flags=re.IGNORECASE)
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for idx, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            value, _end = decoder.raw_decode(text[idx:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, (dict, list)):
            return value
    return None


def _atom_from_loose_phrase(text: Any) -> dict[str, Any] | None:
    """One Gemma-style English phrase → a minimal AtomEnvelope-shaped dict."""
    if not isinstance(text, str):
        return None
    label = " ".join(text.split())
    if not label:
        return None
    label = label[:200]
    low = label.casefold()
    if low.startswith(("if ", "when ", "unless ", "provided ", "except ")):
        return {
            "kind": "condition",
            "condition": {"label": label, "polarity": "negative" if low.startswith("unless ") else "positive"},
            "action": None,
            "relation": None,
            "unsupported": None,
        }
    if re.search(r"\b(must not|may not|cannot|can't)\b", low) or low.startswith("do not "):
        modality = "must_not"
    elif re.search(r"\bmust\b", low):
        modality = "must"
    else:
        modality = "may"
    return {
        "kind": "action",
        "condition": None,
        "action": {"label": label, "modality": modality},
        "relation": None,
        "unsupported": None,
    }


def _coerce_gemma_condition_action_lists(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Gemma 12B's observed CAR failure shape: a JSON object with parallel
    English lists ``conditions`` / ``actions`` instead of ``{"atoms": [...]}``.

    Confirmed live (sep22 gemma4:12b car_monolithic): pydantic extra_forbid
    rejected the whole envelope. Each phrase becomes its own atom -- lists
    are NOT zip-paired, because an off-by-one pairing would compile
    unconditional or crossed implications.
    """
    if not isinstance(raw, dict) or "atoms" in raw:
        return None
    phrases: list[Any] = []
    for key in ("conditions", "actions", "clauses", "rules"):
        val = raw.get(key)
        if isinstance(val, list):
            phrases.extend(val)
    if not phrases:
        return None
    atoms = [atom for atom in (_atom_from_loose_phrase(p) for p in phrases) if atom]
    return {"atoms": atoms} if atoms else None


def _is_transient_error(error: BaseException) -> bool:
    """True for network-level failures worth retrying with a fresh
    attempt -- timeouts, dropped connections, DNS hiccups -- as opposed to
    schema/validation errors (never transient: retrying the exact same
    malformed prompt won't fix a shape mistake, that's what coercion/repair
    are for) or programming errors.

    Checked first, ahead of every provider-SDK-specific check below:
    app.llm.provider.ProviderCallError's own `retryable` flag. Confirmed
    live: gemini_provider.py's generate_structured() runs its own internal
    retry loop against the raw google-genai SDK exception, and only wraps
    the failure as ProviderCallError(reason=..., retryable=_is_transient(
    last_error)) once THAT budget is exhausted -- retryable=True there
    means the underlying failure (e.g. a sustained 429 RESOURCE_EXHAUSTED)
    still looked transient even after the provider's own attempts, not
    that it looked transient on the first try. ProviderCallError carries
    no status_code and isn't a TimeoutError/ConnectionError/OSError
    subclass, so without this check it matched none of the checks below
    and _raw_call's retry loop treated a flagged-retryable rate limit as
    an immediate, unretried crash -- worse than a bare timeout, which at
    least the openai-specific check further down did catch. Retrying here
    on top of the provider's own already-exhausted retry loop is
    deliberate, not redundant: this is a second, independent attempt
    budget at the orchestration layer for a failure that outlasted the
    provider's, which is exactly the situation (a sustained rate limit)
    where a longer overall backoff has the best chance of succeeding.
    Duck-typed on the `retryable` attribute rather than an isinstance
    check against an imported ProviderCallError, consistent with this
    function's existing status_code duck-typing below and so this file
    doesn't need a hard import of app.llm.provider just to check it.

    Mirrors app.llm.openai_provider._is_transient's intent, with the SAME
    fix applied: the openai SDK's own APITimeoutError/APIConnectionError
    are NOT subclasses of the builtin TimeoutError/ConnectionError/OSError,
    so an isinstance check against just the builtins misses them -- a
    plain httpx.ReadTimeout surfaces through the SDK as
    openai.APITimeoutError with no status_code at all, so without this
    check a long-running batch had no retry of ANY kind for exactly the
    error this was built to catch.
    """
    retryable = getattr(error, "retryable", None)
    if isinstance(retryable, bool):
        return retryable
    status = getattr(error, "status_code", None)
    if isinstance(status, int) and (status in {408, 409, 429} or status >= 500):
        return True
    if isinstance(error, (TimeoutError, ConnectionError, OSError)):
        return True
    try:
        import openai  # noqa: PLC0415
    except ImportError:
        return False
    # APIConnectionError/APITimeoutError are the only openai exception
    # types that carry no HTTP status at all (the request never got a
    # response to inspect above), so they need their own isinstance check.
    # Deliberately NOT openai.APIStatusError here: that's the base class
    # of every status-carrying openai exception, including BadRequestError
    # (400) and AuthenticationError (401) -- neither is transient, and
    # including it meant a permanently-broken request (malformed schema,
    # bad API key) got retried max_attempts times before failing instead
    # of failing fast. RateLimitError(429)/InternalServerError(5xx) are
    # already covered by the status_code check above; listing them again
    # here would be harmless but redundant.
    return isinstance(error, (openai.APIConnectionError, openai.APITimeoutError))


# Extended attempt budget used ONLY for a reason="rate_limit" failure inside
# _raw_call's retry loop, not the default max_attempts (3) every other
# transient error still gets. Paired with that loop's 5.0*2^(attempt-1),
# capped-at-60s backoff: 5+10+20+40+60 = 135s of total wait across the 6
# attempts, enough to span a typical ~60s per-minute quota reset with room
# to spare, rather than the ~6s (2s+4s) the default budget gives before
# giving up. See _raw_call's except block for why only this reason gets it.
_RATE_LIMIT_MAX_ATTEMPTS = 6


def _raw_call(
    client: Any,
    *,
    model: str,
    system_prompt: str,
    user_payload: dict[str, Any],
    timeout: float,
    trace_label: str,
    run_dir: Path | None,
    call_counter: list[int],
    replay_dir: Path | None = None,
    work_dir: Path | None = None,
    response_schema: type | None = None,
    max_attempts: int = 3,
    sleep: Any = time.sleep,
) -> str:
    """Provider-neutral LLM call; returns response content string.

    Sends a SINGLE user message: instructions (system_prompt) followed by
    'INPUT:' and the JSON payload.

    When ``response_schema`` is provided and the client supports
    ``generate_structured`` (Gemini), the request is schema-constrained at
    the provider. OpenAI-compatible clients keep JSON-object mode; schema is
    still enforced post-hoc by the caller.

    When replay_dir is given, no network call is made.

    When work_dir is given (staged offline mode), each phase loads a filled
    response from work_dir if present; otherwise writes a prompt pack and
    raises EmitPending so a frontier model can fill the file offline.

    Every payload is checked by ``assert_no_benchmark_leak`` before it is
    sent (or, in replay mode, before the recorded response is read) — this
    is the single choke point every formalize/scenario/question/repair hop
    passes through, so it is the one place a held-out gold field or gold
    string can be caught regardless of which phase or mode triggered the
    call.

    A network-level failure (timeout, dropped connection -- see
    _is_transient_error) gets up to ``max_attempts`` tries with a short
    backoff between them before propagating -- except a failure flagged
    reason="rate_limit" (see app.llm.provider.ProviderCallError), which
    gets a longer, separately-extended budget (_RATE_LIMIT_MAX_ATTEMPTS)
    and backoff ceiling instead, since that failure mode reliably clears
    if you wait long enough rather than possibly reflecting a genuinely
    broken environment. A schema/validation error from the response
    itself is never retried here (retrying the exact same prompt against
    the exact same model wouldn't fix a shape mistake -- that's what the
    coercion/repair layers built on top of this function are for). replay
    mode never retries, since there's no network call to fail.
    """
    call_counter[0] += 1
    n = call_counter[0]
    # trace_label ends up in trace file/directory names (see the trace_dir
    # writes further down and in main()) -- sanitize it to a safe filename
    # character set before it's used anywhere, rather than trusting it to
    # already be filesystem-safe.
    trace_label = re.sub(r"[^A-Za-z0-9._-]+", "_", trace_label)[:120]
    leakguard.assert_no_benchmark_leak(user_payload, trace_label=trace_label)
    user_json = json.dumps(user_payload, ensure_ascii=False)

    # Combine instructions and payload into one user message —
    # identical to what you would paste into a fresh model manually.
    combined = f"{system_prompt}\n\nINPUT:\n{user_json}"

    api_schema = response_schema
    if hasattr(client, "generate_structured") and response_schema is not None:
        try:
            from app.llm.gemini_provider import gemini_api_schema as _gemini_api_schema
            api_schema = _gemini_api_schema(response_schema)
        except Exception:
            api_schema = None

    schema_name = getattr(api_schema, "__name__", None) if api_schema else None
    mode_label = (
        f"schema-constrained ({schema_name})"
        if api_schema is not None
        else "json-object"
    )

    # ── print request ──────────────────────────────────────────────────────
    console.subheader(f"LLM request #{n} — {trace_label} ({mode_label})")
    console.field("Model",   f"{model}  [REPLAYED]" if replay_dir is not None else model)
    console.field("Message", f"{len(combined)} chars (instructions + INPUT combined)")
    if schema_name:
        console.field("Schema", schema_name)
    print()
    print("  ── message (exact) ──")
    console.wrap_print(system_prompt, width=76)
    print()
    print("  INPUT:")
    for line in user_json.splitlines():
        print(f"  {line}")

    if run_dir is not None:
        (run_dir / f"{n:02d}-{trace_label}-request.json").write_text(
            json.dumps(
                {
                    "call": n,
                    "phase": trace_label,
                    "model": model,
                    "combined_message": combined,
                    "user_payload": user_payload,
                    "response_schema": schema_name,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    # ── call (or replay) ─────────────────────────────────────────────────────
    call_start = time.monotonic()
    response = None
    if work_dir is None:
        work_dir = state._WORK_DIR
    response = None  # may stay None in work-dir / pure-replay paths
    if work_dir is not None:
        content = workfiles._try_load_work_response(work_dir, trace_label)
        if content is None:
            label_l = (trace_label or "").lower()
            is_audit = "semantic_audit" in label_l or label_l.endswith("_audit")
            is_repair = "repair" in label_l
            if is_audit:
                raise bench_errors.OfflineSecondarySkip(
                    f"offline: skipping LLM {trace_label} "
                    "(deterministic audit still runs; llm_audit=skipped)"
                )
            if state._CONSUME_BUNDLE_MODE:
                if is_repair:
                    raise bench_errors.OfflineSecondarySkip(
                        f"consume-bundle: no repair hop for {trace_label}"
                    )
                raise bench_errors.BenchConfigError(
                    f"consume-bundle missing filled {trace_label}.json under {work_dir}. "
                    "Fill that phase (isolated session) or run --advance-bundle first."
                )
            resp_path = workfiles._write_emit_pack(
                work_dir,
                call_n=n,
                trace_label=trace_label,
                model=model,
                system_prompt=system_prompt,
                user_payload=user_payload if isinstance(user_payload, dict) else {},
                combined=combined,
                schema_name=schema_name,
            )
            raise bench_errors.EmitPending(
                f"EMIT: wrote prompt pack for phase '{trace_label}'.\n"
                f"  prompt:   {workfiles._work_prompt_path(work_dir, trace_label)}\n"
                f"  fill:     {resp_path}\n"
                f"  then re-run the same command with --work-dir {work_dir}"
            )
        else:
            if state._CONSUME_BUNDLE_MODE and trace_label in {"scenario", "question"}:
                content = phase_fills._assert_phase2_fill_compatible(
                    Path(work_dir),
                    phase=trace_label,
                    current_payload=user_payload,
                    response_content=content,
                )
            console.field("Model", f"{model}  [WORK-DIR]")
    elif replay_dir is not None:
        content = workfiles._load_replay_response(replay_dir, trace_label)
    else:
        content = None
        attempt = 1
        # Extended dynamically, not a fixed loop bound, so a rate-limited
        # call gets more room than a call failing for some other transient
        # reason -- see the except block below for why.
        effective_max_attempts = max_attempts
        while attempt <= effective_max_attempts:
            try:
                if hasattr(client, "generate_structured"):
                    # Gemini (and any future native structured client): schema at the API.
                    response = client.generate_structured(
                        model=model,
                        contents=combined,
                        schema=api_schema,
                        timeout=timeout,
                    )
                    content = response.choices[0].message.content or ""
                else:
                    # OpenAI-compatible path (OpenAI cloud / Ollama).
                    is_ollama = state._LLM_PROVIDER_NAME == "ollama"
                    response_format: dict[str, Any] = {"type": "json_object"}
                    create_kwargs: dict[str, Any] = {
                        "model": model,
                        "messages": [{"role": "user", "content": combined}],
                        "timeout": timeout,
                    }
                    if is_ollama:
                        # See app.llm.ollama_provider (schema_has_recursive_defs /
                        # ollama_response_format / OllamaStructuredProvider) for the
                        # full rationale -- this mirrors the production provider's
                        # call shaping exactly, since _raw_call talks to the raw
                        # openai.OpenAI client directly and never goes through
                        # OllamaStructuredProvider itself.
                        from app.llm.config import (  # noqa: PLC0415
                            DEFAULT_OLLAMA_TEMPERATURE,
                            DEFAULT_OLLAMA_TOP_P,
                        )
                        from app.llm.ollama_provider import ollama_response_format  # noqa: PLC0415
                        from app.llm.openai_provider import (  # noqa: PLC0415
                            _is_gateway_request_error,
                        )

                        num_predict = _ollama_num_predict(model)
                        # Gemma 4: native json_schema + default thinking emptied
                        # content for a full 285-item run. Use json_object and
                        # think=false instead; schema is still enforced post-hoc.
                        use_native_schema = (
                            response_schema is not None
                            and not _is_gemma_model(model)
                        )
                        if use_native_schema:
                            response_format = ollama_response_format(response_schema)
                        create_kwargs["temperature"] = DEFAULT_OLLAMA_TEMPERATURE
                        create_kwargs["top_p"] = DEFAULT_OLLAMA_TOP_P
                        create_kwargs["max_tokens"] = num_predict
                        extra_body: dict[str, Any] = {
                            "options": {"num_predict": num_predict}
                        }
                        think_flag = _ollama_think_flag(model)
                        if think_flag is not None:
                            extra_body["think"] = think_flag
                        create_kwargs["extra_body"] = extra_body
                        if _is_gemma_model(model) and _GEMMA_JSON_ONLY_SUFFIX not in combined:
                            combined_local = combined + "\n\n" + _GEMMA_JSON_ONLY_SUFFIX
                            create_kwargs["messages"] = [
                                {"role": "user", "content": combined_local}
                            ]
                    create_kwargs["response_format"] = response_format
                    try:
                        response = client.chat.completions.create(**create_kwargs)
                    except Exception as native_format_exc:
                        # Ollama/llama.cpp's grammar
                        # compiler can reject a schema it can't turn into a GBNF
                        # grammar outright -- "400 Failed to initialize samplers:
                        # failed to parse grammar" -- rather than silently
                        # ignoring it the way ollama/ollama#10001 describes for
                        # other builds/schemas. The production provider already
                        # tolerates this (OpenAIAPIKeyStructuredProvider._chat_
                        # generate retries bare on any _is_gateway_request_error);
                        # _raw_call talks to the client directly and had no such
                        # net, so this crashed the whole bench run. Retry ONLY
                        # the one thing that plausibly caused a schema-shaped
                        # 400 -- drop back to unconstrained json_object and keep
                        # everything else (temperature/top_p/max_tokens are not
                        # what a grammar compiler chokes on).
                        if not (
                            is_ollama
                            and response_format.get("type") == "json_schema"
                            and _is_gateway_request_error(native_format_exc)
                        ):
                            raise
                        console.err(
                            "Ollama rejected the native schema-constrained request "
                            f"({native_format_exc}); retrying as json_object …"
                        )
                        create_kwargs["response_format"] = {"type": "json_object"}
                        response = client.chat.completions.create(**create_kwargs)
                    content = _chat_message_text(response)
                    if (
                        is_ollama
                        and not content.strip()
                        and create_kwargs.get("response_format", {}).get("type") == "json_schema"
                    ):
                        # Grammar compiled, HTTP 200, but Gemma 4 spent the
                        # token budget in thinking and left content empty.
                        console.err(
                            "Ollama returned empty content under json_schema; "
                            "retrying as json_object with think=false …"
                        )
                        create_kwargs["response_format"] = {"type": "json_object"}
                        extra_retry = dict(create_kwargs.get("extra_body") or {})
                        extra_retry["think"] = False
                        create_kwargs["extra_body"] = extra_retry
                        response = client.chat.completions.create(**create_kwargs)
                        content = _chat_message_text(response)
                break
            except (MemoryError, RecursionError):
                raise
            except Exception as error:
                if not _is_transient_error(error):
                    raise
                # A sustained provider rate limit can outlive the short retry
                # budget used for generic transient failures. A rate limit is
                # qualitatively different from a
                # generic dropped connection: it reliably clears if you
                # wait long enough, rather than possibly reflecting a
                # genuinely broken environment where more attempts just
                # delay an inevitable failure -- so only this reason gets
                # a larger budget, not every transient error indiscriminately.
                reason = getattr(error, "reason", None)
                if reason == "rate_limit":
                    effective_max_attempts = max(effective_max_attempts, _RATE_LIMIT_MAX_ATTEMPTS)
                    wait_s = min(5.0 * (2 ** (attempt - 1)), 60.0)
                else:
                    wait_s = min(2.0 * (2 ** (attempt - 1)), 30.0)
                if attempt >= effective_max_attempts:
                    raise
                print(
                    f"  ⚠ transient error on attempt {attempt}/{effective_max_attempts} "
                    f"({type(error).__name__}: {error}) -- retrying in {wait_s:.0f}s"
                )
                sleep(wait_s)
                attempt += 1
    content = _strip_markdown_fence(content)
    extracted = _extract_json_value(content)
    if extracted is not None:
        content = json.dumps(extracted, ensure_ascii=False)
    elapsed = time.monotonic() - call_start
    state._LLM_CALL_TIMINGS.append(elapsed)

    # Token accounting: prefer provider usage; fall back to a cheap char-based
    # estimate so replay / usage-less endpoints still yield aggregate stats.
    token_info = _extract_token_usage(
        response=response,
        prompt_text=combined,
        completion_text=content,
        replayed=replay_dir is not None,
    )
    state._LLM_TOKEN_STATS.append(token_info)

    # ── print response ─────────────────────────────────────────────────────
    print()
    elapsed_str = f"{elapsed:.1f}s"
    if elapsed > _SLOW_CALL_WARN_SECONDS:
        elapsed_str += f"  ⚠ SLOW (> {_SLOW_CALL_WARN_SECONDS:.0f}s — no retry/error here;"
        elapsed_str += " likely an external stall, e.g. local model reload/eviction)"
    console.field("Elapsed", elapsed_str)
    tok_src = "est." if token_info.get("estimated") else "api"
    console.field(
        "Tokens",
        f"prompt={token_info['prompt_tokens']}  "
        f"completion={token_info['completion_tokens']}  "
        f"total={token_info['total_tokens']}  ({tok_src})",
    )
    label = f"raw response #{n} — {trace_label}"
    label += " (REPLAYED, before parsing)" if replay_dir is not None else " (exact, before parsing)"
    print(f"  ── {label} ──")
    try:
        pretty = json.dumps(json.loads(content), indent=2, ensure_ascii=False)
    except json.JSONDecodeError:
        pretty = content
    for line in pretty.splitlines():
        print(f"  {line}")
    print()

    if run_dir is not None:
        (run_dir / f"{n:02d}-{trace_label}-response.json").write_text(
            json.dumps({"call": n, "phase": trace_label,
                        "response_id": None if replay_dir is not None else getattr(response, "id", None),
                        "raw_content": content, "replayed": replay_dir is not None,
                        "elapsed_seconds": round(elapsed, 3),
                        "tokens": token_info},
                       indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    return content
