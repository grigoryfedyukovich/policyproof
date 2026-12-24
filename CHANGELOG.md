# Unreleased verifier and case studies

- Add `app.verifier.batch.verify_many` and exercise it from the installed verifier wheel.
- Record the question-comparison pilot closeout and add three case-study plans.
- Supply the question-comparison scoring safeguard through custodian data.
- Package the C2 Cedar comparison as an installed verifier for the 64-request document-sharing domain. Exhaust both change directions and check every decision and witness with Cedar CLI 4.16.0.

# 0.12.35 publication cleanup (2026-12-22)

- Verify preserved source bytes through the historical profile registries. The original profile definitions and inventory digests remain the replay identities.
- Provide a credential-free verifier quickstart, a locked development environment, and an isolated wheel check.
- Return a clear input error for malformed verification JSON. Check diagnostic witness premises and answer polarity in both ordinary and optimized Python.
- Keep the legacy CLI's full-field AST comparison and manifest checks consistent across Python 3.12, 3.13, and 3.14.
- Publish package metadata and attribution separately from the experimental protocol history below.

# Unreleased research protocols

## Capture receipts for policy QA predictions

- New policy QA predictions use V7 with the V6 prompt and response schema. Prediction validation, challenge preparation and validation, and final reduction require the trusted capture receipt for the same request and reply bytes.
- Explicit V1 through V6 protocols support historical prediction replay.

# Unreleased - capture receipts for negative QA control qualification

- V6 freezes verify the trusted checker receipt against the canonical request bytes and exact reply bytes before qualifying NO and during candidate replay.
- V5 source and checker requests retain their existing formats. Historical V1 through V5 freezes replay under their recorded protocols.

# Unreleased - independent review of negative QA control evidence

- V5 source qualification requires a blinded second check before a NO can qualify for candidate dispatch. The checker evaluates the cited fact or policy blocker against the full question and considers alternative routes.
- Bind the check to the exact first source reply and replay both replies before candidate preparation. V1 through V4 freezes retain their original replay rules.

# Unreleased - decisive evidence for negative QA controls

- V4 source qualification requires a cited negative scenario observation for factual NO. Policy-derived NO requires a cited rule or a refuted requirement tied to a scenario quote. A decisive blocker can settle the answer despite other open facts.
- Bind approval questions to an observed decision or a policy-determined outcome in both the private reference and the independent review. V1 through V3 keep their original replay contracts.

# Unreleased - scoped review prefaces and directly reported QA facts

- V3 source review matches the same intact interrogative clause with either choice of a verbatim declarative preface. Mode, approval dependency and qualifier matching are required. V1 and V2 source reviews retain their original replay rules.
- Opt into `answer-specific-policy-qa-prediction-v6` for a factual YES or NO grounded in a verbatim quote from a decisive scenario observation. Policy-derived permission, eligibility and consequences still require a decisive cited policy rule. Factual classification and entailment remain model judgments.

# Unreleased - scope binding for authored policy-QA control references

- Register a private authored reference before dispatching the V2 source review. Require agreement on question clause, answer mode and approval dependency before comparing the authored and reviewed verdicts. A YES about prerequisites therefore cannot qualify a control about permission that depends on approval.
- Replay the scoped reference and independent first response before candidate preparation. Historical V1 review requests and freezes remain replayable.

# Unreleased - source-only preflight for authored QA controls

- Review the exact question, policy and reported facts in a fresh source-only session before freezing a control. Keep the authored label private. Require affirmative controls to establish each decisive prerequisite and separately establish any discretionary approval on which the answer depends.
- Seal the independent first reply with the evaluator reference. Replay that freeze before preparing a candidate request. Reviewers still judge whether the criteria and evidence cover the full question.

# Unreleased - contiguous exception quotes in direct policy QA

- Opt into `answer-specific-policy-qa-prediction-v5` for verbatim exception quotes spanning adjacent cited policy blocks. Validation uses the original source offsets and whitespace. A quote cannot bridge uncited policy text. V3 and V4 retain their original replay behavior.

# Unreleased - settled subanswers alongside policy-QA abstentions

- Opt into `answer-specific-policy-qa-prediction-v4` with `prepare_prediction(..., protocol=PREDICTION_PROTOCOL_V4)`. A full-question abstention may carry one narrower YES or NO with its proposition, reason, policy citations and case citations. The prompt ties that result to a settled issue that holds despite the unresolved fact.
- Check citations, require an effective full-question abstention and reject repeated whole-question wording. Whole-question reduction and scoring use the full-question verdict. Both the full result and cited subanswer replay from the first response.

# Unreleased - unresolved source exceptions in direct policy QA

- Opt into `answer-specific-policy-qa-prediction-v3` with `prepare_prediction(..., protocol=PREDICTION_PROTOCOL_V3)`. The V1-based prompt checks whether an explicitly stated exception has an unreported trigger that can change the exact answer. It records the exception as an optional quoted clause on the existing missing-fact uncertainty.
- Validate the quote and case citation. A reported material exception yields a semantic abstention, including when the model submits YES or NO alongside it. The original reply remains replayable. The model still judges the effect of the exception on the question.

# Unreleased - affirmative source support in direct policy QA

- Opt into `answer-specific-policy-qa-prediction-v2` with `prepare_prediction(..., protocol=PREDICTION_PROTOCOL_V2)`. A single response chooses YES, NO or abstain and cites decisive grounds for the exact question. NO requires an applicable negative rule, a reported failed prerequisite or explicit exhaustive exclusion. Missing facts, examples and source silence call for abstention when material.
- Validate answer and support-kind compatibility, source-rule citations and the decisive observed fact required for reported-condition claims. These checks validate the evidence structure. Semantic support remains a model judgment. V1 remains the default, and existing challenge contracts can replay V2 predictions.

# Unreleased - explicit unresolved readings in policy-QA challenge

- Opt into `answer-specific-policy-qa-challenge-v2` with `prepare_challenge(..., protocol=CHALLENGE_PROTOCOL_V2)`. A target ambiguity can pair a supported YES or NO with an unresolved reading. Each reading cites the ambiguous question wording and applicable policy. The unresolved reading identifies a missing prerequisite and its effect on answerability.
- Require distinct readings and different outcomes. The reviewer must preserve explicit scope and use the existing material-gap criteria for a single reading. The shared reducer checks the versioned request and raw reply before retaining the prediction or abstaining. V1 remains the default replay contract.

# Unreleased - explicit defeasible policy-QA prediction and challenge

- Add a separately named empirical evidence standard that answers the complete supplied policy question without requiring a source graph. Reasoning defaults and uncertainties remain visible; unreported alternatives and unavailable formal entailment alone do not veto a prediction.
- Require an independent answer-specific challenge with cited, component-bound findings for contradictions, unsupported decisive premises, target changes, necessary case-fact gaps and missing target rules. Reduction retains the original polarity or abstains; it never substitutes a reviewer answer. These semantic assessments are fallible and do not confer proof or publication authority.
- Keep replayed native proof status and actual private historical baselines separate. Score direct versus challenged predictions on a complete closed cohort, including wrong conversions, lost correct commitments, operational failures and unknown-control releases; require a frozen error budget before expansion. Existing strict protocols and historical results are unchanged.

# Unreleased - source-bound primitive materiality witnesses

- Add a Boolean materiality witness contract with source-qualified primitive identities, an explicitly registered target-bound rule graph, and an independently retained trusted digest. Two hypothetical completions must preserve reported facts, change only a minimal declared set of unknown primitives, satisfy source constraints, and derive opposite graph outcomes with Z3. Targets, derived rules, new permissions and unregistered outcomes cannot be supplied as completion assignments.
- Add source-gap review V3 and opt-in counterproposal V5 using the shared V4 collection/reduction code. The graph or its explicit absence is frozen before review; model identity is bound by code without asking reviewers to return hashes. Missing or invalid materiality evidence never authorizes a binary answer; scope, native review, overlap and final retain-or-abstain gates remain mandatory. V4 defaults retain their existing contract.
- Preserve original first-response bytes and expose graph-relative checks separately from semantic truth: source authoring and graph completeness still require independent qualification. No graph is inferred from an applicability list, and no historical response is adapted or rescored. A separate empirical prediction standard is not introduced by this change.

# Unreleased - V4 exact-target source-gap necessity review

- Add `answer-specific-target-bound-source-gap-review-v2`. A `missing_necessary_rule` now requires a structured necessity derivation that ties the alleged rule to the exact frozen target, explains why the supplied source is insufficient, distinguishes the dependency from exhaustive closed-world demands, and fixes its quantifier scope to `exact_frozen_target`.
- Require code-owned pairwise `gap_relationships` for every proposed finding pair. A pair marked `same_dependency` cannot receive inconsistent gap kinds; shared subjects with genuinely distinct dependencies remain representable only with an explicit distinction. This prevents one hypothetical route from being dismissed as nonmaterial and silently reintroduced as a blocking gap.
- Wire the separately versioned V4 counterproposal exploration to the V2 source-gap contract while preserving V3 scheduling/release gates, native caveat validation, source citations, no-retry capture, original target identity and final abstention behavior. No live model campaign or historical rescoring is performed.

# Unreleased - V4 schema-visible native consistency

- Add the separately versioned `json-schema-2020-12-native-caveat-consistency-v1` presentation profile for V4 native reviews. For each sealed fact/notice identity, `contextual_procedural_note` now excludes `answer_changes` and `unresolved` in the published JSON Schema, matching the existing native runtime guard.
- Publish the same role/effect rule in request guidance without normalizing, retrying or relabeling replies. Substantive caveat roles keep their existing predicate-specific evidence requirements, and `unresolved_source_role` remains able to represent an unknown unresolved source role.
- Keep V1/V2/V3 counterproposal contracts, native release gates and source-gap rejection unchanged. Add provider-free schema controls for both observed forbidden effects and coherent allowed role/effect combinations.

# Unreleased - V3 advisory paired-counterproposal scheduling

- Add a separately versioned `answer-specific-abstention-counterproposal-v3` exploration contract. Both structurally valid, target-preserving YES and NO hypotheses are frozen and sent to native and target-bound source-gap review even when the generator marks either slot `unsupported` or endorses `abstain`.
- Preserve generator slot assessments, assessment reasons and model endorsement as immutable diagnostic metadata only. They have no scheduling or release authority. The response budget remains five total replies per case: one paired generation plus four independent reviews, with the existing first-reply/no-retry capture contract.
- Keep the native and source-gap validators and final retain-or-abstain gates unchanged. Exactly one independently retained candidate may release; contradictory survivors, no survivors, required unresolved judgments, malformed replies and review-stage failures still abstain. V2 remains byte-stable and no live model campaign or historical rescoring is performed.

# Unreleased - V2 shared subject-bound premise presentation

- Add an explicit `reviewed-subject-bound-premise-v1` opt-in profile that presents one sealed reviewed premise view to independent source reference and every native V2 continuation stage. The view binds the original public input, literal target, plan, evidence, context review, basis and new public digests while preserving the existing native validators and release gates.
- Carry the reviewed hypothetical subject scope, reported statement, exact retained source-document quote context and context-review provenance without claiming an institutional parser, authenticated identity or semantic truth. The profile states that the clarification Boolean does not assign truth to source predicates, eligibility thresholds or the final answer.
- Preserve all default V2 basis and native request hashes, the existing source-reference request hash, schema-presentation profile identities and old capture compatibility when the new profile is absent. Unknown residency and other answer-material uncertainty remain blocking under the existing materiality gates. No live model campaign or historical rescoring is performed.

# Unreleased - V2 source-reference assessment-basis alignment

- Add an opt-in independent source-reference presentation that binds the exact reviewed V2 `assessment_basis`, basis-record digest, public input, literal target and citation catalog without changing the source-review response schema or legacy/default request construction.
- Present supported quote-only evidence as a reviewed, subject-bound reported observation under `supplied_snapshot`, including exact quoted spans and the reviewed statement while retaining empty typed observations, `source_authenticity_verified=false` and `semantic_truth_verified=false`. External-verification, conflicting-evidence, misbound-target/public and quote-integrity controls fail closed.
- Keep native release/materiality gates, original failed references/raw replies and legacy request hashes unchanged. The source-reference guidance explicitly distinguishes supplied hypothetical premises from authenticated real-applicant facts and supplies no expected YES/NO label.

# Unreleased - V2 target citation-domain schema presentation

