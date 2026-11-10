# Answer-specific proposal, challenge, and paired comparison

Status: additive research implementation. This path does not replace the existing
source-fidelity, preservation, native-proof, admission, or release protocols. It
is designed to measure whether an answer-specific adversarial challenge retains
useful source-grounded answers while rejecting more bad proposals than an
ordinary second source recheck. It grants no production or publication authority.

## Public input boundary

### Prospective V2 target provenance

Select `answer-specific-proposal-v2` explicitly with `prepare_proposal(...,
protocol=PROPOSAL_PROTOCOL_V2)` or `prepare_run(...,
proposal_protocol=review.PROPOSAL_PROTOCOL_V2)`. The CLI prepare action accepts
`--proposal-protocol answer-specific-proposal-v2`. Defaults retain V1 behavior.

V2 binds the complete question and scenario in a code-owned
`target_input_binding`: public/text hashes and their catalog identities. This is
input provenance only, with `semantic_truth_verified=false`; it cannot approve an
authored meaning. The proposer still supplies `yes_means`, mode and scope for
independent target-alignment review. Its interpretation `evidence_ids` are
optional context from any supplied source, including policy text, and may be
omitted. The responder never recreates the input binding.

Ground evidence keeps its original constraints: policy-text citations for source
rules, question/scenario citations for observations, and any supplied citation
domain for explicit inferences. The V2 schema and prompt explain these constraints.
Unknown/foreign citations, unsupported observations, changed targets and material
uncertainty remain blocking. Passing the input contract creates no answer authority.

V2 uses distinct proposal, challenge, baseline and run protocol tags. Both paired
requests carry the same code-owned target binding. V1 schemas, prompts, default
requests and rejection behavior remain intact; old replies are not silently
rescored. Closed runs whose runner fingerprint changed must replay with their
pinned runtime. Frozen old replies may be used as explicitly labeled development
fixtures, never reported as fresh V2 model responses or efficacy gains.

A model-visible case contains only `id`, `policy_text`, `question`, and
`scenario`. The proposal builder rejects extra fields, including evaluator labels,
expected answers, prior scores, correctness feedback, or evaluator reasons. A
semantic target may be frozen before the experiment when one already exists, but
it is bound to the same public case and is not silently substituted for the
literal question.

`bench.answer_specific_review.prepare_proposal` emits protocol
`answer-specific-proposal-v1`, the exact public text, a short request-local
citation catalog derived with the existing V3 catalog logic, code-owned hashes,
and the strict `AnswerProposal` schema. The response contains a yes/no/abstain
answer, target interpretation, cited grounds, decisive-ground indices, rationale,
and explicit uncertainties. Code assigns stable component and uncertainty IDs
after strict parsing; the responder does not author hashes or scorer metadata.

## Challenge and empirical reducer

A valid binary proposal can be frozen into protocol
`answer-specific-challenge-v1`. The challenge receives the original public input,
the exact accepted proposal, a code-owned component catalog, and optionally a
request-safe view of pre-existing native evidence. It separately judges target
alignment, current-scenario derivation, and fidelity of included commitments.
Findings, concerns, uncertainty assessments, counterexamples, and native binding
assessments must be completely scoped and internally linked.

The deterministic reducer has only two empirical outcomes: retain the original
binary proposal or abstain. It never flips to a reviewer-suggested opposite
answer and never falls back to an earlier answer after a missing or invalid
review. Primary withholding reasons distinguish proposal failure, target mismatch,
answer defect, answer-material uncertainty, native conflict, and integrity
failure. Optional proof absence is not itself a reason to withhold an otherwise
supported empirical answer.

Empirical prediction and formal evidence are deliberately separate. Every
`DecisionRecord` keeps `semantic_truth_verified=false` and
`publication_authority="none"`. A native proof can qualify only its own replayed
scope when exact lineage, target/scenario bridges, native replay, challenge
assessments, and same-polarity result all succeed.

## Optional native evidence

`adapt_native_evidence` recognizes the existing reviewed-source-case and primitive
V5 representations and calls their existing replay entry points rather than
reimplementing solver semantics. Status is one of `absent`, `unsupported`,
`replayed`, or `integrity_failed`.

