# Proof-backed source-issue relevance — V2 / V4.2 development boundary

## Motivation

The V1 source-condition gate treats every `unresolved_interpretation` as globally blocking. That is conservative, but it can over-block a categorical answer when the missing source material cannot change the already-proved result. The stopped eight-case readiness run exposed this shape: an explicit exclusion supported the categorical negative while a broad missing-manual note blocked source admission.

V2 is additive. `bench/source_condition_contract.py` and `bench/commitment_repair_v40.py` remain unchanged for historical replay. New development jobs use `bench/source_condition_contract_v2.py` and `bench/commitment_repair_v41.py` (protocol V4.2).

## Source issues are first-class and blocking by default

A V2 contract may declare `source_issues`. Each issue binds:

- a stable issue ID;
- the frozen target part;
- affected included commitment IDs;
- source citation IDs;
- the omitted fragment;
- its possible semantic effect; and
- an effect class: `unknown`, `possible_override`, or `restricted`.

`unknown` and `possible_override` always block. A textual assertion that an issue is “irrelevant” has no clearing authority.

V1 `unresolved_interpretations` are still supported and remain unconditional blockers. V2 does not reinterpret or silently migrate them.

## The only two clearing restrictions

A `restricted` issue must use exactly one executable restriction.

### Additional necessary conditions only

`additional_necessary_conditions_only` is available for the narrow monotone case where source-audited material says that the omitted fragment may only add requirements and cannot waive or override named existing necessary conditions.

Qualification then requires a categorical negative and proves, from its frozen factual premise and the cited source necessities, with candidate-authored rules excluded, that at least one named preserved condition is decisive:

1. the positive target is UNSAT;
2. the preserved condition's applicability is entailed; and
3. the preserved necessary condition itself is refuted by the scenario.

Only then is the missing-source issue nonblocking. This restriction can never clear a positive or undetermined target, because an omitted additional requirement could defeat an affirmative release.

### Exhaustive enumerated alternatives

`enumerated_alternatives` provides source-audited executable assumptions for every allowed interpretation. Qualification checks that:

1. the alternatives cover the observation context without candidate rules;
2. every alternative is nonempty; and
3. every alternative entails the categorical target result using only cited source necessities and the frozen factual premise. Candidate-authored grants and fact assertions cannot establish relevance.

If the target is undetermined, an alternative is empty, coverage is incomplete, or any alternative can change the categorical result, the issue blocks.

The current source-issue proof language supplies necessary conditions, not sufficient grants or alternative policy programs. It therefore cannot justify an affirmative release from a candidate-only grant. Alternative assumptions and the frozen premise must use primitive facts, and the source proof context must be nonempty. Proof records bind the derived source-only formula by hash.

The solver proves invariance under the supplied restrictions. It does not prove that the English-source audit is correct or complete.

## Audit and certificate retention

`source-condition-qualification-v2` retains both:

- the original `source_issues`; and
- an `issue_relevance` record for each issue, including proof kind, target status, decisive condition IDs where applicable, individual solver checks, and blocking/nonblocking status.

The V4.2 release certificate embeds this entire semantic qualification unchanged. A replay-valid mathematical result is still withheld if any source issue or source-observation check blocks.

## Development controls

`tests/test_source_condition_contract_v2.py` adds provider-free mechanism controls for:

- recovering a categorical exclusion when omitted material is explicitly restricted to additional necessary conditions and cannot override the exclusion;
- keeping unknown source gaps blocking even when the current candidate happens to be negative;
- keeping possible overrides blocking;
- refusing to use the monotone restriction to clear an affirmative/open target;
- requiring exhaustive, answer-invariant enumerated alternatives; and
- preserving legacy V1 unresolved interpretations as blockers.

`tests/test_commitment_repair_v42_source_issue_gate.py` checks that blocking issue relevance withholds a binary release and that a successful relevance proof is preserved in the V4.2 release certificate.

These are reconstructed development controls. The uploaded repository does not contain the stopped run's frozen c01-c08 source contracts, first responses, and candidate artifacts, so these tests do not claim exact replay of those eight cases. When those frozen bytes are supplied, they should be replayed without rewriting the historical readiness result.

## Expected stopped-run behavior after V2 re-authoring

The intended offline control behavior is:

- USPS categorical video-game exclusion: recoverable only if the missing-manual issue is source-audited as additional requirements only, cannot override the exclusion, and the exclusion is solver-decisive for the frozen scenario;
- NYPL broad-category membership gap: remains blocked unless the category ambiguity is actually resolved or exhaustively bounded;
- NYPL Book Express missing rule: remains blocked; exclusion from one sufficient route is not a categorical prohibition;
- USPS approximate-weight case: the source gap remains independent of the primitive numeric uncertainty, and the existing source-observation boundary continues to preserve the approximate value rather than hardening it.

No new model calls are required for these controls.

## Exact replay hook

`bench/source_condition_regression_v2.py` is the V2 read-only regression runner. Its manifest preserves the V1 distinction between `exact_frozen` and `reconstructed`, verifies hashes before and after execution, and performs zero model calls or fixture mutations. The stopped c01-c08 run can be promoted from mechanism controls to exact offline replay only after its frozen source contracts, candidates/parents, and optional observation/certificate artifacts are supplied.