- Add an explicit `json-schema-2020-12-citation-domains-v1` profile for V2 fact-completion target requests. It constrains policy citations to `policy_text`, target-question citations to `question`, and optional context citations to `question` or `scenario`, preserving catalogue order and adding schema-level duplicate rejection to match native validation.
- Keep legacy/None and `json-schema-2020-12-v1` request behavior byte-stable. Only the target stage advertises the citation-domain profile; later stages continue to declare the existing JSON Schema presentation profile, and native response parsing and validators remain unchanged.
- Fail closed on malformed citation catalogues or unexpected target schema shapes before dispatch. Add provider-free controls for wrong-domain, foreign and duplicate IDs, empty optional context, frozen-target preservation, immutable native requests, profile/session binding and exact legacy request hashes. No live model calls or historical rescoring are performed.

# Unreleased - V3.5.1 code-owned empty-override metadata

- Remove reviewer-authored override bookkeeping when a code-owned exception contains zero override predicates. The V3.5.1 response contract requires those fields to be omitted and native code derives the exact empty override fact set, `not_applicable` status, reason and policy provenance.
- Do not require a question/scenario citation for a nonexistent override assessment. Preserve the strict policy-plus-context requirements for every real override predicate and reject attempts to model-author N/A bookkeeping for an empty override set.
- Keep the V3.5.0 target time/layer anchor and all V3.4.9 request/replay semantics unchanged. Add focused regressions for empty override derivation, model-authored N/A rejection and unchanged real-override validation.

# Unreleased - V3.5.0 target time/layer anchoring

- Add a separately versioned target contract that preserves the frozen literal target while classifying its temporal basis as attended/completed hours, cancelled scheduled hours, or explicitly unspecified. The contract records the exact frozen time text and never rewrites an unspecified target into a narrower period.
- Derive the applicability claim layer in code from the frozen target answer mode. The source-applicability author no longer chooses claim_layer; the derived layer and frozen temporal basis are published into the source-authoring request and source frame before proposal generation.
- Bind the original proposal/review lane to the exact target contract while leaving V3.4.9 requests, validation and replay semantics unchanged. Add provider-free controls for layer derivation, all three temporal states, source-frame propagation and tamper rejection.

# Unreleased - V3.4.9 clear diagnostic semantics and blocker reporting

- Separate reviewer-authored semantic comparability from code-derived diagnostic value relation. The reviewer no longer returns aligned/reversed; code derives only equal/opposite/nonbinary after comparability is established, and that mechanical relation is diagnostic rather than a semantic-equivalence claim.
- Keep unresolved semantic comparability blocking while allowing explicitly non-equivalent or polarity-reversed diagnostics to coexist with an independently supported literal-target truth. Preserve target-layer, scope, branch materiality and compound-correspondence guards.
- Return stable native blocker IDs and kinds for schema errors, contract defects, semantic/materiality rejections and retain/reject gate inconsistencies. Add controls for equal-NO diagnostics, negated/opposite targets, non-equivalent layers and fact-specific blockers. No live evaluation or historical response adaptation is performed.

# Unreleased - V3.4.8 decisive negative branch materiality

- Add a narrow branch-specific materiality path for NO candidates. Unknown ordinary positive-route prerequisites can become nonblocking only when an independently source-grounded denial branch is established, all exception activators are predicate-specifically true, applicable overrides are false, alternative entitlement bases are covered, and both counterfactual values of the ordinary fact leave the literal NO unchanged.
- Keep unknown exception activators/overrides, unmatched candidate uncertainties, other substantive conditions and unresolved alternatives blocking. Do not infer a denial from silence or from an unestablished positive-route prerequisite.
- Add controls for the activated training-hours denial route, unknown overrides, unresolved alternatives, asymmetric counterfactual materiality and YES candidates that cannot borrow the negative-branch mechanism. No broader policy evaluation is performed.

# Unreleased - V3.4.7 typed compound uncertainty correspondence

- Replace legacy candidate-to-single-source links with a typed mapping for every candidate-authored uncertainty. Preserve the candidate uncertainty bytes while representing atomic, conjunctive and disjunctive source correspondence explicitly.
- Permit exception materiality delegation only for a source-cited supported-complete mapping that names one code-owned exception and exactly matches its activation predicate set and logical structure. Omitted conjuncts, extra predicates, AND/OR substitution, mixed exception IDs, ordinary/override substitution and residual uncertainty remain blocking.
- Preserve V3.4.6/V3.4.6.1 request/replay semantics and source frames unchanged. Add adversarial controls for complete versus partial compound correspondence without running another live evaluation.

# Unreleased - V3.4.6 atomic source conditions and activation evidence

- Preserve false-conjunct and inactive-override materiality through exact candidate correspondences; prevent interpretation gaps from borrowing source-exception roles. Reconstruct source requests canonically and publish citation, role and exception-ID domains before dispatch.

- Add a candidate-blind V3.4.6 source-applicability frame that separates ordinary prerequisites, atomic exception activators and exception overrides before proposal generation. Code assigns stable condition, predicate, uncertainty and exception identities; the source author no longer returns one composite condition for activation plus override semantics.
- Add a V3.4.6 review contract that preserves those code-owned source roles and requires per-predicate scenario evidence. Generic related context is recorded separately from predicate-specific activation; conflicting or partly activated exceptions remain blocking, while a wholly unreported exception may use the existing narrow defeasible treatment.
- Make unknown overrides conditional on exception relevance: an unreported or affirmatively inactive exception does not become blocking solely because its override is unreported, while activated or genuinely ambiguous exceptions retain strict override uncertainty. Preserve V3.4.4/V3.4.5 protocols, frozen results and model-call topology. No broader live evaluation is performed.

# Unreleased - V3.4.5 defeasible exception/default materiality

- Require all activation facts to be unknown for an unreported exception. Preserve candidate uncertainty provenance while permitting a separately cited exact-fact correspondence to an existing source exception to share its materiality treatment; unrelated uncertainties and uncertain correspondences remain blocking.

- Add a separately versioned defeasible-review arm on top of V3.4.4; strict V3.4.4 uncertainty semantics remain unchanged. Type ordinary prerequisites, exception activations, exception overrides, other source conditions, interpretation gaps and candidate uncertainties without allowing candidate-raised uncertainty to be relabelled as a source exception.
- Require each exception assessment to cite the ordinary/default rule, the source rule defining the exception, activation facts and any override facts. Only an unknown answer-changing exception activation classified as merely unreported may become nonblocking, and only when both default and exception rules are supported. Genuine ambiguity, unknown prerequisites, candidate uncertainty and unknown overrides remain blocking.
- Add provider-free controls corresponding to ordinary supervised work, explicitly activated exception status, a separately reported override, and genuinely ambiguous exception membership, while preserving positive and negative literal-target controls. No live model calls or historical rescoring are performed.

# Unreleased - V3.4.4 literal-target truth separation

- Keep V3.4.3 proposal scheduling byte-stable and version only the independent review contract. Add a separately cited literal-target truth value and explicit relation to the selected rule/applicability/outcome diagnostic. Candidate retention now compares the unchanged answer only with the exact proposition truth, never directly with rule existence.
- Preserve target-layer, scope, decisive-rule, fact-materiality and negative-alternative checks. A defective layer still blocks release even when the literal proposition assessment matches the candidate; diagnostic polarity must be internally coherent when declared aligned or reversed.
- Add provider-free positive/negative controls where a governing rule exists under either literal answer, plus undetermined-truth, wrong-polarity and layer-weakening controls. No live model calls or historical rescoring are performed.

# Unreleased - V3.4.3 original-target-first scheduling and layered applicability

- Preserve missing facts from exact-original interpretation rows in the canonical lane and independently check whether the assigned applicability layer preserves the target before retaining a candidate. Add wrong-polarity, layer-weakening, cross-candidate review and missing-original controls.

- Keep the closed V3.4.2 reading-proposal protocol unchanged and add an additive V3.4.3 path that always reserves one independently reviewed proposal for the exact frozen canonical target, even when interpretation preference is ambiguous.
- Replace whole-case reading overflow with bounded scheduling: the original target is scheduled first, scoped alternatives consume only the remaining proposal budget, and unscheduled readings remain explicit capacity-limited records rather than operational failures. Exact-original duplicate readings are covered by the canonical lane rather than double-dispatched.
- Reuse the candidate-blind V3.3.3 source-applicability frame for the original target and apply one layered review contract to every scheduled lane. Rule/route existence, present individual applicability, and successful/granted outcome are separate; code-owned source conditions, interpretation missing facts and candidate uncertainties share one review inventory.
- Classify unknown facts as Boolean-answer-changing, procedure-only, outcome-only, answer-invariant or unresolved. Candidate omission cannot erase source-derived facts; later-outcome uncertainty does not automatically block a weaker permission/route answer, while actual-outcome targets remain blocked by unresolved outcome-material facts.
- Add provider-free controls for ambiguous preference with a decidable original target, overflow without original-target loss, duplicate exact readings, individual-vs-general route applicability, procedure-only date uncertainty, permission-vs-future-outcome separation, source-fact omission, and scoped answers that must not become the original primary by implication. No live model calls or historical rescoring are claimed.

# Unreleased - V3.4.2 reading-specific proposals and independent revalidation

- Bind each retained review to the exact candidate response, review candidate-added uncertainties, check route-existence modality, hide prior materiality judgments, and preserve primary operational failures separately from abstention. Keep generated fixture results local and record zero actual model calls for offline replay.

- Keep V3.4/V3.4.1 byte-stable and add a separate opt-in arm that generates one source-cited answer for every viable preferred/plausible reading, including source-author-unresolved readings. Scope/mode mismatches remain rejected; uniqueness and source-definiteness are no longer pre-generation gates in the new arm.
- Preserve contextual preference as metadata while withholding the prior `support_status` from generator requests. Each binary reading proposal gets an independent, non-replacing source review covering decisive rules, reported facts, exact scope/modality, missing-fact materiality, negative alternative bases and permission-versus-outcome strengthening.
- Keep retained scoped answers, model abstentions, review rejections and operational failures distinct. Expose resolved readings and unresolved alternatives without collapsing ambiguity, and keep the empirical preferred-reading Boolean projection separate from reading-specific coverage and same-target claims.
- Add a frozen six-case bounded contract comparison and scorer. The authored offline fixtures exercise accounting and contract behavior; their generated output stays local and is not live-model quality evidence.

# Unreleased - V3.4 interpretation-aware target selection

- Add an opt-in V3.4.1 source request that advertises existing preference-count and citation-domain constraints before dispatch. Preserve V3.4 default request bytes and native rejection rules; no failed reply is repaired or silently accepted.

- Reject duplicate readings that differ only in citation provenance, and keep scope/mode mismatches in a separate rejected-reading catalog rather than presenting them as qualified alternatives.

- Keep the V3.3.3 source-applicability frame opt-in and unchanged; no broad applicability rollout is introduced.
- Add a candidate-blind, polarity-free interpretation qualification before generation. It preserves the frozen original target while separating one contextually preferred reading, plausible alternatives, and scope/mode mismatches as versioned propositions.
- Record actual missing facts per reading with answer-changing, answer-invariant, or unresolved effect, and allow a reading to be source-definite only when no unresolved fact can change that exact proposition. The interpretation reviewer never returns YES/NO, labels, scores, arms, or candidate answers.
- Add an opt-in interpretation-aware generation bundle. It dispatches only for one source-definite preferred reading, keeps competing readings as separate audit metadata, and retains abstention without a model call when meaning is genuinely ambiguous or the preferred reading remains source-unresolved.
- Preserve the original target and historical request/replay contracts; a changed selected reading is explicitly a versioned end-to-end treatment, never a same-target repair or recovery. Add controls for route-vs-outcome scope, the exposed adoption-style diagnostic, genuine ambiguity, answer-material missing facts, duplicate-reading rejection, candidate target immutability, and legacy byte stability. No new empirical coverage claim is made.

# Unreleased - V3.3.3 source-qualified applicability frame

- Preserve exact source-qualification reply bytes for replay, reject substituted public inputs or citation catalogs under original target hashes, and qualify noncanonical JSON and omitted-default responses.

- Add a candidate-blind source applicability qualification between literal-target binding and answer generation. It binds claim layer, source-substantive conditions, citations, and code-owned stable applicability uncertainty IDs before any candidate answer or review exists.
- Add an opt-in V3.2.1 literal-answer request that carries the exact qualified frame and frame hash into candidate generation; legacy V3.2 answer requests remain byte-compatible.
- Add V3.3.3 revalidation that consumes only the pre-candidate source frame, fixes the reviewer-visible claim layer and condition inventory, keeps `conditional_route`, `present_eligibility`, `rule_or_type`, and `actual_outcome` distinct, and rejects categorical claim support that conflicts with an answer-changing unresolved fact.
- Preserve the same source-qualified frame and stable `aNNN` identities through reconsideration and confirmation without rebinding them to a revised candidate uncertainty inventory.
- Add regressions for candidate blindness, non-copying of target `explicit_conditions`, source citation requirements, stable condition/uncertainty identities, frame-bound candidate requests, reviewer immutability, rule/type versus actual-outcome separation, and confirmation replay. No new empirical TP/TN or abstention-recovery claim is made.

