# Stage 2 resource lifetime audit

## Finding

No concrete resource-lifetime regression was found in the completed phase extraction. This was a read-only source review and an in-memory probe of the final implementation; no runtime source was changed and no network calls were made.

## Completed provider probes

The actual final `bench.arcbench.cli_setup.configure_provider()` was exercised using the project's real provider factories with injected local clients. Each case returned from the provider-configuration phase and then ran garbage collection.

| Provider | Structured-provider cache | Result after phase return and collection |
| --- | --- | --- |
| OpenAI | Disabled | `ctx.raw_client` retained the same open, usable underlying client; the temporary provider wrapper was collectible. |
| OpenAI | Enabled | The cache/provider wrappers were collectible; `ctx.raw_client` retained the same open, usable underlying client. |
| Ollama | Disabled | `ctx.raw_client` retained the same open, usable underlying client; the temporary provider wrapper was collectible. |
| Ollama | Enabled | The cache/provider wrappers were collectible; `ctx.raw_client` retained the same open, usable underlying client. |
| Gemini | Not used by the raw-client path | `ctx.raw_client` retained the `GeminiRawClient` wrapper, and its `_client` retained the same open, usable underlying client. |

In every case the temporary settings object was collectible after configuration without affecting the retained client or copied model/timeout values. The probes used no tracing output directory and no live credentials.

Runtime inspection across the classes' inheritance chains found no destructor, close, asynchronous-close or context-manager hooks on `OpenAIAPIKeyStructuredProvider`, `OllamaStructuredProvider`, `CachingStructuredOutputProvider`, `GeminiRawClient`, `LLMSettings` or `SmtDumpSession`. Consequently, destruction of the ordinary temporary provider/cache/settings wrappers does not invoke a hook that closes the retained raw client.

`_extract_raw_client()` returns the underlying `target.client` directly, unwrapping the optional cache layer. The actual runner retains that object in the same `RunContext` passed through the remaining phases. The Gemini raw wrapper holds its SDK client strongly in `_client`.

## Solver, dump and context-manager findings

The dump-session probe assigned a real `SmtDumpSession` to `ctx.smt_dump_session`, removed its temporary local reference and ran garbage collection. The same object remained available, and sequential `next_path()` calls advanced its shared counter from `001` to `002`. The session contains a directory path, stem and counter; it does not own a persistent open file.

The final verification and support-check phases pass that same context-held session into primary, confirmatory and applicable follow-up checks. Z3 solver construction and query-local lifetime remain inside the unchanged verifier functions. SMT dump writes still use the unchanged `Path.write_text()` implementation path.

An AST inspection found one context-manager scope in the original `main()`: `RefinementRuntime.emission_guard()`. That complete scope is retained in the extracted `cli_refinement` phase. The sealed runner's temporary-directory scope belongs to the separate `strict_main()` implementation rather than the decomposed `main()`.

## Source identity checked

The following final repository files were compared byte-for-byte with the authoritative uploaded baseline and were unchanged:

- `backend/app/llm/openai_provider.py`
- `backend/app/llm/ollama_provider.py`
- `backend/app/llm/gemini_provider.py`
- `backend/app/llm/cache.py`
- `backend/app/llm/config.py`
- `backend/app/verifier/verification.py`
- `bench/refinement_runtime.py`

Compared roots: `baseline/policyproof-main/` and `final/policyproof-main/` within this task workspace.

## Practical limits

These probes establish retention across the actual phase boundary using the project's real factories and local injected clients. They do not make live SDK requests, exercise external connection pools, or measure provider latency. The findings concern the supplied normal provider implementations, not arbitrary replacement factories with added destructor side effects. The unchanged verifier source and shared dump-session retention were checked; this spot-check did not rerun solver correctness or the complete benchmark suite. Those are covered by the separate project and differential validation evidence.
