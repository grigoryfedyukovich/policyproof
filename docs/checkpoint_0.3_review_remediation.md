# Checkpoint 0.2 review remediation

All actionable defects in the v0.2.1 review were remediated before checkpoint 0.3 development.

| Review item | Resolution |
|---|---|
| BUG-NEW-01 | Block ends are now computed directly from `start + len(text)`; the defensive `AssertionError` repair path was removed. |
| BUG-NEW-02 | `diagnose_policy_unit` now returns the validated provisional module, which `parse_policy_unit_output` reuses. |
| BUG-NEW-03 | Batch alignment compiles the policy once and passes the shared `CompiledPolicy` into every verification. |
| BUG-NEW-04 | Solver-unknown comparisons mark only affected claim groups. Clean groups continue and the batch reports `PARTIAL` where appropriate. |
| BUG-NEW-05 | Publication rechecks draft status inside the transaction and uses an optimistic `WHERE status = DRAFT` update. |
| BUG-NEW-06 | Policy-version listing hydrates all versions from one query. |
| BUG-NEW-07 | Audit-chain verification is cached between writes, and a force-verification endpoint is available. |
| SMELL-NEW-01 | Document metadata is exposed as an immutable mapping with deterministic JSON serialization. |
| SMELL-NEW-02 | Publication rejects rules whose author/reviewer is blank or `UNKNOWN`. |
| SMELL-NEW-03 | Fixture responses use `deque.popleft()`. |
| SMELL-NEW-04/05 | Provider infrastructure failures are preserved, transport failures receive a distinct typed message, and unknown usage-object types are converted or logged. |
| SMELL-NEW-06 | The audit helper is named `_append_audit_unlocked` and documents its lock/transaction precondition. |

Additional review gaps closed in this checkpoint:

- complexity-limit failures emit `TOO_COMPLEX` rather than `POLICY_MODEL_INVALID`;
- an SMT-LIB exporter is present for policy and verification queries;
- immutable, hash-checked verification bundles are exportable;
- linter coverage now includes missing provenance, per-rule satisfiability, vacuity/redundancy, nonlinear escalation, and disconnected components.