# Unreleased - V3.3.2 conditional-route applicability audit

- Add an opt-in V3.3.2 revalidation contract that separately records support for a frozen conditional route and proof of present eligibility, with an exact code-owned catalog of the target's explicit conditions.
- Require a caller-bound claim layer, separately specified antecedents or case requirements, and fixed links to existing uncertainties; reviewers cannot reclassify the question or relink unrelated uncertainties to suppress material findings. Reconsideration confirmations preserve the frame and rebind inherited uncertainty IDs.
- Keep condition satisfaction and its linked uncertainties visible without treating missing present-eligibility facts as a reason to withdraw an otherwise supported conditional-route answer; present-eligibility targets continue to treat those uncertainties as answer-material.
- Preserve V3.3 and V3.3.1 request/replay bytes unchanged, and version the matching reconsideration contract so conditional-route revisions retain their antecedent conditions rather than strengthening the target.
- Add regressions for the conditional-route positive control, opposite route support, present-eligibility uncertainty, exact condition coverage, invalid uncertainty links and unsupported present-eligibility claims. No historical target or score is changed.

# Unreleased - V3.5 repair authorization and explicit selection

- Preserve V3.4 reconstruction unchanged while refusing repair dispatch for narrowed-field allegations that implicate only supported commitments; keep those findings as review concerns on the empirical parent.
- Publish disjoint machine-visible binary-repair and withdrawal response branches. A withdrawal carries no edit fields and is a recommendation until a separate selection policy explicitly applies it.
- Separate ordinary prediction, proposed repair/withdrawal, source qualification and final selection. Binary repairs require a separately frozen, native-valid V3.3.1 review with bound target/source lineage before replacement; review concerns remain visible without vetoing empirical predictions, and retained parents gain no semantic certification.
- Add same-denominator selection metrics for repair opportunities, withdrawals, replacements and repair operational failures, including explicit correct-to-wrong and abstain-to-wrong detection. No new live model calls or rescoring are performed.

# Unreleased - V3.4 selective source/scope repair

- Add one reference-blind repair path that opens only for a concrete V3.3.1 target-narrowing or unsupported-commitment finding; ordinary abstention and unresolved review alone do not trigger repair.
- Freeze the literal target, observed facts, supported grounds, ground shape and uncertainty inventory; permit at most two audit-implicated non-observation ground edits plus an authorized rationale correction, with polarity changes requiring a concrete ground edit.
- Keep the repair output empirical and non-certifying, allow withdrawal to abstention, and add transition accounting that separates correct recovery, new wrong binaries, correct losses and binary-to-abstain changes. Forced binary estimation remains a separate experimental path.

# Unreleased - V3.2 bounded local claim repair

- Add one restricted local correction and one independent review, preserving literal target, polarity, observed facts and parent lineage; never release an unreviewed candidate or silently resample an abstention.
- Allow one exact source-qualified compound-condition replacement so an invalid restriction can be removed while preserving legitimate conjuncts; reject wholesale deletion or arbitrary weakening.
- Add an append-only two-slot collection runner with exclusive reservations, first-response freezing, explicit transport failures and deterministic terminal replay.
- Require total-model consistency for residual derived predicates in fact-only counterexamples; retain unsupported certificates as visible, unproven findings rather than hard vetoes.

# Unreleased - V3.2 fixed-policy counterexamples

- Add source-bound fact-only completion certificates with ordered opposite derivations, full frozen-rule consistency checks and visible unproven findings. Preserve all previous answer-review protocols.
- Prevent failed counterexamples from becoming target vetoes while retaining independent target defects, genuine source gaps and source-supported fact-sensitive blockers.

# Unreleased — Refine answer-specific review after E1 V2

- Add a separate V3.1 atomic challenge wire format: code derives mechanical blocker identities, component sets and claim copies from keyed uncertainty assessments and per-issue materiality. Preserve the original V3 contract and raw-reply validation.
- Bind review/recovery reduction to the exact parent, preserve resolved literal YES propositions, and separate unresolved references from uncertainty controls and operational predictions.
- Add source-only literal-target qualification and separately bound reference-polarity metadata. Preserve original labels while recording aligned, reversed, or unresolved literal references; model answers never participate in target selection.
- Add additive V3 proposal/challenge contracts with explicit mode, quantifier, time, scope and conditions. Reviewers author atomic issues once; code derives scope judgments and requires claim-preserving evidence for decisive source gaps or defeating completions instead of applying a global uncertainty veto.
- Add bounded first-pass-abstention recovery with one candidate and one independent validation call, no retries, exact claim-frame preservation, and literal-question binding for new conditions.
- Add a frozen failure-mix development gate tied to qualified references, equal logical arm budgets, and separate metrics for correct gains/losses, retained/removed errors, clean control abstentions, and operational attrition. Frozen V1/V2 requests and E1 evidence are unchanged.

# Unreleased — Add answer-specific paired review research path

- Add explicitly selected V2 target provenance: code binds the complete question/scenario, while interpretation citations are optional contextual support. Preserve V1 requests and strict results, source-rule/observation citation domains, and independent semantic target review.
- Tag V2 paired requests and runs separately; expose remaining citation-domain requirements in the model-facing contract. Input provenance grants no semantic or publication authority.

- Add strict source-cited common proposal and answer-specific challenge packets with a deterministic retain-or-abstain reducer. Keep evaluator labels outside model requests and keep empirical prediction separate from native/formal authority.
- Add optional replay-bound adapters for the existing reviewed-source-case and primitive V5 native paths. Recognized malformed/foreign evidence is an integrity failure; absent or unsupported evidence cannot fabricate formal qualification.
- Add an append-only two-wave paired runner/scorer with first-response capture, sealed phase boundaries, no retry/fallback, complete terminal denominators, exact shared-call accounting, uncertainty-control metrics and deterministic policy-cluster bootstrap. Existing V3/V4/V5 protocols and historical results remain unchanged.

# Unreleased — Give source dependencies one identity and explicit pending claims

- Add an explicitly selected V5 preservation and observation path with one discriminated finding collection for ordinary blockers and named source dependencies. Keep V2/V3/V4 request, reply and replay contracts unchanged; no old failure is adapted or rescored.
- Add `pending_source` claim assessments with an explicit preserved non-dependency judgment and exact dependency links. Project pending claims to V2 unknowns and clear only their exact blockers after every linked, bound and cited adjudication reports `cannot_weaken_bound`.
- Keep plain unknown/not-preserved claims, ordinary blockers, missing or foreign material, concrete overrides, quantity-role failures and observation failures blocking. Preserve negative-only release and disabled candidate dispatch; no empirical coverage or precision gain is claimed.

# 0.12.35 — Merge quantity-role classification into preservation review

- Add a one-call V4 preservation path whose single independent response covers V2 preservation fields plus source-side quantity-role classification. Code still owns canonical bindings and the transfer matrix; the response is projected through the unchanged V2 preservation and role validators.
- Project structured `needs_source` items as hard V2 blockers and clear only the exact generated blocker after a separately frozen, citation-bound `cannot_weaken_bound` adjudication. Other preservation failures, concrete overrides and unknowns remain blocking.
- Add a V4 structured-observation release gate and regressions for completed-age reference time, puppy-inclusive counts, exact reserved duration, default-vs-minimum uncertainty, and actual-use/requested-duration rejection. Historical V2/V3 schemas and replay paths remain unchanged.
- Cache replay JSON-schema templates used by the source and preservation validators while returning fresh scoped-schema copies. This removes repeated schema-generation cost without changing request, schema, binding, or replay hashes.

# 0.12.34 — Bind external source dependencies before preservation adjudication

- Add a structured `needs_source` freeze that names the external instrument, binds the precedence trigger to source citations, derives affected primitive bounds from code-owned claims, and records the exact missing applicability fact.
- Freeze one exact primary-material snapshot per finding and bind later adjudication to that material, target and finding. Only a cited `cannot_weaken_bound` result clears the dependency; concrete overrides and unknown outcomes remain blocking.
- Keep primitive-preservation V2 and all historical schemas/replays unchanged. The new adjudication is negative-only and cannot create positive release authority.

# Unreleased — Executable source-frontend preflight

- Add separately selectable quantity-role review V2: classify source meaning before code checks transfer, retaining role-review V1 replay. Preserve whole-source fidelity review and prevent actual-use bounds from authorizing reservation/request denials.
- Complete canonical typed measurement authoring and pre-authoring target-role bindings; check standalone role-review source/target/catalog/claim lineage and reject ambiguous multi-duration transfer. Verify sealed observation targets during V3 decision replay and exercise real solver/release/replay paths alongside isolated gate tests.
- Add an independently reviewed quantity-role binding for primitive necessities and a V3 preservation/observation gate. Requested duration, reserved interval and actual use are distinct semantic roles; code permits only sound role transfer under the frozen exact-request/minimum-coverage relationship. Actual-use duration never silently becomes a reservation/request bound, and lower reservation-slot minima do not become minimum-demand requirements. Preserve V1/V2 schemas, historical scores and frozen pilot evidence.
- Add a separately versioned canonical typed-measurement binding before primitive authoring. Freeze representation, canonical unit, subject, reference time and physical domain in code; validate author output exactly; lower only after validation into the unchanged V1 primitive kernel. Add a mapping-only legacy diagnostic that can measure literal-unit losses without authorizing release or rescoring historical runs.
- Add separately versioned primitive-preservation review V2 with complete per-claim uncertainty-effect coverage, code-owned counterexample obligations and a negative-only structured-observation adapter. Preserve V1 validation and recorded failures. Add pre-authoring exact-request/minimum-coverage quantity-target bindings with replayed source lineage; never retrofit quantity semantics onto existing proposals.
- Add a separate source-first primitive-necessity protocol and structured-observation gate. Compile only independently reviewed integer bounds and physical domains with code-owned target identities; keep native acquisition-graph validation unchanged. Reject invalid age/count domains, identity collisions and positive release.
- Add a separately sealed source-authoring wire schema that exposes native predicate-role, exception-link and acquisition-relation requirements before dispatch. Validate original replies without rewriting them; retain unchanged V3.6 materialization and independent source review.
- Add a separate negative-only preserved-necessity proof and structured-input path. A fresh independent review must preserve nominated original primitive feasibility necessities and quantity domains across every retained gap; all other policy rules and routes are omitted. Bind replay and weakened-theory witnesses explicitly; never authorize positive answers or candidate dispatch.
- Add separately versioned V3.6 guarded-route conditional requirements with exact native equivalence, preserved gap/quantity lineage, and fresh source/effect review. Reject unguarded sibling bypasses, collapsed unknown guards, vacuous plans and unbounded solver budgets; preserve typed numeric preflight and historical proof branches.
- Harden V3.5 lowering against contextual definition assumptions and grant gaps linked through requirements; require real unresolved policy guards, preserve complete-grant source kinds, and include lowering/quantity evidence in separately versioned effect reviews.
- Add a prospective V3.5 source-contract lowering stage without changing frozen V3.4 materialization or the native V3.3 inventory schema. Lower only exact cited unconditional derived-Boolean route constants, freeze before/after lineage, require native solver equivalence under retained definitions, and bind independent review to the outer lowering request.
- Add explicit source/target-bound quantity roles for total party size, accompanying guests and ticket quantities. Derive domain rules in code, reject invalid total-party zero as input-domain failure, and keep legacy count semantics untouched.
- Reject complete enabling relations that coexist with unresolved sufficiency gaps; support conservative necessary-only gaps with explicit derived policy state. In the V3.5 direct case path, recognize only exact linked duplicate complete-plan grants while retaining the block on separate action constraints. No new live source/model calls are performed.
- Include complete source evidence in direct effect-review requests and reject unsupported prerequisite criteria or separate action constraints before ordinary case proofs. Bind the legacy proof protocol during replay and document the direct reviewed-context path.
- Generalize structured source-case qualification to normally reviewed V3.4 inventories: replay the frozen author/review lineage directly, bind optional gap-effect reviews without requiring a failed-review correction artifact, and reuse the native proof/observation gates while retaining V1 corrected-source replay and blocking unknown/override effects.
- Add review-driven semantic correction with exact parent replay, preserved source rules and retained gaps; require fresh source/effect review for conditional native case proofs. Compose those proofs with native observation qualification for explicit structured inputs, preserving uncertainty and abstaining on unresolved answers, unbounded effects or unqualified source meaning. Existing global admission and candidate dispatch gates remain unchanged.
- Add a prospective V3.4 source-authoring bridge that removes mechanically redundant requirement/guard and acquisition input reference lists from model output, derives them from the typed executable AST, validates the unchanged V3.3 native `Inventory`, and freezes raw-response/request/native-inventory lineage before independent semantic review. Frozen V3.3 responses and validators are not repaired, relaxed, or relabeled.
- Add a separately versioned scoped V3.3 frontend with fact requests, policy-meaning gaps, program/stage ownership, cited exception links and explicit alternative coverage. Vocabulary readiness preserves unresolved issues without granting candidate dispatch or answer release. Policy issues may affect several stages; their affected scopes are derived from explicit links. V2 and frozen V3/V3.1/V3.2 results are unchanged.
- Distinguish observations, controllable acquisition actions and realized results. Require cited directional acquisition relations, compute Boolean action feasibility without assuming issuance or alternative exhaustiveness, and show operative/contextual scopes in independent review requests. Enforce nonnegative count domains and explicit primitive observations before dispatch, and preserve mandatory source/domain constraints when collecting native initial formulas. Source meaning and any additional candidate rules still require qualification.
- Allow branch-local eligibility with shared acquisition outcomes and independently necessary availability conditions; never insert every alternative route into global necessity. Reserve the fixed output in the source-authoring schema and reject source/output collisions before review.
- Add a lightweight native `FormulaReply` authoring schema for prospective source admission; preserve the historically hash-pinned solver-first benchmark and verify schema parity with its original exports.
- Add a fail-closed source frontend that parses neutral skeletons through the actual native schema, binds source/initial/registration bytes by SHA-256, reconstructs the frozen query in code, and calls a provider only after complete local preflight.
- Add provider-free regressions for the observed stray-`kind`/missing-`description` operator fixture and stale request/registration bytes; malformed parents consume zero dispatch calls.
- Discover the generation vocabulary from a cited source inventory before freezing it. Source predicates are typed fact/derived bindings; prerequisites, alternatives, exceptions, definitions and constraints bind exact executable references and source citations.
- Require an independent source review to cover every predicate and requirement before admission. Explicit source gaps, missing coverage and review findings block generation instead of being treated as ordinary uncertainty.
- Remove the candidate query from the source-authoring schema entirely. Compile the fixed query from the target-to-output binding in code, compile unconditional applicability to `true`, and reject conditional guards that reference anything except factual source predicates.
- Keep V2 initial generation requests limited to public policy/question/scenario text, typed declaration meanings and the fixed query. The prospective scoped protocol also forwards reviewed source constraints and code-derived mandatory rules; independent review findings and reference answers are not forwarded.
- Add a code-derived independent-review request with exact schema lineage, a provider-neutral source-admission pilot controller, and provider-free qualification controls for alternatives, exceptions, missing facts and source gaps. No fresh live batch is claimed.

