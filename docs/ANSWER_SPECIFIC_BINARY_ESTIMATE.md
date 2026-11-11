# Binary prediction and separate support audit

`bench.answer_specific_prediction` adds an opt-in binary-estimate origin. It
preserves the public source, literal target, citation catalog and source snapshot
from a verified literal-answer bundle. The model returns the existing answer,
grounds, rationale and uncertainty fields; this arm requires YES or NO. It asks
for the better-supported empirical estimate and explicit assumptions, not proof
that every necessary fact is established. It never treats an estimate as certified.

The estimate request has its own protocol/schema and reconstructible identity.
Native validation retains the actual request/raw hashes separately from the
derived ordinary representation. Abstention, malformed output, changed target
fields and invalid citation domains fail operationally; no adapter or retry occurs.
Original ordinary and V3.3/V3.3.1 request/reply identities are unchanged.

```python
from bench import answer_specific_prediction as prediction
from bench import answer_specific_revalidation_v33 as audit

origin = prediction.prepare_estimate_bundle(literal_answer_bundle)
# Dispatch only origin["request"] once and capture exact first bytes.
validated = prediction.validate_estimate(origin, prediction_first_bytes)
if validated["status"] == "valid":
    packet = audit.prepare_review_bundle(
        literal_answer_bundle, prediction_first_bytes,
        estimate_bundle=origin, protocol=audit.PROTOCOL_V331,
    )
    # Independently dispatch only packet["request"] once.
    observed = prediction.observe_prediction(
        literal_answer_bundle, prediction_first_bytes, audit_first_bytes,
        estimate_bundle=origin,
    )
```

`observe_prediction` records the original prediction unchanged. Missing or invalid
audits, unresolved concerns, source defects and recommended reconsideration are
stored independently. They do not become abstention, a replacement answer, or an
extra model call. A valid missing-fact concern may leave a correct estimate
unverified. A verified-looking model audit may also be wrong; all outputs retain
`semantic_truth_verified=False` and `publication_authority="none"`.

Missing/invalid initial responses carry `prediction=None` and an operational
status, not a fabricated semantic abstention. They cannot receive audits. Missing
audit bytes are recorded as missing without inventing a reply. Callers must use
exclusive first-response capture and a separately registered ledger; these
factories do not dispatch or impose a cross-experiment call budget themselves.

The audit's model-visible packet omits arm labels, generation instructions and
the private origin bundle. It binds the actual estimate request identity and the
exact response bytes. Estimate origins are mutually exclusive with revision
origins and cannot open reconsideration or enter `select_answer`. Neither arm
uses baseline fallback in the two-call comparison.

`compare_predictions` is evaluator-only: explicit same-denominator binary
references are passed after collection. It counts TP/TN/FP/FN, semantic abstentions
and initial operational failures, with audit failure/missing/support counts
separate. It reports additional correct answers, new wrong binaries, correct losses
and abstain-to-correct transitions without collapsing them into a net score.
Unresolved source-reference controls must be reported separately by the operator;
this function does not invent a binary label for them or load labels from disk.

A bounded comparison uses one fresh ordinary initial and one binary estimate per
case, then one independent audit per valid initial in each arm. Freeze all first
raw responses before validation, all audit requests before dispatch, and all audit
raw responses before scoring. No revisions, confirmations, new source-target
authors, retries, transport corrections, case substitutions or reassignment of
unused slots. Predictions remain empirical outputs; source qualification is a
separate axis and must not be hidden when reporting gains.

Run affected tests in the existing environment:

```sh
.venv/bin/python -B -m pytest tests/test_answer_specific*.py
.venv/bin/ruff check bench/answer_specific_prediction.py bench/answer_specific_revalidation_v33.py tests/test_answer_specific_prediction.py
.venv/bin/mypy --explicit-package-bases --follow-imports=silent bench/answer_specific_prediction.py bench/answer_specific_revalidation_v33.py
```

Tests establish origin/target preservation, strict binary response validation,
nonblocking audit behavior, denominator accounting and error tradeoff metrics.
They do not establish empirical accuracy, natural-language entailment, calibrated
confidence or production readiness. Keep generated reports and evidence outside
Git commits.

## Post-comparison reference/mode and exception controls

The broader paired comparison replicated coarse original-label coverage gains but
did not add a source-qualified binary win.  Follow-up development therefore keeps
binary estimation opt-in and the support audit nonblocking while separating two
measurement problems from generation itself.

`bench.answer_specific_reference_v4` adds a separately versioned evaluator pack
that records the proposition/mode attributed to a historical dataset label.  A
route/permission label can therefore be retained as a mode conflict rather than
silently scored against an approved-outcome target.  Historical V3 artifacts are
not rewritten.

`bench.answer_specific_exception_controls` contains four provider-free authored
mechanism tests for the exception-only hypothesis: an exception with another
explicit blocker, an exception with all sufficient conditions established, an
exception with other material conditions unknown, and a genuine exemption that
directly answers a negative-obligation question.  The narrow measurement flags
only the first and third.  It is benchmark-only and is **not** a production veto,
semantic classifier, prevalence estimate, or claim of empirical generalization.

For new experiments, apply the opt-in [identity and reply I/O boundary](ANSWER_SPECIFIC_EXPERIMENT_IO.md)
before sealing source-target requests. Opaque case/job IDs prevent descriptive
mechanism cues, and a fixed stdin writer captures literal first-response bytes
without embedding model JSON in executable Python. Historical runs stay unchanged.
The opt-in [V3 target prompt](ANSWER_SPECIFIC_TARGET_V3.md) separately guards
against strengthening weaker questions and expanding their contextual scope.
