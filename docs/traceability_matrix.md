# Requirement traceability matrix

This matrix identifies the primary implementation and automated evidence for release-critical requirements. It is intentionally concise; checkpoint specifications contain detailed normative language.

| Requirement | Implementation | Main automated evidence | Remaining evidence |
|---|---|---|---|
| Typed, closed DSL | `app.dsl.ast`, `typecheck` | `test_kernel`, `test_review_remediation`, checkpoint tests | parser fuzzing |
| Stable semantic identity | `canonicalize`, `hashes` | metamorphic and intake tests | long-term compatibility suite |
| LLM output never executes directly | `llm.schemas`, `llm.intake`, policy-unit intake | intake, provider, corpus tests | live adversarial certification |
| Conservative verification | `verifier.verification` | kernel, alignment, corpus regression | real-domain hidden benchmark |
| Independent evidence checking | evaluator, SMT-LIB, cvc5 runner | checkpoint 0.4+ tests | solver-version differential matrix |
| Source-bound policy construction | documents, policy builder | document/unit, build, review tests | complex real PDFs and tables |
| Human publication gate | review, testing, publication, storage | checkpoint 0.5+ tests | reviewer usability and SME sign-off |
| Immutable policy versions | repositories, diffing | storage and checkpoint tests | live concurrent PostgreSQL test |
| Tenant isolation and RBAC | security, tenant repository, RLS migrations | checkpoint 0.6–0.10 tests | live RLS matrix and penetration test |
| Bounded resource use | complexity checks, isolation runner | remediation and isolation tests | load/soak/abuse tests |
| Auditability and replay | audit chain, bundles, attestations | storage, bundle, governance tests | immutable external retention |
| Synthetic corpus integrity | evaluation corpus | corpus integrity and regression tests | nightly full regression |
| Human benchmark governance | governance, annotation operations | checkpoint 0.8–0.9 tests | actual independent annotation |
| Live model change gate | live certification and drift | fixture replay tests | repeated live runs on hidden split |
| OCR and semantic retrieval | document OCR, embedding adapters | checkpoint 0.10 contract tests | target-domain accuracy evaluation |
| Operational recoverability | migrations, deploy assets, runbooks | static migration checks | backup/restore and rollback drills |