# Unreleased — Proof-backed source-issue relevance

- Add `frozen-source-condition-contract-v2` as an additive successor to V1. Missing-source issues are first-class and blocking by default; unknown effects and possible overrides cannot be cleared by a textual `irrelevant` label.
- Permit nonblocking treatment only through an exhaustive executable alternative set with answer invariance, or a source-audited additional-necessary-condition restriction whose preserved condition is solver-proved decisive for a categorical negative. V1 unresolved interpretations remain blocking.
- Add the V4.2 development release path in `commitment_repair_v41.py`; its certificate retains the original source issues and every derived relevance proof alongside the existing mathematical and source-observation qualifications.
- Add provider-free controls for the categorical-exclusion recovery mechanism and genuine source gaps. The stopped run's exact c01-c08 bytes are not present in this repository, so no exact historical replay or new live comparison is claimed.

# Unreleased — Typed V4 authoring and source-observation qualification

- Bind every new V4.1 repair request to the established `counterexample_recovery` typed reply family, version and exact JSON schema. Retaining edits keep `defect_kind=none` and cannot rewrite the uncertainty ledger; correcting/withdrawing edits require an existing non-`none` defect kind and evidence. Materialize existing scope guards before native assessment while preserving raw first-response bytes. Historical V4.0 jobs remain pinned to commit `8e697d6` and their original schema.
- Add a separately sealed source-observation contract for scenario-owned facts. Check observation-ledger consistency, explicit entailed facts, two-sided possibility for genuinely unknown predicates, and required primitive uncertainty independently of source-rule counterfactuals.
- Add care regressions that block hardening “approximately 30 hours” to a definite below-threshold observation, preserve the successful continuation rule shape, keep claim/award/temporary-reduction/future-continuation status unknown unless supplied, and distinguish current benefit receipt from future continuation.
- Extend the immutable offline regression runner to report typed-authoring, source-condition and source-observation results separately. No new model calls or exposed-cohort rerun are performed.

# Unreleased — Frozen source-condition release qualification

- Add a source-first contract sealed before repair dispatch, bound to the exact public input, frozen target part/mode, pre-repair parent, source quote IDs, predicate role/sort bindings, necessary conditions, admitted/refuted exception worlds and explicit unresolved interpretations. Nonempty applicability/world checks prevent vacuous guards. The contract remains a fallible cited hypothesis, not certified English truth.
- Add repair protocol V4.0 as an additive wrapper over V3.9. Preserve replay-valid native results under `mathematical_certificate`; issue a workflow release certificate only when the same child also qualifies against the frozen source contract. A mathematically valid YES/NO can therefore be withheld as `SOURCE_CONDITION_BLOCKED` without rewriting the old certificate.
- Add source-fidelity review V4 accountability: findings bind the fixed target part/mode, affected included commitment, and an executable source-condition/world-test ID or an explicitly unresolved source interpretation. Current-scenario uncertainty cannot excuse a defective universal included rule.
- Add provider-free reconstructed controls for litigation-friend target drift, the care ordinary/temporary-continuation exception boundary, disabled/inapplicable guards, source predicates introduced by repair, and petition chronology with an unknown result-return anchor. These are mechanism reconstructions, not replays of unavailable frozen pilot artifacts.
- Add a read-only exact-regression runner whose manifest distinguishes `exact_frozen` from `reconstructed`, hashes every fixture before/after, optionally replays the old mathematical certificate and performs zero live model calls. No new live mechanism pilot or exposed-cohort rerun is performed.

# Unreleased — Branch-aware source judgments

- Add a separately versioned source-only branch judgment schema for threshold-uncertain cases. Keep factual branch uncertainty distinct from unresolved policy meaning and preserve the v3 program-review contract.
- Require exact branch coverage, bound citations and request/catalog hashes. Derive determined, fact-undetermined and source-unresolved outcomes without forcing common routes across branches.
- Add offline controls for same-answer/different-route branches, mixed answers, unresolved policy scope, missing/duplicate/foreign branches, exact measurements and unchanged exact-hash rejection. No historical care-condition response is repaired or relabeled.
- Record, without registering or running, an official regulation-4 candidate boundary and balanced four-case pilot covering preservation, temporary-guard error detection and measurement hardening. The complete web source still requires an explicit frozen snapshot/hash before registration.

# 0.12.33 — Execute formula candidates before bounded SAT-guided calibration

- Add an independent formula compiler/evaluator with global consistency, both query polarities, witness checks, rule cores and factual-completion support. Query-component slicing and criteria completion are explicit experimental hypotheses; missing facts have no default values.
- Add a separate solver-first controller: recorded seeds execute immediately, identity/citation/source uncertainties are warnings, and one combined prompt can revise rules, primitive observations and the actual query. All outputs remain provisional; strict paths and kernel semantics are unchanged.
- Preserve exact request/pack bindings, raw first replies, invalid attempts and whole-cohort freezes. A malformed calibration retains an executable seed with the error visible. Score provisional predictions separately from verified commitments.
- Reproduce all 285 September recordings and 1,237 calls under both old and modern kernels. Independent diagnostics agree with all 164 actual primary kernel calls. Four old correct answers were lost to global inconsistencies, not an observed solver implementation mismatch.
- Compare 14 frozen methods on the same 106 unconditional items. The query-local September-formula experiment yields 22 TP / 5 TN / 3 FP / 1 FN, versus 19 / 3 / 4 / 0 originally. These adaptive provisional results do not certify English fidelity or a fresh conversion improvement. Conditional and other tasks stay separate. Pause the 0.12.32 pre-solver chain with all 728 first replies intact.

# 0.12.32 — Compile frozen claims and audit their governing source scope

- Interpret and freeze typed claims before source compilation. Independently check every rejected question; missing vocabulary and missing scenario facts are not rejection kinds.
- Compile compact claim modules from complete original sources, with evidence-backed exclusions and audits of all governing restrictions, alternatives, exceptions and headings. Audit findings bind asked target IDs. Unknown governing gaps remain blocking and every submitted rule stays in consistency checking.
- Retain signed modalities, necessary/sufficient direction, typed identities, primitive observations, consistency, witnesses and conditional-totality checks. Separate one structural correction per author from one semantic repair per claim, with no review/scenario retries.
- Register public-pack membership and nonresponse hashes, preserve first replies and exact-request lineage, separate author/reviewer roles, and verify a complete freeze before scoring. The paused 0.12.31 run remains intact. No improved model performance is claimed before measurement.

# 0.12.28 — Share executable source meaning and bind question dependencies

- Add a document-wide typed source program followed by a separate question binding. Derive source targets from catalog subjects and preserve all alternatives, explicit negatives, necessities, procedure/discretion force and nested exemptions through the existing checked compiler/kernel.
- Close query dependencies and unsupported-target relevance with complete source/question provenance. Unknown relevance stays blocking. Retain every supported formal rule; slice observations with additional consistency inputs instead of dropping unrelated constraints.
- Collect established structural diagnostics before one repair per source-program/question owner. Treat surplus primitive declarations as warnings while retaining missing-input errors. Preserve raw attempts and exact provider/model metadata; keep zero scenario retries.
- Diagnose legacy procedure/fact executable-facet conflicts source-wide. Permit cited revisions only for those diagnosed clauses, preserving all source units and original attempts; validate the effective catalog with the existing force/facet/governance checks. Support procedural factual governors and contextual primitive-card subjects. Reject conflicting multi-instance mappings.
- Reuse exact verified parent catalogs/program journals without overwriting frozen parents. Share the bounded executor, read-only public validator and freeze-before-scoring controller; preserve historical protocol defaults and proof semantics.
- Add generic possible-world controls and a reproducible blind qualification gate with nine source-program tasks for 15 items. Keep expected outcomes private until all outcomes are frozen. No new corpus accuracy result is claimed.

# 0.12.27 — Compile typed clause plans and validate public packs

- Replace model-written route/guard/owner/unit binding tables with typed source-clause meanings and primitive predicates. Derive catalog force/polarity, stable identities, transitive governing bindings, evidence/heading accounting and fact cards through the existing checked kernel path.
- Preserve necessary constraints, explicit negatives, discretion, source-exhaustive alternatives, global factual definitions and partial-observation conditional answers. Temporal antecedents require matching event/reference anchors; unsupported effects remain explicit gaps.
- Add public read-only contextual pack validation and operator-bound validation. Preserve raw invalid attempts and validation reports, allow one structural plan repair, and retain zero scenario retries.
- Align new diagnostic schemas with runtime owners. Keep query symbols out of primitive observations in the new protocol while preserving historical defaults. Separate errors from completed abstentions in the standalone summary.
- Reuse the shared journal/intake/freezing controller across protocols. Copy matching verified source catalogs and original attempt journals from a frozen parent. New standalone runs default to plans; historical runs and contracts remain available explicitly.
- Add independent possible-world and workflow controls. No dataset accuracy improvement is claimed before the new cohort is complete and frozen.

# 0.12.20 — Score conditional answers and freeze first-pass measurement

- Add ConditionalQA-compatible answer/condition metrics with polynomial assignment, exponential extra-answer discount and exact source-unit condition F1. Preserve strict answer/condition branch-set metrics separately. Validate against 256 synthetic controls produced by the original evaluator and retain its BSD license/provenance.
- Project proved residual guards to original source units without reference annotations. Exclude known prerequisites, preserve signed formulas, merge same-answer alternatives as disjunctions and report unmapped projections explicitly.
- Add a source-only frozen measurement runner for both original binary tracks. Fix conditional output mode for every item, disable semantic review, preserve model/settings provenance and never regenerate terminal items.
- Freeze request/prompt/response/intake/result artifacts before reading labels for scoring. Keep pending, error, abstention and conditional outcomes distinct; preserve unconditional TP/TN/FP/FN alongside separately reported conditional metrics.
- Add dependency-bound label-free offline task export/import and truthful not-run recording for disabled live providers. The 14 unanswerable and 128 other-answer items are explicitly outside the Boolean measurement cohort.

