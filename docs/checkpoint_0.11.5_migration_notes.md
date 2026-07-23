# Checkpoint 0.11.5 migration notes — reconciling a diverged snapshot

## Scope

This records the merge of a separately-supplied `v0.11.5` repository snapshot into
`main` (previously at `0.11.4`). It exists because the two snapshots were not a
clean linear history: `main` and the supplied `v0.11.5` snapshot had independently
re-implemented checkpoint `0.11.1` (live LLM API integration) with different
designs before `v0.11.5` was cut. Everything else in `v0.11.5` was a clean
additive delta over `main`.

## Migrated as-is (clean additive delta, matches the `0.11.5` changelog entry)

- `backend/app/evaluation/corpus.py`, `backend/app/evaluation/governance.py`,
  `backend/app/skill_verification/corpus.py` — manifest-declared path sandboxing
  against absolute paths, `..` traversal, and symlink escapes; per-file JSONL
  record-count verification; strengthened Skill Verification referential
  integrity (translator-identity binding, trace/package/rule cross-checks).
- Three new Phase-4 test files (220 tests): `test_phase4_annotation_certification.py`,
  `test_phase4_corpus_governance.py`, `test_phase4_skill_semantics_integrity.py`.
- Version bumps (`0.11.4` → `0.11.5`) and matching test assertions.
- `CHANGELOG.md`, `README.md`, `docs/index.md`, `docs/implementation_status.md`,
  `docs/test_strategy.md`, `docs/checkpoint_0.11.5_report.md`.

## Reconciled (both branches had diverged, non-trivial implementations)

### LLM provider subsystem — adopted the supplied snapshot's version

`backend/app/llm/config.py`, `provider.py`, `openai_provider.py` were replaced,
and `backend/app/llm/cache.py` was added, from the supplied `v0.11.5` snapshot.
`backend/app/domain/api_models.py`'s `Live*Request` models were also replaced
(this also fixes `LiveEnsembleRequest.translator_ids` defaulting to a single
translator id, which didn't match redundant-ensemble semantics).

Rationale: the supplied snapshot's implementation is a strict capability
superset for this subsystem —

- per-request ID generation, sent as a header and returned in response metadata
  (useful for provider-side support tickets);
- per-call latency tracked in response metadata;
- a client-level request timeout (`OPENAI_TIMEOUT_SECONDS`) — `main` had none;
- the OpenAI SDK's own retry is explicitly disabled (`max_retries=0`) so retries
  only happen once, at the application level — `main` did not set this and could
  double-retry;
- caching is a separate `CachingStructuredOutputProvider` decorator instead of
  being embedded in the provider, so it can wrap any `StructuredOutputProvider`;
- `LLMSettings` validates `api_key_header` against the HTTP header-name grammar,
  requires `base_url` to start with `http(s)://`, requires an API key when the
  provider is enabled, and is frozen with `extra="forbid"`.

Trade-off accepted: `max_attempts` is now capped at 1–2 (was 1–5 in `main`), and
the environment variable names changed — `POLICYPROOF_LLM_API_MODE` →
`OPENAI_API_MODE`, `POLICYPROOF_LLM_API_KEY_HEADER` → `OPENAI_API_KEY_HEADER`,
`POLICYPROOF_LLM_MAX_ATTEMPTS` / `POLICYPROOF_LLM_RETRY_BASE_SECONDS` →
`OPENAI_MAX_ATTEMPTS` / `OPENAI_TIMEOUT_SECONDS`. `deploy/.env.example` and
`deploy/docker-compose.yml` were updated to match. **Any deployment already
setting the old `POLICYPROOF_LLM_*` variable names needs to be updated.**

`backend/app/llm/provider.py` still defines and exports the old
`OpenAIResponsesStructuredProvider` class (kept for backward-compatible
imports), but it is no longer what `create_structured_output_provider_from_env`
constructs at runtime — that now builds an `OpenAIAPIKeyStructuredProvider`,
optionally wrapped in `CachingStructuredOutputProvider`.

`THIRD_PARTY_NOTICES.md` was added because this implementation is adapted from
a third-party (MIT-licensed) module; see that file for the attribution.

`docs/checkpoint_0.11.1_report.md` and `docs/llm_api_integration.md` were
replaced with the supplied snapshot's versions since they document the adopted
implementation.

### `create_app` API-route installation — kept `main`'s version

`main`'s `backend/app/main.py` re-registers each API operation individually
through `application.router.add_api_route(...)` from an immutable snapshot of
route templates (`_install_api_routes` / `_API_ROUTE_TEMPLATES`), with a comment
explaining this avoids relying on cross-FastAPI-version router-inclusion
behavior. The supplied snapshot had simplified this to a plain
`application.include_router(router)`. `main`'s version is strictly more robust
and was kept unchanged, along with its corresponding test in
`tests/test_phase1_middleware_factory.py`
(`test_create_app_uses_immutable_api_route_templates`).

`tests/test_checkpoint_060.py`'s JWT-tamper test was left as `main` had it
(bit-flip on the decoded signature) rather than adopting the supplied
snapshot's string-mutation rewrite — both exercise the same invariant; the
difference is stylistic, not a feature.

## Validation

Full local suite: `906 passed, 4 skipped` (910 total — the supplied snapshot's
909, plus the one route-installation test `main` retained). Ruff and mypy have
a small number of pre-existing findings inherited unchanged from both source
trees (import-sort ordering; three `Literal`-vs-`str` narrowing warnings in
`llm/config.py` from `.casefold()` return types); none are regressions
introduced by this migration.
