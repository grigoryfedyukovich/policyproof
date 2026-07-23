# Live LLM API integration

Live structured-output calls are optional and disabled by default. Both an explicit provider opt-in and a server-side API key are required:

```bash
export POLICYPROOF_LLM_PROVIDER=openai
export OPENAI_API_KEY='secret-manager-injected-key'
export OPENAI_MODEL='gpt-5.6'
```

Install the optional client dependency with `python -m pip install -e '.[llm]'` and inspect configuration with `policyproof llm-status`.

The API key is read from the process environment and is not accepted in request bodies. Live outputs remain proposals: claim translations pass typed deterministic intake before solver verification, and policy-unit proposals are diagnosed before any persistence or publication action.

## Transport modes

`POLICYPROOF_LLM_API_MODE=responses` uses typed Responses parsing. `chat_completions` uses a strict JSON-schema response format for compatible gateways. `OPENAI_BASE_URL` selects a compatible endpoint, and `POLICYPROOF_LLM_API_KEY_HEADER` optionally mirrors the API key into a gateway-specific header.

Provider calls use bounded exponential retries for transient transport, throttling, and server failures. Configure them with:

```text
POLICYPROOF_LLM_MAX_ATTEMPTS=3
POLICYPROOF_LLM_RETRY_BASE_SECONDS=0.25
```

Failures crossing the API boundary expose stable sanitized categories rather than raw SDK or upstream response text.

## Semantic cache

Successful structured responses may be retained in a process-local TTL/LRU cache. The key includes the model, transport mode, reasoning setting, schema, system prompt, exact canonical payload, and output-token bound. Cached JSON is revalidated against the requested Pydantic schema before reuse.

```text
POLICYPROOF_LLM_CACHE_ENABLED=true
POLICYPROOF_LLM_CACHE_TTL_SECONDS=900
POLICYPROOF_LLM_CACHE_MAX_ENTRIES=256
```

## Routes

- `GET /api/llm/status`
- `POST /api/translations/live`
- `POST /api/verifications/ensemble-live`
- `POST /api/policy-units/formalize-live`

No live provider is used when `POLICYPROOF_LLM_PROVIDER` is unset.