# 0.12.19 — Compile source routes and prove conditional answers

- Bind caller-selected answer form and exact actor/action/object/decision level in a question contract. Preserve raw HTML/Markdown heading parents and require explicit scope accounting.
- Compile source-backed sufficient/discretionary routes, shared necessary requirements, exceptions and separately certified exhaustive alternatives. Join governing restrictions before granting a head, preventing normative rules from manufacturing missing factual prerequisites.
- Check query support and route consistency before scenario grounding. Bound source support review to one attempt, detect semantic no-ops, and stop missing-information cases without another scenario rewrite.
- Return proved residual Yes-if/No-if branches with factual conditions, units, source evidence and existing-kernel verification. Require consistency for every factual completion inside each released condition and retain explicit coverage/truncation status. Preserve stated numeric bounds.
- Default the standalone CLI and new paired experiments to `source-routes-v1`. Keep paired first-pass measurement determinate and free of semantic repair; keep historical source protocols explicit and frozen checkpoints unchanged.
- Add exhaustive independent Boolean controls and a complete synthetic offline demo. No new ConditionalQA/model accuracy gain is claimed; official conditional answer/condition scoring remains a separate next step.

# 0.12.18 — Preserve evaluation semantics and audit proof support

- Reject flattened, conditional, multiple-answer and unanswerable inputs in new paired binary runs; require the original answerability flag and [answer, conditions] schema before writing a run or generating replies.
- Seal selected original annotations alongside labels. Add a lossless public/evaluator split and explicit unconditional-binary, conditional-binary, unanswerable and other-answer tracks.
- Add a provider-free cohort audit for blocker ablations, consistency-guarded factual-completion support in both polarities, initial/current generation comparison, and normative-dependent factual prerequisites. Fourteen exhaustive Boolean controls check the quantified support calculation.
- Correct README interpretation of historical first-label metrics. The 30-case repair is complete: four No and 26 abstentions under the frozen old projection; 13 items were conditional in the official annotations. No model-quality gain is claimed.
- Document the next missing compiler stages: conditional outputs, typed query/route contracts, source-supported proof paths, and repair routing before dependent rebuilds. Verifier semantics and stored translations are unchanged.

# 0.12.17 — Context-bound goals and bounded source-owned repair

- Resolve question references using cited context within the existing goal phase. The policy extractor receives the resolved goal without binding quotations or upstream diagnostics; scenario grounding still receives only scenario/vocabulary inputs.
- Replace new free-text issue lists with typed, phase-owned diagnostics. Missing facts remain logical unknowns. Historical string issues remain blocking and are never cleared by a heuristic migration.
- Permit exclusion of a cited, fact-scoped policy gap only when scenario observations alone prove its scope false. Unknown scope, circular policy reasoning and inconsistent observations cannot dismiss it.
- Report query symbols absent from policy rules without inventing synonym bridges or conclusions.
- Reuse the existing finite controller for source-owned repairs, persistent owner budgets, normalized no-op/cycle stops, candidate consistency validation and generation history. Stage goal/policy dependency rebuilds before promoting one atomic session snapshot.
- Add an isolated frontier CLI with whole-bundle preflight, bound receipts, immutable inputs/source/caps/budgets, independent duplicate-input tasks, and distinct provider errors. Initial legacy source replies can seed an explicitly adaptive repair run.
- Close the separate frozen 0.12.16 offline cohort: legacy and source both abstained on 30/30, with no errors or committed answers. The five conclusive source findings were blocked; they are not reported as recovered accuracy. No 0.12.17 model-accuracy gain is claimed.

# 0.12.16 — Fresh paired model comparison

- Add fresh legacy/source-first generation with common provider settings, output budget, disabled response caching, bounded transport attempts and no semantic retries. Counterbalance arm order and preserve independent phase payloads.
- Use a comparison-only JSON-object transport with local schema validation for both arms, including legacy diagnostic dictionaries; retain token caps and reject unsupported gateway parameters without an uncapped retry.
- Support both configured APIs and isolated offline frontier export/import. Bind replies and result files to frozen inputs and source identity; refuse edited intake, stale dependencies and adoption of external replies as fresh API generations.
- Report TP/TN/FP/FN/ABSTAIN/ERROR separately, with full-cohort coverage, actual reported model/settings agreement, token usage, generation latency and optional supplied-price estimates. Unavailable usage/cost remains unknown; pending work cannot be scored.
- Share the existing legacy scenario/question wire schemas without changing their fields or answer semantics.
- Freeze an additional 30-item development cohort excluding the earlier interactive pilot. No provider is configured in the implementation environment: zero new model calls and no new accuracy result are claimed.

# 0.12.15 — Source-first typed decisions

- Add an opt-in question-first translation service: define a typed goal directly from question and source, build its governing theory, then map scenario observations. Existing CAR output symbols do not restrict the goal.
- Keep factual status, eligibility, permission and obligation distinct. Compile explicit sufficient, necessary and equivalent source relations, negative heads, Boolean conditions and unit-checked numeric comparisons into the existing verifier.
- Provide live generation and dependency-bound offline packs through `bench/source_decision.py`, including a public-only ConditionalQA input projection. Compute unique exact quotation offsets deterministically and preserve model receipts.
- Bound validation repair to one retry per phase. Missing facts, unresolved scope, inconsistent premises and exhausted validation do not become answers. Return the interpreted decision and proof-source citations with each result.
- A fixed 30-policy interactive development replay improves from TP1/TN0/ABSTAIN29 to TP9/TN5/ABSTAIN16, with no observed FP/FN. Both translation generation and architecture changed; this is neither an independent live-model estimate nor a 285-item improvement claim.

# 0.12.14 — Strict acceptance of returned CAR repairs

- Validate the complete raw CAR repair before preview, batch promotion or candidate acceptance. Do not turn malformed supported atoms into unsupported records or silently salvage a partial theory.
- Reject an invalid policy repair before changing preview state or emitting dependent scenario/question packs. Keep compatibility parsing for unchanged legacy first-pass inputs.
- Mark candidate-construction failures terminal in the persistent controller. Rejected pending requests cannot be reissued or previewed again; already-issued work remains finishable at an exhausted budget.
- Add generic regression checks for whole-reply validation, atomic rejection, stale previews, valid Boolean conditions and persistent stopping. No source semantics, extraction prompts or ordinary answer gates change.

# 0.12.13 — Repair ownership before the no-target exit

- Restore the existing policy-first unsupported-source repair route for unmatched Boolean questions. The early return previously allowed only a question retry.
- Bind CAR review targets to the current policy and issue the existing isolated refine_car phase through the bounded controller. Keep lexical matches as review signals only.
- Preserve question-only fallback for existing candidate evidence or explicit blocking ambiguity; preserve no-target abstention and verifier skipping.
- Align the CAR repair prompt with the first-pass eligibility-force contract: tentative wording or necessary criteria alone do not establish a sufficient grant.
- Include the shared Boolean CAR contract and live JSON schema in isolated repair prompts; bind scope offsets to the actual policy_text input field.
- Add regression coverage for source binding, policy precedence, unsupported forms, question fallback, controller stopping and repair-prompt force consistency. Ordinary consume behavior, initial extraction prompts and verifier semantics are unchanged.

# 0.12.12 — Source-bound policy-overlap classification

- Separate lexical candidate collection from answer release; remove free-form CAR reason strings as release authority.
- Recognize a narrowly defined, source-bound communication act whose payload mentions a different queried action. Keep uncertain wording, restrictions, prerequisites and unverified source quotations blocking.
- Save the classification audit and route only unresolved candidates into unsupported-policy repair. No new rules, facts, model calls or extraction schema changes.
- Add generic source-scope regression checks and document the bounded algorithm and its limitations.

# 0.12.11 — Source-bound CAR safeguards

- Use a valid verbatim CAR source quote for local force checks and downgrade evidence, before lexical fallback. This prevents an unrelated advisory sentence from suppressing a source-backed duty.
- Retain existing safeguards and legacy fallback for missing or invalid quoted evidence. No action synonym merging or new logical rules are introduced.
- Add six regression cases, including reversed source order, quoted advice, and legacy fallback.
- Real-policy replay restores one current EPA notification duty; shared CAR interpretation defects still prevent accepting either prompt profile as a corpus improvement.

## 0.12.10 — retain faithful acceptance diagnostics (2026-10-22)

- Correct development scoring for scenarios with source-quoted, annotated
  unrepresentable text. Required diagnostics must be retained, grounded and
  explained; the scenario expression must still match independently of policy.
- Accept a correctly unmatched question's grounded blocking ambiguity as its
  explanation. Blocking ambiguity still fails a matched positive translation.
- Keep these translation agreements separate from answerability. Production
  CAR/scenario/question prompts, schemas and ordinary release gates are unchanged.
- Preserve the 0.12.9 first-pass and post-repair measurements. Replaying the
  same replies under corrected annotations is a grader correction, not a model
  or prompt gain. No 285-item regeneration is qualified by this change.

## 0.12.9 — governing-block filling and measured acceptance (2026-10-22)

- Reconstruct complete governing blocks before emitting Boolean CAR records;
  preserve all requested question components and existing semantic distinctions.
- Preserve all sections in whole-policy CAR intake and expose a bound whole-policy
  document API for live callers, with an explicit output budget.
- Add isolated previous/current filling tasks and source-annotated semantic
  comparison, counterexamples, partial-fact probes, phase checks and bound receipts.
- Keep fixture controls and missing fills out of model-improvement qualification.
  No fresh-model accuracy gain or ordinary release-gate change is claimed.

## 0.12.8 — CAR source alignment (2026-10-22)

- Emit CAR tasks in normalized source coordinates; project legacy citation
  metadata only after checking its exact original source and offsets.
- Preserve filled CAR/prompt bytes, semantic fields and existing dependent packs;
  record each projection separately and retain strict citation rejection.
- Recover strict advancement for all six stopped items in the supplied 285-item
  cohort. No new answer-accuracy measurement is claimed.

## Step 3N — Research-only scope gap diagnostics

## 0.12.4 — generic controller workflow validation

- Added actual CLI workflows across five unrelated policy actions, source and
  contradiction rejection, actor reversal, unmatched placeholders and no-op/budget stops.
- Added explicit exception-unknown controls and volatile-ID request idempotence.
- Added a one-command full validation and the cumulative delivery report.


## 0.12.3 — persistent bounded refinement

- Added a benchmark-independent state machine and the canonical CLI adapter.
- Enforced owner/total request budgets, no-op and cycle stops, bound applications
  to issued prompts and public inputs, and added isolated candidate preflight.
- Journaled exact candidates before live writes; retained ordinary answer semantics.
- Made controller stop signals propagate through legacy emitter exception handlers.

## 0.12.2 — typed refinement routing

- Extracted policy/core/fallback/Phase-2 precedence into a pure typed planner.
- Checked 1,024 routing combinations against the previous precedence.


## 0.12.1 — generality audit and experiment-tooling cleanup (2026-10-21)

- Added a repository-wide generality/architecture audit, a single rebuild runbook,
  and an explicit distinction between current refinement routing and a proposed
  bounded scheduling contract.
- Restored missing split, refinement recovery, and log-summary utilities with
  failure controls. Incomplete runs, abstentions, and release previews remain separate.
- Replaced destructive/hard-coded ordinary replay with corpus-discovered replay
  on copies. Existing result directories are preserved.
- Bound new frozen experiments to the full implementation file set and runtime
  versions. Only declared replay inputs are copied; supplied secondary audit and
  repair responses are retained. Research previews are excluded.
- Moved the historical B0 composer to `research/b0plus/historical_composer.py` and
  the fixed-instance branch challenge to `research/b0plus/branch_challenge.py`.
  Retained the branch import compatibility shim and pinned evidence.
- Removed two superseded documentation copies and fixed the missing AtomCondition
  annotation import. No verifier/compiler semantics, prompts, or release gates changed.


- Corrected producer-only Step 3L actor-provenance check: a core rule may use a source-derived actor binding as a guarded antecedent, with separate structural and evidenced statuses.
- Added bounded minimal missing-premise and joint counterfactual diagnostics against existing Step 3M reviewed evidence, without inserting scenario facts.
- Flagged separately named positive exclusion predicates that do not logically negate a domain-membership proposition.
- Retained strict source and release abstention, immutable frozen inputs, and full 285-item hold.

## Unreleased

- **B0+ October 7 follow-up:** fixed conjunctive separate-exception composition, prevented wrong-action attachment to a lone grant, repaired wh-question actor parsing, and disambiguated applicant action IDs with actor-looking stems (hash-aware). Restored backup-first refinement recovery, removed dead coercion helpers and runtime corpus IDs, aligned the live question prompt and modal-closure tests, and added frozen dual-mode local benchmark tooling plus per-item historical B0 transition reports. See `B0PLUS_FOLLOWUP_FIXES.md` and `docs/b0plus_local_run.md`.

