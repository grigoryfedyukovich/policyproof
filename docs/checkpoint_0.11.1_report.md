# Checkpoint 0.11.1 report — live LLM API integration

## Scope

Checkpoint 0.11.1 adds an explicitly enabled, API-key-backed structured-output transport while preserving PolicyProof's deterministic intake and solver trust boundary.

## Delivered

- Environment-only live-provider configuration.
- Optional OpenAI client dependency.
- Live claim translation and redundant ensemble verification routes.
- Source-bound live policy-unit formalization.
- `llm-status`, `llm-translate`, and `llm-verify` commands.
- Sanitized provider failures and provider metadata in responses.

## Security boundary

An API key alone does not enable outbound calls. `POLICYPROOF_LLM_PROVIDER=openai` must also be set. Credentials are not part of HTTP schemas or evidence payloads.

## Verification

The checkpoint uses deterministic fixture providers and fake clients. It makes no external model-quality, accuracy, or availability claim.
