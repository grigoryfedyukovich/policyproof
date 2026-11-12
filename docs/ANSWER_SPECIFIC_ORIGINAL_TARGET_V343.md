# Original-target-first proposals (V3.4.3)

`bench/answer_specific_original_target_v343.py` adds an opt-in successor to V3.4.2.
The older protocols and their closed results remain unchanged.

`prepare_proposal_bundle` consumes the bound canonical target, interpretation
frame and candidate-blind V3.3.3 applicability qualification. It reserves the
`original` lane first and copies the exact canonical target into that request.
Ambiguous interpretation preference and source resolvability do not veto the
original proposal. Invalid source bindings still fail validation.

`max_proposals` bounds scheduled proposal lanes, including the original. An exact
original interpretation is deduplicated into that lane. Other viable readings
are ordered by contextual preference and stable reading ID, then scheduled up to
the remaining budget. The complete frame remains bound; unscheduled readings
are capacity-limited records, not answered readings or collection failures.
With `max_proposals=1`, only the canonical target is attempted.

The original fact inventory combines source applicability conditions and missing
facts attached to exact-original interpretation rows. Prior interpretation
materiality judgments stay evaluator-side. Each binary candidate adds its own
uncertainties to the review inventory; omitting an uncertainty cannot erase an
existing source fact. Scoped alternatives use their interpretation facts, and
their claim layers are provisional derivations from answer modes.

`validate_proposal` accepts a single literal-answer response. A valid binary
proposal receives a separate `prepare_review_request`. A model abstention does
not receive a binary review. `record_missing_proposal` represents an absent
first reply without inventing response bytes.

Layered review checks the exact target, decisive rule, reported facts, source
applicability and complete fact inventory. It separates rule existence, present
individual eligibility and actual outcome. The independent `target_layer` check
must confirm that the assigned layer faithfully represents the exact proposition.
A `fact` mode alone does not establish that the question asks about a general
rule. A defective or unresolved layer blocks retention; the reviewer cannot
substitute a weaker target or change the answer.

Unknown facts block retention when they can change the Boolean answer or their
effect remains unresolved. Facts changing only procedure do not automatically
block a route or permission claim. Later-outcome uncertainty blocks an actual
outcome claim but need not block a weaker permission. Negative candidates also
require alternative-basis coverage. Citations and consistent review fields are
structural checks, not proof of semantic correctness or source completeness.

`resolve_lanes` reconstructs each review from its exact candidate result.
Cross-candidate or cross-lane review substitution fails. The original primary
comes only from an independently retained original-lane candidate. Scoped
answers cannot replace an abstaining, rejected or operationally failed original.
Capacity limits, model abstentions, review rejections and collection failures
remain separate.

Live comparisons require a separately frozen design, a finite call budget,
immutable first responses and independently frozen references before generation.
Report original-question TP/TN/FP/FN on all enrolled cases, reference disagreement,
unassessable releases, lost correct commitments and cost separately from scoped
utility. Authored controls and structural validation are not model-quality gains.