- **B0+ interface hardening follow-up.** Aligned CAR prompts/coercion for nested actor metadata and `other` roles, fail-closed on ambiguous top-level actors, expanded subject-position actor matching (plural/local-authority/generic `actor_label`), made actor matching semantics freshness-visible in module hashes while normalizing redundant symbol-id metadata, and made `source_quote` provenance exact-offset-only. Added solver-independent metadata/coercion regressions and updated B0+ docs with the audited Sep-15 decision drivers.

- **B0+ structural protections** (composer + atom schema, solver unchanged). Typed `actor`/`exclusive` on conditions and actions (applicant ids stay byte-identical); multi-condition atoms compile to one `And`/`Or` rule instead of an OR-collapse; `relation=exception` attaches to `Rule.exceptions` (or taints the queried action as `unattached_exception`) instead of emitting `implies(¬C, A)`; `source_quote` resolves clause provenance; labels with swallowed restriction syntax are rejected at compose time. `--exception-default {classical,normal-case}` (default `classical`) is applied at premise construction and tagged on every committed answer. Mechanism fixtures in `tests/test_b0plus.py` / `bench/b0plus_fixtures.py`. See `docs/b0plus.md`.

- Added flag-gated answer-layer gate diagnostics in `bench/arc_bench.py` (all defaults reproduce prior behavior exactly; none is an ordinary-benchmark setting, and runs using any of them record `gate_config` in the run manifest and print a DIAGNOSTIC warning). Every run now logs machine-readable `Gate reasons` (all gates that fired before ablation, plus hard gates `sink_load_bearing`/`audit`/`question_matched`), `Gate context` and `Legacy gates` lines, and the misleading "advisory only" question-leftover log line now states which `--question-unsupported-gate` mode decides the veto. New flags: `--ablate-gate GATE` (diagnostic; hard gates cannot be ablated); `--question-unsupported-gate {strict,relevant,invalid-ok}` (invalid-ok releases only a clean INVALID and never a bare Boolean-literal conclusion, so a vacuous INVALID cannot become a TN); `--ambiguity-gate {always,non-conclusive}`; `--policy-overlap-gate {lexical,defeater}` (defeater requires a defeater cue in the fragment or a +-200 char source window and fails closed when the fragment cannot be located; affects only the answer gate, not materiality review or refine routing); `--legacy-answer-gates` (precision probe for the tautology/polarity/narrow-permission vetoes). Added `bench/gate_ablation_table.py` (sole-blocker / release-set / legacy-probe analysis over one instrumented log set; diagnostic, not a benchmark result) and tests in `tests/test_arc_bench_force_abstain.py` and `tests/test_arc_bench_gate_controls.py`.

- Hardened Step-24 operator helpers with canonical `dev-N` bundle discovery, CAR-preview lifecycle completion, automatic handling of current filled CAR reviews, and a non-adaptive final ordinary benchmark runner; added the 2026-10-06 externally auditable global-results/roadmap report.

- Added Step-22 proof-trust / target-fidelity dry runs on top of Step-21 materiality: only items whose unsupported-policy overlap gate would be fully released emit isolated `refine_proof_trust` audits; the reviewer independently checks natural-language question -> formal target fidelity and every load-bearing policy rule against source, exact evidence is required, unsafe/uncertain reviews remain fail-closed, a combined materiality+trust preview reports whether a verdict could be exposed, and Boolean-tree CAR core rules now map back to their atoms correctly instead of being falsely reported as unmappable.
- Added Step-21 query-local unsupported-policy materiality dry runs: conclusive answers hidden by the fail-closed overlap gate now emit isolated `refine_policy_materiality` reviews over the exact gating fragments; source-evidence-validated `unrelated` decisions are ignored only for that query in preview, while material/missing-rule/uncertain fragments remain blocked, generic CAR fallback is paused for the reviewed cohort, lifecycle handling is auxiliary/stale-safe, and the summarizer reports gate-release/preview-verdict yield.
- Added controlled Step-20 scenario-grounding application: `--apply-scenario-grounding` revalidates exact scenario evidence, candidate/review fingerprints, and all three live base-phase hashes before committing reviewed explicit literals; `entailed` and `contradicted` rows are applied uniformly without verifier-effect filtering, conflicts/stale work fail before mutation, prior generations are history-backed and restorable, all query-guided refinement packs selected against the old premise are invalidated only when the premise changes, and the command finishes with a clean ordinary verifier pass.
- Added a verifier-guided scenario/antecedent-grounding research stage: SAT/non-entailed direct-rule blockers with strong scenario overlap now emit isolated `refine_scenario_grounding` reviews, exact scenario evidence is required before a missing literal can be accepted, accepted/contradicted facts are previewed in-memory only, conflicts fail closed, auxiliary review generations are lifecycle-safe, and the log summarizer reports review/yield transitions.
- Sanitized Pydantic validation diagnostics before every repair LLM call: repair payloads now retain only `loc`, `msg`, and `type`, dropping framework `url`, raw `input`, and `ctx` metadata. This fixes the `dev-224` Phase-2 failure where Pydantic's documentation URL was correctly rejected by the benchmark withheld-key firewall before the question-repair call could run.
- Hardened split refinement lifecycle for bulk experiments: `--apply-refine-car` now validates and prints the persistent sibling `refine_scenario`/`refine_question` zips, `--apply-refine-all` archives auxiliary action-identity reviews instead of rejecting them, semantic no-op/empty batches continue as successful fresh verifier rounds rather than producing incomplete/error logs, and a recovery helper restores partially applied bundles from `refinement_history` with a backup-first workflow.
- Split refinement application into `--apply-refine-car` and `--apply-refine-all`: CAR application is now a non-destructive preview that emits rebuilt `refine_scenario`/`refine_question` packs, while final application performs semantic no-op detection, archives the prior generation under nested `refinement_history/round-NNNN/`, promotes the filled batch atomically, retires consumed top-level `refine_*` artifacts, and immediately starts a fresh refinement round so any visible refinement files after exit are newly generated.
- Hardened the structured-CAR prompt/schema boundary: frontier formalization packs now embed the exact JSON Schema generated from the live `AtomListEnvelope`; empty `and`/`or` condition expressions are rejected in favor of explicit Boolean constants; `implies` is explicitly restricted to implication internal to a condition; whole-policy output wording consistently requires one `{"atoms":[...]}` envelope; and the prompt includes a synthetic nested-condition/exception example.
- Made unsupported retention observable and relevance-aware in answer validity: CAR extraction reports its unsupported-atom rate; unsupported policy fragments remain diagnostics unless they strongly overlap the resolved queried action, in which case an otherwise committed answer is downgraded to DEFERRED. The overlap gate is anchored to conclusion symbols and ignores one-word topical matches such as `child`, `court`, or `hearing`. Added an Appendix-A replacement schema note under `docs/appendix_a_car_schema.md` because the paper source is not stored in this repository.
- Supported procedural CAR records are no longer discarded merely because `kind="procedure"`; a procedure with a faithful condition/action/relation compiles normally, while an explicit `unsupported` object remains diagnostic-only. Whole-policy prompts now emphasize inherited heading/list scope and require policy-relevant fees, dates, deadlines, durations, waiting periods, and response times to be encoded or retained as unsupported rather than silently omitted. A deterministic post-extraction coverage check also retains omitted currency amounts, explicit numeric durations/deadlines, and percentages as unsupported diagnostics instead of trusting prompt compliance alone.

## Permission questions ask `may_X`

Fixed: "can I X?" was compiled as `¬must_not_X`, and `apply_permission_ban_encoding`
rewrote a bare `must_not_X` into it even when the model never wrote it. "No ban
applies" is not "permitted": an unrelated duty `must_X` entails `¬must_not_X`, so the
encoding could manufacture a "yes" that `may_X` would not give.

- Modal closure: both composers now declare `may_X`, `must_X` and `must_not_X` for every
  action (`relation_rules.close_action_modalities`; declarations only, conservative).
  A ban-only policy therefore has a `may_X` to ask about; a fired ban answers NO via the
  existing exclusion axiom, a silent policy abstains.
- Removed `apply_permission_ban_encoding` / `_wrap_bare_must_not_ref` and the bare-ban
  auto-flip in `_compile_conclusion_atoms`; all four prompts (live, file, atom, LLM
  audit) now teach `ref(may_X)`.
- A ban literal (bare or negated) on a permission- or refusal-framed question is rejected
  by the compiler and the deterministic audit (fail closed to abstain). Detection is
  broader ("Can we…", "Can a tenant…", "Am I entitled…", "Is X permitted?", a modal
  anywhere in the question).
- Expect fewer "yes" answers on questions the old encoding answered through a duty and
  more abstains where the policy is silent; that is the intended paper-faithful behavior.
  Prompts list three symbols per action, so vocabularies are larger.
- Tests: `tests/test_permission_encoding.py` (new), end-to-end Z3 cases appended to
  `tests/test_paper_conformance.py`; tests that used "symbol not declared" as a proxy for
  "not asserted" now check the rules.
- Follow-up hardening: tree composition now carries explicit `action_id`/`modality`
  metadata end to end; punctuation-only label differences no longer split action identity,
  while meaning-bearing flattened characters remain hash-distinguished. Explicit semantic
  `action_id` metadata can link different symbol stems without fuzzy solver guesses.
- Duplicate declaration display names from explicit/custom symbol ids are disambiguated
  before validation. Cross-span rediscovery of the same closure-generated symbol merges
  provenance instead of raising a false `DECLARATION_ID_CONFLICT`.

## Paper-conformance corrections

See `docs/paper_conformance_audit.md`. Structured CAR is now the default; relation
and modality are explicit, Boolean conditions/guards/exceptions are supported,
coherence and solver identities are hardened, and translation completeness is
separate from the logical finding. Necessity/fragmentation checks are advisory.
`validation_scope` clarifies evidence assurance. Existing bare CAR grants must
supply an explicit true condition rather than omit their relation.

# Changelog

## 0.12.0 — Middle-path research kernel (2026-08-14)

### Removed
- Multi-tenant storage, Postgres migrations, RLS/tenant facades
- OIDC/RBAC/security middleware
- FastAPI application (`app.main`, `app.api`), review/annotate HTML
- Evaluation governance, annotation product, skill-verification package
- Product policy-builder orchestration (builds, workers, publication, review UI, retrieval, …)
- Playwright e2e suite and enterprise deploy compose docs in-tree

### Retained
- Typed PolicyDSL, Z3 compiler, verifier (`verify_claim`), LLM structured providers
- Discourse / relation_rules formalize helpers used by the bench
- `bench/arc_bench.py` as the primary experiment entry point

### Added
- `bench/report.py` — offline single-file HTML reports
- `bench/experiment_store.py` — content-addressed policy dumps + `experiments/runs.jsonl`

### Note
Historical entries below describe the pre-0.12 product-oriented tree and may reference modules that no longer exist.

---

## Unreleased

- Sanitized Pydantic validation diagnostics before every repair LLM call: repair payloads now retain only `loc`, `msg`, and `type`, dropping framework `url`, raw `input`, and `ctx` metadata. This fixes the `dev-224` Phase-2 failure where Pydantic's documentation URL was correctly rejected by the benchmark withheld-key firewall before the question-repair call could run.
- Hardened split refinement lifecycle for bulk experiments: `--apply-refine-car` now validates and prints the persistent sibling `refine_scenario`/`refine_question` zips, `--apply-refine-all` archives auxiliary action-identity reviews instead of rejecting them, semantic no-op/empty batches continue as successful fresh verifier rounds rather than producing incomplete/error logs, and a recovery helper restores partially applied bundles from `refinement_history` with a backup-first workflow.
- **Necessity provenance:** relation identity is carried explicitly by `Rule.source_relation/source_condition/source_outcome`, including discourse-tree composition. Necessity-specific diagnostics no longer infer relation identity from assertion shape or a `rule_id` prefix, so negative-polarity necessities such as `X only if NOT a` remain identifiable even when they compile to `a → ¬X`, and renaming rule ids cannot change their treatment.

- **Necessary-guard applicability:** discharge skips a necessity rule when the scenario proves it inapplicable (`Scenario ⊨ ¬guard` or `Scenario ⊨ exception`), avoiding unnecessary abstains from guarded/excepted rules. Unknown applicability stays conservative (still demands G). These checks remain advisory extraction diagnostics and do not override the verifier's four-way logical finding.

