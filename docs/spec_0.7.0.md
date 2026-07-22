# PolicyProof pilot-release specification 0.7.0

This document extends the 0.6 operational specification.

## 1. Route authorization

Every protected HTTP route MUST declare exactly one required `Permission` through a route dependency. Middleware MUST NOT infer permissions from string matching against request paths. Authentication middleware is responsible only for identity, token revocation, membership state, and tenant repository binding.

`/metrics` MUST require `VIEW_METRICS` whenever authentication is enabled. Health and static reviewer entry points may remain public.

## 2. Token revocation

Issued tokens contain a JTI. A revoked JTI MUST be rejected before route execution, even when its signature and expiration are valid. Revocations MUST be persisted and auditable. The authenticated user may revoke the current token; administrative lifecycle integration remains an external identity-provider concern.

## 3. Tenant audit retrieval

Tenant audit listing MUST be filtered by persisted tenant resource ownership in the database. Implementations MUST NOT approximate tenant history by fetching a fixed-size global window and filtering it in memory.

## 4. Compiled-policy reuse

A `CompiledPolicy` MUST carry the policy semantic hash. Verification, alignment, generated tests, and evaluation SHOULD reuse a compiled instance when the semantic hash matches. Mismatched compiled policies MUST be rejected.

## 5. Exact finding evaluation

Binary `VALID` detection metrics remain required for guardrail soundness. An evaluation report MUST additionally contain:

- exact finding accuracy;
- expected and actual counts by finding;
- per-finding accuracy;
- a finding confusion matrix;
- a Wilson 95% confidence interval for exact accuracy.

The default release gate requires zero false positive `VALID` decisions, a 95% soundness lower bound of at least 0.99, exact finding accuracy of at least 0.95, and no internal or unknown findings.

## 6. PolicyLogicBench pilot manifest

The local pilot benchmark is a content-addressed selection from the deterministic synthetic corpus. Its manifest MUST bind to the SHA-256 of the source corpus manifest and record:

- benchmark and generator versions;
- case and gold-claim counts;
- counts by domain, case kind, and expected finding;
- stable case IDs and expected alignment statuses;
- a canonical content SHA-256.

The pilot runner MUST verify corpus integrity, manifest binding, structured-output intake expectations, alignment status, and exact solver findings. A benchmark report MUST be serializable and replayable without an LLM or network access.

## 7. Scope of claims

Passing the local pilot gate demonstrates deterministic engineering regression over synthetic fixtures. It MUST NOT be represented as evidence of live-model translation accuracy, real-policy coverage, or production soundness. Those claims require independently adjudicated, held-out, naturally occurring data and repeated live-provider runs.
