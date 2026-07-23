# Checkpoint 0.11.1 report — live LLM API-key integration

## Scope

This checkpoint connects PolicyProof's existing `StructuredOutputProvider` boundary to an optional OpenAI-compatible API-key transport adapted from the supplied ScheduleProof LLM terminal module.

## Implemented

- Explicit opt-in configuration through `POLICYPROOF_LLM_PROVIDER=openai`.
- Server-environment API-key handling through Pydantic `SecretStr`.
- Responses typed-parsing mode and JSON-schema Chat Completions compatibility mode.
- Optional compatible-gateway base URL and API-key header.
- Bounded one- or two-attempt retry policy.
- Stable provider failure categories without provider exception or credential disclosure.
- Provider/model/response/request/usage/latency metadata.
- Exact prompt, payload, schema, model, and token-limit cache keys with TTL/LRU bounds.
- Live claim-translation API and CLI.
- Live redundant translation followed by solver-backed ensemble-verification API and CLI.
- Live source-bound policy-unit formalization API.
- Status endpoint that never exposes credentials.
- Docker and environment configuration.
- MIT attribution for the supplied ScheduleProof module.

## Trust boundary

- An API key is never accepted in an HTTP request body.
- Merely setting `OPENAI_API_KEY` does not enable outbound calls.
- LLM output is parsed into closed Pydantic schemas and passes deterministic PolicyProof intake.
- Claim translations bind to an exact policy-model ID and semantic hash.
- Translator identities are checked against the requested independent translator slots.
- Policy-unit proposals bind to an exact document, requested source spans, and optional base policy.
- Provider failure does not activate a rule, publish a policy, or mutate trusted policy state.
- Z3 and the independent evaluator remain the logical authority.

## Added deterministic tests

Eleven repository tests cover:

- explicit provider opt-in and secret redaction;
- typed Responses construction and metadata;
- Chat Completions schema transport and Pydantic parsing;
- bounded transient retry;
- permanent authentication failure without retry;
- exact semantic caching and schema revalidation;
- injected-client provider construction;
- live translation and ensemble API wiring with fixture providers;
- translator-identity mismatch rejection;
- sanitized provider failures;
- source-bound live policy-unit formalization.

## Validation performed in this build workspace

- Seven provider/configuration/cache tests passed with fake SDK clients.
- Python bytecode compilation passed for `backend/` and `tests/`.
- API-key-header validation and secret-redaction smoke checks passed.
- The generated checkpoint archive was cleanly extracted and the provider smoke checks were rerun.

The full PolicyProof suite was not rerun in this workspace because its solver and development dependencies could not be installed from the unavailable package index. Checkpoint 0.11.0's previously recorded 210-test, Ruff, and mypy results remain historical evidence for the unchanged kernel; they are not claimed as a rerun for 0.11.1.

## Live-service evidence status

No external API key was supplied and no outbound model call was made. This checkpoint establishes the integration boundary and deterministic fake-client/fixture-provider behavior. It does not establish external account availability, current model availability, provider latency, cost, or translation quality.
