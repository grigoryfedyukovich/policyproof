# V3.1 evidence-source contract

Profile `commitment-repair-034-v31` privately loads the frozen v3 implementation
with source-specific authoring types. Historical v3 imports, files and results
remain unchanged. Policy rules accept `policy_text` quotes; observations and
formula premise evidence accept question/scenario quotes; formula and target
question evidence accept question quotes only. These restrictions now appear in
the schema given to the responder, rather than only in later ownership checks.

The quote locator, semantic ledger, source consistency, uncertainty handling,
fact withdrawals and operator-computed transition categories are unchanged.
Responders may omit redundant optional legacy formula-evidence fields. Genuine
context from the scenario belongs in general evidence, not question-only slots.

The fixed-dataset comparison uses this as the corrected v3 candidate and frozen
v2 as baseline. Both receive the same initial parent. Metadata is operator-owned
for both arms; baseline semantic bytes are preserved before construction of the
native v2 envelope. Exact quote lookup and coordinate calculation before first
submission are allowed equally to both arms; solver/schema feedback and retries
are prohibited. This is not a replay of the model-authored-envelope pilot.

The external experiment registration freezes the dataset-defined unconditional
cohort and original labels before generation. Component jobs explicitly record
development mode because model-consensus admission is not the primary reference
basis in this comparison. The external registration gates case membership and
binds public/label bytes. No model-agreement filter or post-output case exclusion
is used. Dataset-reference agreement and independently verified source truth
must be distinguished; contested labels stay in primary scores and are audited
separately. All common initial failures remain in the denominator for both arms.

Requests, replies, evaluation labels, registration and generated evidence belong
in local untracked storage. No old checkpoint, cohort, score, source profile or
Python installation is repaired or rewritten.