`unsupported` means that no compatible adapter/context was attached. A malformed
or foreign artifact that claims a recognized representation is instead an
integrity failure. English-to-structured observation grounding remains a separate
review obligation: native SAT/UNSAT does not certify that an English scenario was
translated correctly, and it does not create positive policy authority.

## Paired comparison runner

`bench.answer_specific_comparison` is an offline prepared-job runner. It never
sends a model request and never installs software. Its state machine is:

1. `prepare`: freeze one common proposal request for every enrolled case.
2. `capture`: record exactly one dispatch outcome and, for a response, preserve
   the first raw bytes with an exclusive write.
3. `prepare-followups`: freeze all first-wave outcomes, then create exactly one
   candidate challenge and one ordinary baseline recheck for each valid binary
   common proposal. Invalid or abstaining proposals get no follow-up calls.
4. `collect`: require recorded outcomes for every prepared second-wave job, freeze
   that wave, and emit exactly two terminal rows per enrolled case.
5. `score`: and only `score`, load evaluator references and compute proposal,
   candidate, and baseline metrics.
6. `verify`: replay request/capture identities, append-only attempt identities,
   frozen phase boundaries, and denominator/call arithmetic without references.

A missing or interrupted dispatch is terminal only when the operator records that
outcome. It cannot be replaced by a retry. A captured raw response cannot be
overwritten. One branch never consumes the other branch's response or falls back
to it.

The intended 67-case E1 budget is one common proposal for every case plus two
follow-ups only for valid-binary proposals. If `K` common proposals are valid and
binary, planned actual calls are `67 + 2*K`, with maximum 201. Each logical arm
has a 134-call cap when counting its shared proposal plus its own follow-up. Unused
slots from abstaining/invalid proposals are disclosed and are not reassigned.

## Scoring and interpretation

Scoring reports TP/TN/FP/FN, abstentions on YES and NO, operational failures,
answered and correct coverage, selective error, raw-correct proposals
retained/rejected, raw-wrong proposals retained/rejected, and complete proposal to
final transitions. Undetermined references are a separate uncertainty-control
denominator: categorical outputs are counted as false categorical, not FP/FN.
Unresolved references remain enrolled but unscored; abstaining on one is not
credited as successful uncertainty reasoning.

The paired summary uses a deterministic 10,000-draw policy-cluster bootstrap with
seed `answer-specific-e1-2026-11-09` and the predeclared candidate-advances,
baseline-dominates, binary-tie, or tradeoff decision rule. These are development
comparisons, not held-out population or deployment claims.

## CLI

The module exposes the following actions:

```text
python -m bench.answer_specific_comparison prepare --public-manifest PUBLIC.json --registration REGISTRATION.json --out RUN_DIR
python -m bench.answer_specific_comparison capture --run RUN_DIR --job-id JOB_ID --raw RESPONSE.bin --dispatch-receipt RECEIPT.json
python -m bench.answer_specific_comparison prepare-followups --run RUN_DIR
python -m bench.answer_specific_comparison collect --run RUN_DIR
python -m bench.answer_specific_comparison score --run RUN_DIR --references REFERENCES.json
python -m bench.answer_specific_comparison verify --run RUN_DIR
```

For `capture`, omit `--raw` only when the dispatch receipt explicitly records a
`missing` or `interrupted` outcome. Only `score` accepts evaluator references.

## Qualification and limits

Run focused type checks with explicit package bases because `bench` is a namespace
package:

```bash
.venv/bin/python -B -m mypy --follow-imports=silent --explicit-package-bases bench/answer_specific_review.py bench/answer_specific_comparison.py
```

The implementation is intended for the planned E1 comparison but has not been
shown empirically superior. E0 requires the exact frozen public, target, and raw
direct-response artifacts for all 18 recovery cases; aggregate historical scores
are insufficient to reconstruct those bytes and must not be used to fabricate a
new compliant proposal. Synthetic challenge fixtures test reducer and runner
contracts only and are never performance evidence.

The native adapters require the repository's normal `z3-solver` dependency to
execute solver-backed replay. Absence of that dependency may still permit static
or non-native contract checks, but it is not equivalent to native replay
qualification. Do not treat the implementation as cleared for E1 dispatch until
the plan's required native replay and regression commands pass in the normal
dependency-complete project environment.
