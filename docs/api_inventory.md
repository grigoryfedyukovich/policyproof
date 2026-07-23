# API inventory

PolicyProof exposes **81 API operations**. Authorization is declared as a route dependency; `/api/health` is the only public API operation. Browser shells are separately served at `/`, `/review`, and `/annotate`.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET` | `/api/audit-events` | `VIEW_AUDIT` |  |
| `GET` | `/api/audit-events/verify` | `VIEW_AUDIT` |  |
| `POST` | `/api/build-jobs/lease` | `RUN_WORKER` |  |
| `POST` | `/api/build-jobs/{job_id}/fail` | `RUN_WORKER` |  |
| `POST` | `/api/build-jobs/{job_id}/heartbeat` | `RUN_WORKER` |  |
| `GET` | `/api/builds/{build_id}` | `READ` |  |
| `POST` | `/api/builds/{build_id}/compose` | `EDIT_POLICY` |  |
| `POST` | `/api/builds/{build_id}/spans/{span_id}` | `RUN_WORKER` |  |
| `POST` | `/api/builds/{build_id}/versions` | `EDIT_POLICY` |  |
| `GET` | `/api/documents` | `READ` |  |
| `POST` | `/api/documents` | `EDIT_POLICY` |  |
| `POST` | `/api/documents/structured` | `EDIT_POLICY` |  |
| `GET` | `/api/documents/{document_id}` | `READ` |  |
| `GET` | `/api/documents/{document_id}/structure` | `READ` |  |
| `GET` | `/api/evaluations/annotation-assignments/{assignment_id}` | `REVIEW_POLICY` |  |
| `POST` | `/api/evaluations/annotation-assignments/{assignment_id}/annotation` | `REVIEW_POLICY` |  |
| `POST` | `/api/evaluations/annotation-assignments/{assignment_id}/release` | `REVIEW_POLICY` |  |
| `GET` | `/api/evaluations/annotation-projects` | `REVIEW_POLICY` |  |
| `POST` | `/api/evaluations/annotation-projects` | `MANAGE_TENANT` |  |
| `GET` | `/api/evaluations/annotation-projects/{project_id}` | `REVIEW_POLICY` |  |
| `GET` | `/api/evaluations/annotation-projects/{project_id}/adjudication-queue` | `PUBLISH_POLICY` |  |
| `POST` | `/api/evaluations/annotation-projects/{project_id}/adjudications` | `PUBLISH_POLICY` |  |
| `POST` | `/api/evaluations/annotation-projects/{project_id}/assignments/next` | `REVIEW_POLICY` |  |
| `POST` | `/api/evaluations/annotation-projects/{project_id}/export` | `PUBLISH_POLICY` |  |
| `GET` | `/api/evaluations/annotation-projects/{project_id}/progress` | `REVIEW_POLICY` |  |
| `POST` | `/api/evaluations/annotation-projects/{project_id}/status` | `MANAGE_TENANT` |  |
| `POST` | `/api/evaluations/benchmark-fixture` | `MANAGE_TENANT` |  |
| `POST` | `/api/evaluations/benchmark-validate` | `VERIFY` |  |
| `POST` | `/api/evaluations/certification-drift` | `VERIFY` |  |
| `POST` | `/api/evaluations/live-certification-replay` | `VERIFY` |  |
| `POST` | `/api/evaluations/pilot` | `VERIFY` |  |
| `POST` | `/api/evaluations/release-attestations` | `PUBLISH_POLICY` |  |
| `POST` | `/api/evaluations/release-attestations/verify` | `VERIFY` |  |
| `POST` | `/api/evaluations/run` | `VERIFY` |  |
| `POST` | `/api/evaluations/translation-certification-replay` | `VERIFY` |  |
| `GET` | `/api/health` | `PUBLIC` |  |
| `GET` | `/api/llm/status` | `READ` | Report live-provider configuration without exposing credentials. |
| `POST` | `/api/policy-models/lint` | `VERIFY` |  |
| `POST` | `/api/policy-models/render` | `VERIFY` |  |
| `POST` | `/api/policy-models/semantic-diff` | `VERIFY` |  |
| `POST` | `/api/policy-models/smtlib` | `VERIFY` |  |
| `POST` | `/api/policy-models/source-coverage` | `VERIFY` |  |
| `POST` | `/api/policy-models/test-suites/{suite_id}/runs` | `REVIEW_POLICY` |  |
| `POST` | `/api/policy-models/test-suites/{suite_id}/status` | `REVIEW_POLICY` |  |
| `POST` | `/api/policy-models/tests` | `VERIFY` |  |
| `POST` | `/api/policy-models/tests/generate` | `REVIEW_POLICY` |  |
| `POST` | `/api/policy-models/versions` | `EDIT_POLICY` |  |
| `POST` | `/api/policy-models/versions/{version_id}/publish` | `PUBLISH_POLICY` |  |
| `GET` | `/api/policy-models/versions/{version_id}/readiness` | `READ` |  |
| `GET` | `/api/policy-models/versions/{version_id}/review` | `READ` |  |
| `GET` | `/api/policy-models/versions/{version_id}/reviews` | `READ` |  |
| `POST` | `/api/policy-models/versions/{version_id}/reviews` | `REVIEW_POLICY` |  |
| `POST` | `/api/policy-models/versions/{version_id}/rules/{rule_id}` | `EDIT_POLICY` |  |
| `POST` | `/api/policy-models/versions/{version_id}/symbol-index` | `EDIT_POLICY` |  |
| `GET` | `/api/policy-models/versions/{version_id}/test-suites` | `READ` |  |
| `POST` | `/api/policy-models/versions/{version_id}/test-suites` | `REVIEW_POLICY` |  |
| `POST` | `/api/policy-models/{model_id}/builds` | `EDIT_POLICY` |  |
| `GET` | `/api/policy-models/{model_id}/versions` | `READ` |  |
| `POST` | `/api/policy-units/diagnose` | `EDIT_POLICY` |  |
| `POST` | `/api/policy-units/formalize-live` | `EDIT_POLICY` | Generate and deterministically diagnose a source-bound policy-unit proposal. |
| `POST` | `/api/policy-units/validate` | `EDIT_POLICY` |  |
| `GET` | `/api/refinements/{refinement_id}` | `READ` |  |
| `GET` | `/api/schemas/policy-unit` | `READ` |  |
| `GET` | `/api/session` | `READ` |  |
| `POST` | `/api/session/revoke` | `READ` |  |
| `POST` | `/api/symbols/merge-preview` | `EDIT_POLICY` |  |
| `POST` | `/api/symbols/search` | `READ` |  |
| `POST` | `/api/tenants` | `MANAGE_TENANT` |  |
| `POST` | `/api/tenants/{tenant_id}/users` | `MANAGE_TENANT` |  |
| `PUT` | `/api/tenants/{tenant_id}/users/{user_id}/membership` | `MANAGE_TENANT` |  |
| `POST` | `/api/translations/cluster` | `VERIFY` |  |
| `POST` | `/api/translations/live` | `VERIFY` | Generate source-bound typed claim translations with the configured provider. |
| `POST` | `/api/translations/validate` | `VERIFY` |  |
| `POST` | `/api/verifications` | `VERIFY` |  |
| `POST` | `/api/verifications/ensemble` | `VERIFY` |  |
| `POST` | `/api/verifications/ensemble-live` | `VERIFY` | Run a live translation ensemble followed by deterministic verification. |
| `POST` | `/api/verifications/ensemble-batch` | `VERIFY` |  |
| `POST` | `/api/verifications/isolated` | `VERIFY` |  |
| `POST` | `/api/verifications/recorded` | `VERIFY` |  |
| `POST` | `/api/verifications/refine-replay` | `VERIFY` |  |
| `GET` | `/api/verifications/{verification_id}/bundle` | `READ` |  |

## Workflow groupings

- **Policy creation:** documents → builds → span proposals → composition → versions → review/tests → publish.
- **Verification:** translation validation/alignment → direct or ensemble verification → evidence bundle → optional refinement.
- **Evaluation:** corpus and pilot runs → benchmark package → blind annotation/adjudication → live certification → drift and attestation.
- **Administration:** session/revocation → tenant users and memberships → audit and metrics.

The OpenAPI document generated by the running application is the executable reference for request and response schemas. This inventory is covered by a contract test that requires every non-health API operation to declare a permission dependency.
