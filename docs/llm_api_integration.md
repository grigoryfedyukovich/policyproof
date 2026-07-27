# Live LLM API integration

PolicyProof can call an OpenAI-compatible structured-output endpoint for three trust-bounded operations:

- natural-language claim translation;
- redundant translation followed by solver-backed ensemble verification;
- source-bound policy-unit formalization.

The integration adapts the transport, retry, metadata, cache, and compatible-gateway patterns from the supplied ScheduleProof LLM terminal module. PolicyProof retains its own closed schemas, semantic-hash bindings, source provenance, deterministic intake, and solver authority.

## Install

```bash
python -m pip install -e '.[llm]'
```

For development and all optional checks:

```bash
python -m pip install -e '.[dev,operations,llm]'
```

## Configure

Live calls are opt-in. An API key alone does not enable outbound requests.

```bash
export POLICYPROOF_LLM_PROVIDER=openai
export OPENAI_API_KEY='...'
export OPENAI_MODEL='gpt-5.6'
```

Optional settings:

```bash
export OPENAI_API_MODE=responses          # responses or chat_completions
export OPENAI_TIMEOUT_SECONDS=12
export OPENAI_MAX_ATTEMPTS=2              # 1 or 2
export OPENAI_REASONING_EFFORT=low
export POLICYPROOF_LLM_CACHE_ENABLED=true
export POLICYPROOF_LLM_CACHE_MAX_ENTRIES=512
export POLICYPROOF_LLM_CACHE_TTL_SECONDS=86400
```

Compatible gateways can additionally use:

```bash
export OPENAI_BASE_URL='https://gateway.example.com/v1'
export OPENAI_API_KEY_HEADER='api-key'
```

Store keys in an environment injector or secret manager. Do not place them in policy documents, request bodies, source control, logs, or verification bundles.

PolicyProof auto-loads a local `.env` file from the current working directory when the CLI or app starts, so you can keep these values out of your shell profile. Restart the process after editing the file.

## Status

```bash
policyproof llm-status
```

Or:

```bash
curl http://localhost:8000/api/llm/status \
  -H "Authorization: Bearer $POLICYPROOF_TOKEN"
```

The status response reports provider, model, API mode, cache state, and credential source. It never returns the key.

## Terminal translation

Provide a JSON-serialized `PolicyModule` and a natural-language statement:

```bash
policyproof llm-translate ./policy.json \
  'A low-season budget of 40 is sufficient.' \
  --translator-count 3
```

Every output is:

1. parsed into `TranslationEnvelope`;
2. bound to the exact policy model ID and semantic hash;
3. typechecked against the policy vocabulary;
4. canonicalized before being returned.

## Terminal ensemble verification

```bash
policyproof llm-verify ./policy.json \
  'A low-season budget of 40 is sufficient.' \
  --translator-count 3 \
  --required-agreement 2
```

The LLM supplies typed claim proposals. Z3 and the independent evaluator remain responsible for the verification finding.

## API routes

### Translate

```text
POST /api/translations/live
```

Body:

```json
{
  "policy_model": {"module_id": "..."},
  "text": "A low-season budget of 40 is sufficient.",
  "translator_ids": ["translator_a", "translator_b", "translator_c"]
}
```

### Translate and verify

```text
POST /api/verifications/ensemble-live
```

The body extends the translation request with agreement and solver settings. The response contains provider metadata, validated translations, and the deterministic ensemble-verification result.

### Formalize a policy unit

```text
POST /api/policy-units/formalize-live
```

The document must already be stored. The request supplies exact span IDs. Returned declarations and rules are checked for:

- document and span binding;
- exact source ranges;
- base-module identity and semantic hash;
- closed-schema conformance;
- PolicyDSL type correctness.

The proposal is not published automatically.

## Failure behavior

PolicyProof does not silently replace a failed live call with an offline interpretation.

Provider failures return a stable category:

```text
authentication
rate_limit
gateway_request
invalid_model_response
model_unavailable
```

A failed call does not modify policy state. Provider output that fails deterministic intake receives a 422 response and is not passed to the solver.

## Cache semantics

The in-memory cache key binds:

- provider and model;
- full system prompt;
- exact payload;
- Pydantic JSON Schema;
- output-token limit.

Cache entries are TTL- and LRU-bounded. Cache hits still reconstruct and validate the Pydantic response. The cache is process-local and is not an empirical-results store.

## Data-governance note

A live request sends the supplied natural-language text and the relevant PolicyProof vocabulary or source spans to the configured endpoint. Deployments handling confidential material must use an approved endpoint, retention policy, and secret-management process.

## Validation boundary

The checkpoint tests use injected fake SDK clients and fixture providers. They establish transport construction, retry behavior, schema validation, caching, API routing, and deterministic intake. They do not establish that any external account, key, model, or gateway is currently available.