- **Negative verdict path:** removed the residual smart-denial/dual-check state. `SATISFIABLE_BUT_NOT_ENTAILED` remains `DEFERRED`; a definite no comes from the primary `INVALID` finding (`Rules ∧ Premise ∧ Conclusion` UNSAT). Core-check/refine code now follows the same single verdict path.

- **Deontic modality soundness (may/must/must_not):**
  - `symbol_id` is always aligned to the action's modality (`align_action_symbol_id`); explicit/custom IDs can no longer invert a prohibition into a permission.
  - `normalize_action_label_modality` always forces leading negation into `must_not` (including when stated modality is `may`), so `"not vote" + may` becomes `must_not_vote`, not `may_vote`.
  - Leading inability phrases (`cannot` / `can not` / `can't` / `unable to`) are stripped into `must_not` the same way as `not` / `no` / `never`, so `"cannot vote" + may` becomes `must_not_vote` rather than a false-positive permission.
  - `prohibits` is Model A: first-class `must_not_X` (`A → must_not_X`), never `¬may_X` / `¬must_X`.
  - Composition refuses AUTO_MERGE and explicit MERGE across differing deontic modalities.
  - Ontology label matching is modality-aware (`act_mod_index`); permission symbols are not reused for prohibitions.
  - Core `compile_policy` attaches deontic exclusion axioms (`must_not_X → ¬may_X` / `¬must_X`) so the contract is shared, not bench-only. Sink-inference modules remain unaugmented.
  - Shared helpers live in `app.dsl.deontic`; covered by `tests/test_deontic_encoding.py`.

- Refine mode: added a core check. When the solver reaches a definite yes/no (`VALID` or `INVALID`), `--refine-bundle` takes the minimized unsat core, maps each core rule back to the CAR atom that produced it, and writes `core_check.prompt.txt` + `core_check.json` + an isolated zip asking a model to audit exactly those atoms against the policy text (relation, polarity, dropped conjuncts, modality, overriding exceptions) and fix any that are unfaithful. Scenario, question and the answer are not sent. `--apply-refine` consumes it: unchanged atoms confirm the core, changed atoms follow the existing rules-changed branch. `--no-core-check` opts out. `--apply-refine` now consumes the fill it applied and refuses a directory with both `refine_car.json` and `core_check.json` filled; `--refine-bundle` retires stale fills from an earlier round. See `docs/refine_mode.md` §2.4, §4.3 and `tests/test_core_check.py`.
- Fixed a discourse-preprocessor regex that required `if` to be followed directly by whitespace (`\bif\b\s+`): a comma commonly follows `if` when a parenthetical/temporal clause is inserted before the antecedent's real content ("... will not be affected if, before 15 May 2019, you: ..."), which silently skipped the correct split point and matched a later, unrelated `if` instead, misassigning consequent and antecedent. Also fixed `_join_soft_linebreaks`'s soft-wrap heuristic merging genuine multi-line bulleted eligibility lists (no trailing punctuation per bullet, common in GOV.UK sources) into one unsplittable blob before the list-splitting logic ever saw a boundary; a list-item boundary now survives via a non-whitespace sentinel through the stages that otherwise collapse all whitespace. Both regressions covered in `tests/test_discourse_preprocessor.py`.
- Added a best-effort, non-authoritative word-overlap hint for committed (PASS/FAIL/PASS_HEURISTIC) verdicts against non-boolean (WH_VALUE) gold answers, which `_score_against_ground_truth` cannot check either way — previously silently unaudited.
- Added a question-compiler worked example accepting a semantically-equivalent match despite no lexical overlap with the question text, to counterbalance the existing reject-biased examples.

- Hardened relation-rule composition so `must_not` actions are not double-negated by a `prohibits` relation; the same modality-aware logic is shared by tree and atom composition.
- Hardened quantified/CAR composition against incomplete condition/action extraction and unsafe unconditional grants; suppressed content is retained for diagnostics rather than silently becoming a rule.
- Added per-call LLM timing and early-`DEFERRED` run logging so terminal runs remain accounted for even when Phase 3 is never reached.
- Added bounded, scenario-instantiated universal/existential quantification to the DSL: `GroupDecl` declares a named collection of boolean attributes with no fixed cardinality (e.g. "everyone with parental responsibility"); `ExprOp.FORALL`/`EXISTS` reference a group and attribute only, with no bound-variable name, so alpha-equivalence is a non-issue by construction. Actual membership is supplied per scenario via `GroupInstantiation` attached to a `Claim` — an unknown per-member attribute compiles to a free variable, matching the existing "silence means free, not false" semantics for ordinary symbols. `forall`/`exists` are **claim-only**: `validate_rule` rejects them inside any `Rule`, since `compile_policy` compiles a module once and reuses it across many claims, but a group's cardinality is only known per-claim — the correct pattern is a flat aggregate boolean in the rule, with the quantifier appearing only in a claim's premise. Decidable by construction: `forall`/`exists` always unrolls to a finite `And`/`Or` over the claim's instantiated members (vacuous `True`/`False` on an empty group); real Z3 `ForAll`/`Exists` is never invoked. Implemented across the full stack — `z3_compiler.py`, the independent (non-Z3) `evaluator.py` cross-check, `smtlib_compiler.py`'s cvc5 cross-check path, and `renderer.py` — plus three downstream files (`hashes.py`, `composition.py`, `diffing.py`) that exhaustively pattern-match over `Declaration` and needed a `GroupDecl` branch. Covered by `tests/test_dsl_groups_quantifiers.py`.
- Added a local `ollama` LLM provider (`POLICYPROOF_LLM_PROVIDER=ollama`), reached through Ollama's OpenAI-compatible `/v1` surface with no real API key required, mirroring the `--ollama` mode of the reference LLM terminal module. Defaults to `OLLAMA_MODEL=llama3.1`, `OLLAMA_BASE_URL=http://localhost:11434/v1`, and `chat_completions` API mode (Ollama does not implement the Responses API); the existing timeout, retry, cache, and reasoning-effort settings are shared with `openai`. `create_structured_output_provider_from_env`, `GET /api/llm/status`, and `policyproof llm-status` all recognize it.
- Added `bench/arc_bench.py`, the terminal-only ConditionalQA runner. The active documentation treats it as the sole system entry point; live runs use a local compatible LLM provider and replay mode is the no-network path.
- `bench/arc_bench.py` traces every LLM call (on by default; `--no-trace` to disable, `--trace-dir` to relocate): the exact outgoing system prompt and user payload, and the exact raw response text, are printed and saved as JSON under `bench/traces/<timestamp>_<item>/` (gitignored) before any schema parsing happens. This is a client-level proxy around `chat.completions.create` injected via `create_ollama_provider(settings, client=...)` — it does not modify `app/llm` — because the transport otherwise discards the raw response text once it fails Pydantic validation, leaving only the `ValidationError` behind.
- Redesigned `bench/arc_bench.py`'s evaluation methodology so the held-out dataset answer never enters the pipeline anywhere, and the system reaches its own verdict independently: Phase 1 formalizes conditions text blindly (no question, no answer, unchanged from before); the governed outcome symbol is then found by pure structural graph analysis over the typed rule AST — no LLM call — as the set of symbols used as a rule consequent but never as a guard/antecedent (a sink in the rule dependency graph); Phase 2 now translates the scenario text *only* (previously it also received the question and the answer, which was a real leakage bug) into a premise, with the conclusion supplied by the script from Phase 1's outcome symbol rather than authored by the model; Phase 3's `Finding` is mapped to a yes/no/abstain verdict and, when the item's answer is a plain yes/no, classified against it (true/false positive/negative), distinguishing an active wrong `INVALID` commitment from a safe `SATISFIABLE_BUT_NOT_ENTAILED` abstain. Updated `BENCH_SPEC.md` and `BENCH_TUTORIAL.md` to match, including two previously-missing real `Finding` values (`POLICY_MODEL_INVALID`, `INTERNAL_VALIDATION_ERROR`) that were absent from both docs' taxonomy tables.
- Rewrote the active documentation set around the retained bench-only architecture. Retired product-specific documentation is not referenced by the active docs, and the middle-path transition audit remains an external working document rather than a repository doc.

## 0.11.5

- Added 220 deterministic Phase-4 tests covering policy corpus integrity, benchmark governance, annotation and adjudication models, live-certification drift, release attestations, all 20 Skill Verification rule kinds, execution-trace integrity, and SkillDSL translator binding.
- Added a five-scenario semantic matrix for every initial Skill Verification rule kind: compliant, direct violation, missing evidence, ambiguous capture, and boundary behavior.
- Sandboxed manifest-declared corpus, benchmark, and Skill Verification file paths against absolute paths, traversal, and symlink escapes.
- Added per-file JSONL record-count verification for benchmark and Skill Verification manifests.
- Strengthened Skill Verification corpus referential integrity across packages, traces, translator outputs, deterministic vectors, translator identity, and target rules.
- Corrected stale runtime-version assertions in legacy API checkpoint tests.
- Expanded collection from 689 to 909 tests.
- Reconciled the LLM provider subsystem with a branch that had independently re-implemented checkpoint 0.11.1: adopted request-ID tracing, per-call latency metadata, client-level request timeouts, disabled SDK-level auto-retry (retry is application-level only), a generic `CachingStructuredOutputProvider` decorator, and `LLMSettings` validation (header-name format, `base_url` scheme, required key when enabled). Retained this branch's more robust immutable API-route (re-)installation in `create_app`.

## 0.11.4

- Added 162 deterministic Phase-3 formal-kernel tests covering expression typing, complexity limits, publishability, independent evaluation, assignment validation, SMT-LIB query construction, verification verdict control flow, witness checking, unsat-core rechecks, and cvc5 adapter behavior.
- Added complete operation matrices for all DSL expression operators across Bool, Int, Real, and Enum sorts, including invalid-sort, static-division, alias, bounds, provenance, review, and identified-author failures.
- Added solver-independent control-flow tests for every primary verification query stage, secondary-solver policy outcome, missing-model condition, and independent-witness failure path.
- Hardened SMT-LIB export to reject unsupported query kinds instead of silently treating them as premise-only queries.
- Hardened cvc5 logic insertion so a comment containing `(set-logic` does not suppress the required explicit logic command.
- Expanded collection from 527 to 689 tests.

## 0.11.3

- Added 142 Phase-2 storage tests covering SQLite documents, versions, review decisions, test suites, resumable builds, evidence bundles, refinements, translation runs, tenant ownership, annotation lifecycle, PostgreSQL SQL translation, migration splitting, transaction scopes, and generated-resource binding.
- Added four secret-free live PostgreSQL integration tests for migration idempotence, forced-RLS tenant isolation, transaction rollback, and concurrent `FOR UPDATE SKIP LOCKED` leasing.
- Added a dedicated PostgreSQL 16 CI job with an explicitly disposable test database and destructive-reset guard.
- Fixed PostgreSQL migration execution so semicolons inside strings, comments, dollar-quoted functions, and `DO` blocks are not split into invalid statements.
- Fixed qmark placeholder translation so literal and commented question marks are preserved.
- Fixed PostgreSQL initialization to commit its session-level maintenance setting instead of leaving the connection idle in a transaction.
- Added request-scope pre-binding of generated resource ownership before forced-RLS inserts.
- Corrected RLS policy targets for benchmark annotations and adjudications.
- Hardened SQLite and tenant-scoped storage with pagination validation, nonblank membership roles, verification/refinement binding checks, immutable bundle binding, terminal build failure after exhausted leases, and tenant-level audit visibility.
- Expanded collection from 385 to 527 tests.

## 0.11.2

- Added 164 deterministic Phase-1 tests covering all 29 CLI command dispatch paths, every protected API operation's authentication boundary, middleware, permission dependencies, repository selection, telemetry, and request contracts.
- Refactored CLI parser construction and dispatch into testable `build_parser`, `dispatch_cli`, and explicit-argv `main` functions.
- Restricted client-supplied request IDs to printable ASCII and preserved request IDs on sanitized internal-error responses.
- Corrected the documented API inventory from 77 to 81 operations and added exact route/inventory/OpenAPI security contracts.
- Added branch-coverage configuration and CI upload of `coverage.xml` without introducing an unmeasured fail-under threshold.
- The repository now collects 385 tests. The 164 new tests and 51 affected existing tests were rerun in the constrained environment; the complete solver suite was not rerun because `z3-solver` was unavailable.

## 0.11.1

- Added an optional OpenAI-compatible API-key structured-output provider adapted from the supplied ScheduleProof LLM terminal transport.
- Added explicit live-provider opt-in, environment-only secret handling, Responses and Chat Completions modes, compatible-gateway settings, bounded retries, and sanitized failure categories.
- Added exact prompt/payload/schema/model TTL/LRU caching with schema revalidation on cache hits.
- Added live claim translation, redundant ensemble verification, and source-bound policy-unit formalization through API routes.
- Added `llm-status`, `llm-translate`, and `llm-verify` CLI commands.
- Added Docker/environment configuration, integration documentation, MIT attribution, and 11 deterministic fake-client/fixture-provider tests.
- No external API key or live model call was used for checkpoint validation.

