# Bound measurement and commitment repair v3.4

The additive `commitment-repair-034-v34` development profile preserves v3.3 and
adds `bench/commitment_repair_v34.py` and `bench/repair_evaluation_v2.py`. Historical
profiles, frozen targets, replies and scores retain their original definitions.

## Reference and release ownership

Use `bind_reference(public, sealed_target, answerability=..., certified=...,
adjudication_id=...)` for source adjudications and
`bind_release(public, sealed_target, answer)` for measured outputs. Both bind the
complete public packet and exact target digest. `score()` requires bound releases
and bound parent releases, rejecting a different policy, scenario or target even
when the case ID is unchanged. Certification is an operator responsibility; a
digest or two agreeing reviewers does not establish semantic truth.

`reconcile()` compares structural target identity and the complete interpretation.
Different interpretation artifacts require adjudication. A reviewed
`TargetEquivalence` can explicitly bind harmless rephrasing to both exact target
specifications and the public packet. It cannot override polarity, modality,
composition or other structural differences. Arbitrary prose equality and
identical quotations do not establish semantic equivalence.

Dispatch admission requires the reference inventory to equal the distinct
requested case inventory. The minimum binary count applies to those cases;
multiple arms cannot inflate the count. Explicit diagnostic mode remains
available for engineering pilots and is recorded in the completion artifact.

`verify_collection(tag, result)` reads the actual adjacent native result, done
receipt, registration and intermediates. It records their hashes after checking
the frozen request, source identity and first response capture. `complete()`
requires verification of every captured response and rechecks those files.
Missing responses retain consumed attempts and produce an explicit incomplete
evaluation with missing tags. Capturing bytes alone cannot complete collection.
Pass the decoded saved `result.json` to `verify_collection()`. Historical Python
assessment internals can contain tuples that serialize as JSON arrays; the
saved JSON record is the authoritative collection object.

## Targets, facts and uncertainties

Targets distinguish `available_route`, `eligibility` and `approved_outcome`.
A route can exist while eligibility is unknown and no approval has occurred.
The legacy solver adapter handles an approved outcome as a factual proposition;
the full outcome target stays bound in the request and release certificate.
Formula checks do not independently verify the English interpretation.

Prepared requests expose fact, derived and decision symbol inventories. Primitive
uncertainties may name only fact symbols. A missing decision or derived result
must not be renamed as an observed fact to bypass this check. Missing numeric
domains remain unresolved. Source ambiguity remains blocking.

For an explicit universal comparison, an established rule difference can decide
the comparison despite unknown individual use. An illustrative example does not
by itself establish exclusive scope. Source review must distinguish an irrelevant
individual circumstance from an unresolved source interpretation. Reported
beliefs and policy conclusions remain non-executable; origin tags themselves
still require semantic review.

## Execution and validation

Use the native lifecycle in [v3.3](COMMITMENT_REPAIR_V33.md), replacing the profile
and operator names with v3.4. Explicit `--development` is required. Prepare and
collect through the same materialized runtime. No environment installation or
permission change is needed. `tools/build_repair_v34_profile.py --check` verifies
the additive code-only archive.

The synthetic controls exercise modality, compound scope, relevant and irrelevant
uncertainty, source ambiguity, explicit declaration edits, and valid-parent
protection. Synthetic pilot success establishes engineering behavior only.
Real-policy coverage and precision require independently adjudicated targets,
source references, unchanged targets across comparisons and a separately frozen
evaluation. Target repair is reported separately from correction or coverage
under an unchanged target.