## 0.11.0

- Added the pre-empirical Skill Verification domain model with 20 initial procedural rule kinds.
- Added integrity-protected finite execution traces and deterministic conservative rule evaluation.
- Added strict simulated SkillDSL translator envelopes, intake validation, and semantic fingerprints.
- Added 50 example skill packages, 5,000 synthetic traces, 15,000 simulated translator outputs, and 1,200 deterministic verification vectors.
- Added sharded JSONL assets, JSON Schemas, SHA-256 manifests, replay, tamper detection, regression CLI commands, and tests.
- Added the Skill Verification specification, explicit implementation plan, and checkpoint report.

## 0.10.3

- Added the repository-local `checkpointed-neurosymbolic-engineering` skill under `.agents/skills`.
- Added reusable task guides and release/report templates for checkpoint delivery, code-review remediation, and repository-history reconstruction.
- Added tests that verify skill discovery layout, frontmatter, manifest completeness, and internal artifact integrity.

## 0.10.2

- Sandboxed every filesystem-backed evaluation API operation below `POLICYPROOF_EVAL_ROOT` and sanitized path failures.
- Corrected deterministic OIDC clock handling, restricted algorithms to signature schemes, and cached parsed JWKS keys.
- Converted duplicate annotation and adjudication writes into explicit conflicts and closed assignment-release audit races.
- Recomputed PDF page ranges over normalized page text.
- Added corpus-manifest change detection and a content-hash-keyed corpus cache.
- Replaced annotation progress table scans with one aggregate query and streamed JSONL exports.
- Added incremental audit-chain verification, corrected PostgreSQL annotation RLS/migration details, and unified partial alignment semantics.
- Added a compact external specification and expanded the automated suite from 180 to 195 tests.

## 0.10.1

- Added a centralized documentation map, system reference, completion assessment, security and trust model, traceability matrix, test strategy, release checklist, and roadmap to 1.0.
- Added five architecture decision records covering the LLM trust boundary, normative AST, conservative verdicts, immutable policy versions, and evidence segregation.
- Added documentation-link, version-consistency, API inventory, and route-authorization contract tests.
- Added OIDC/HMAC security boundary matrices, embedding/OCR provider boundary matrices, and logic metamorphic tests.
- Expanded the automated suite from 107 to 180 tests.
- Added CI and contributor guidance for formal-kernel, security, and evidence-governance changes.

## 0.10.0

- Added asymmetric OIDC JWT verification with static or cached HTTPS JWKS providers, exact issuer/audience validation, nested claims, and role-prefix mapping.
- Added repository request scopes and transaction-local PostgreSQL tenant settings.
- Added migration 0003 with forced row-level security for tenant resources, dependent records, annotation data, and audit events.
- Added visual PDF text fragments and injected OCR fallback with confidence gates and blocking extraction gaps.
- Added a strict OpenAI-compatible learned-embedding adapter with batching, response validation, normalization, and environment selection.
- Added content-addressed retrieval certification with top-1, recall@k, MRR, thresholds, and case-level rankings.
- Expanded the automated suite from 97 to 107 tests and mypy coverage from 72 to 75 source files.

## 0.9.0

- Added persisted tenant-scoped blind annotation projects with balanced independent assignment, lifecycle controls, consensus, disagreement queues, and adjudication.
- Added content-addressed human-evaluation exports, baseline/candidate certification drift analysis, and new false-positive `VALID` blocking.
- Added HMAC-signed release attestations bound to benchmark, certification, provider, model, prompt, operator, and claims.
- Added PostgreSQL annotation migrations, `/annotate` workspace, and annotation/release-governance CLI and API workflows.
- Expanded the automated suite from 91 to 97 tests and mypy coverage from 71 to 72 source files.

## 0.8.0

- Added content-addressed benchmark-governance packages with explicit development, validation, and test splits.
- Added double-annotation consensus, disagreement detection, adjudication records, reviewer confidence, evidence notes, source/license metadata, and fixture-vs-human provenance.
- Added source-corpus manifest binding, exact query-hash binding, deterministic duplicate-group split assignment, cross-split leakage analysis, and tamper detection.
- Added a 1,200-case / 2,400-annotation local adjudication fixture for regression of the governance workflow.
- Added a repeated three-translator provider-certification protocol with raw response capture, provider/model/request IDs, latency, usage, semantic fingerprints, alignment/finding checks, stability analysis, false-positive gates, and content-addressed run artifacts.
- Added CLI and API operations for benchmark generation, validation, and local certification replay.
- Expanded the automated suite from 87 to 91 tests and mypy coverage from 69 to 71 source files.

## 0.7.0

- Fixed the checkpoint-0.6 audit-isolation, process-descriptor, PostgreSQL upsert, generated-test compilation, RBAC, unary-reference, build-state, worker-error, version-reporting, savepoint, and metrics-access findings.
- Replaced path-derived authorization with explicit route-level permission dependencies.
- Added persistent JTI token revocation, canonical token validation, and a self-revocation API.
- Split authentication/tenant binding from request-ID and telemetry middleware.
- Reused compiled policies and cached immutable lint results across policy tests, readiness, evaluation, corpus replay, and alignment.
- Added exact per-finding evaluation metrics, confusion matrices, and a distinct `DEGRADED` alignment state.
- Added a content-addressed 600-case PolicyLogicBench pilot manifest, CLI/API runner, replayable report, and conservative release gate.
- Expanded the automated suite from 79 to 87 tests.

## 0.6.0

- Added a full-contract PostgreSQL adapter, packaged schema migration, transaction-safe audit appends, serialized policy-version allocation, and `FOR UPDATE SKIP LOCKED` build-job leasing.
- Added signed bearer tokens, persisted tenants/users/memberships, RBAC, authenticated audit attribution, and immutable tenant resource bindings.
- Added tenant-scoped repository enforcement with not-found semantics for cross-tenant access.
- Added spawned child-process solver and structured-provider execution with wall-clock, CPU, writable-heap, termination, and telemetry controls.
- Added provider-neutral embedding retrieval, deterministic offline vectors, persisted symbol indexes, hybrid search, and merge-impact previews.
- Added request IDs, structured operation logs, bounded-label metrics, Prometheus exposition, and hardened Docker/PostgreSQL deployment assets.
- Added tenant bootstrap and token issuance CLI workflows, bearer-token support in the reviewer UI, and operational documentation.
- Expanded the automated suite from 72 to 79 tests while preserving the 6,000-query / 18,000-output corpus regression.

## 0.5.0

- Added structured Markdown, plain-text, and text-native PDF ingestion with stable section, table-cell, cross-reference, page-range, and extraction-gap artifacts.
- Added persisted structured-document retrieval and document listing.
- Added atomic policy-build job leases, heartbeats, retry scheduling, maximum-attempt dead letters, and a provider-driven worker coordinator.
- Added persisted target-level review decisions with accountable reviewer identity and rationale.
- Added persisted policy-test suites and runs, mandatory-suite enforcement, and strict publication readiness reports.
- Added repeated-run semantic translation certification and replay API/CLI support.
- Expanded the browser reviewer workflow through strict readiness and publication.
- Expanded the automated suite from 62 to 72 tests while retaining the 6,000-query / 18,000-output corpus.

## 0.4.0

- Added optional cvc5 replay for accepted `VALID` findings in high-assurance mode.
- Added typed secondary-solver evidence and disagreement/unknown failure policy.
- Added a bounded solver-grounded answer-refinement loop with complete retranslation and reverification.
- Added closed answer-revision structured outputs, unsupported-fact rejection, no-progress detection, and deterministic replay mocks.
- Added persisted refinement histories and audit events.
- Added first-class `AliasDecl` vocabulary declarations.
- Added deterministic source-coverage accounting and policy semantic diffs with regression-claim transitions.
- Added Wilson 95% confidence intervals and conservative evaluation release gates.
- Expanded the API, CLI, specification, documentation, and test suite from 50 to 62 tests.

## 0.3.1

- Extended the specification with a normative synthetic query/output corpus contract.
- Added deterministic generation for 6,000 queries and 18,000 stored translator outputs.
- Added six synthetic policies, JSONL sharding, SHA-256 manifests, and exported JSON Schemas.
- Added `CorpusStore`, `CorpusReplayProvider`, output-expectation validation, and a stratified corpus regression runner.
- Added CLI commands to generate, verify, and execute the corpus locally.
- Expanded the test suite from 39 to 50 tests.

## 0.3.0

- Fixed all checkpoint-2 review defects and hardening findings.
- Added persisted, resumable document-wide policy builds with span-level repair states.
- Added deterministic symbol candidate retrieval, reversible merge decisions, composition diagnostics, canonical rewriting, and semantic rule deduplication.
- Added source-backed policy review and child-version rule editing.
- Added manual and solver-generated policy tests with non-vacuity and rule-necessity witnesses.
- Added `TOO_COMPLEX`, expanded linting, and SMT-LIB query export.
- Added persisted verification records and immutable, hash-checked evidence bundles.
- Added a guardrail evaluation harness with reliability and latency metrics.
- Expanded the review workspace and API.

## 0.2.1

- Fixed all seven correctness bugs identified in the checkpoint-1 review.
- Made module semantic hashes stable under declaration and rule reordering.
- Corrected Int/Int division, integer bounds, and mixed Real multiplication in Z3.
- Preserved implication associativity and rendered author-facing symbol names.
- Surfaced agreement solver timeouts as `SOLVER_UNKNOWN` instead of ambiguity.
- Compiled policies once per agreement run and reused validated type environments.
- Emitted `INTERNAL_VALIDATION_ERROR` when independent evidence checks fail.
- Added deep immutability, AST node-count and arithmetic-degree limits, enum usage linting, typed route responses, and a sanitised global exception handler.
- Added Ruff and mypy configuration plus regression tests for review findings.

## 0.2.0

- Added deterministic source-document normalization and stable source spans.
- Added source-bound policy-unit structured-output intake and repair diagnostics.
- Added multi-claim semantic alignment across redundant translators.
- Added SQLite document, policy-version, translation-run, and audit persistence.
- Added publication gates and one-active-published-version lifecycle.
- Added provider-neutral structured-output adapters and bounded translation services.
- Added the `/review` source-to-rule inspection workspace.
- Expanded the API, examples, CLI, and automated test suite.

## 0.1.0

- Initial typed PolicyDSL and solver-backed verification kernel.

- Add Step-23 deterministic verifier-rule-to-CAR provenance checks and target-only fidelity review; fix long compiler rule names being falsely marked unmappable.

## Step 24 — source-native trust consolidation

- Added compiler-native CAR rule lineage (`source_atom_index`, exact `source_quote`, exact source span, `source_transform`) without changing logical semantic hashes.
- Hardened CAR safeguards against restrictions swallowed into action labels (`apart from`, `other than`, and punctuation-delimited scope clauses).
- Restored `core_check` source-semantic faithfulness as a required component of policy-materiality release previews.
- Retired new Step-22 proof-trust / Step-23 target-fidelity prompt emission; current trust preview uses exact lineage, deterministic target structure, and the existing core audit.
- Added a held-out evaluation protocol; no persistent policy-overlap release command is enabled.

### B0+ Step 3M
- Add evidence-bound independent source/scenario role annotation packs with SHA-256 linkage, cross-mode consistency checks, and reuse of Step 3L typed inference.
- Retain the Step 3L macOS Bash empty-array wrapper fix. No release decisions, model prompts, frozen inputs, or solver logic changed.

### B0+ Step 3R
- Add a research-only, source-hash-bound and mode-consolidated triage of Step 3Q reviewer judgments; release certification remains disabled.
- Supply six reviewer packs separately from the production repository to preserve original evidence and explicit human-review provenance.

- **Step 3S research audit:** bundled SHA-256-pinned `dev-136` frozen evidence
  and a self-contained conditional-branch counterfactual runner. It flags
  potential dormant-period guard and trading-symbol alias issues without
  modifying source translations or verifier release gates.

## 0.12.5

- Add report/strict CAR citation preflight before dependent Phase-2 pack emission.
- Clarify passive duties, source scope and Boolean question matching; include source quotations in candidate rule context.
- Add a read-only front-end audit with label-independent, distinct-policy pilot selection and isolated fresh CAR task emission.
- Add unrelated-policy CLI fixtures and a reproducible pilot runbook. Solver semantics and answer-release checks remain unchanged.
