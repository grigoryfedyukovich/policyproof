# Policy disagreement development workflow

The host authoring interface constructs typed rules and citations from declared inputs and literal excerpts. It recovers one unambiguous formatting error when possible and records what changed. The saved response and any separate correction remain traceable. Clause identifiers address the exact decoded source used for validation.

## Recover and stage SARA development inputs

Use a PolicyProof checkout with the locked runtime dependencies and the saved frozen SARA S2 policy packets, lock, and scoring receipts under `evidence/statutory-sara-s2`. Run all of these commands with fresh output paths.

```console
PYTHONPATH=backend python -m bench.policy_disagreement.sara audit evidence/policy-disagreement/sara-recovery.json
PYTHONPATH=backend python -m bench.policy_disagreement.sara stage evidence/policy-disagreement/sara-packets
```

The audit reports policy eligibility and retains the original case outcomes. A newly admitted policy has no case-level result until its cases are mapped and scored. The staged development packets bind the original and revised authoring interfaces at the same first-attempt settings. The revised interface supplies stable clause IDs and a declared policy schema. It also records development vocabulary requirements for section 63 derived from the exposed cases. These exposed SARA cases are development material.

## Freeze and score offline alternatives

The freeze requires the saved Cedar C3 source packets and terminal captures, the prior SARA section 68 development candidate, and the reviewed Cedar desk control. Scoring also requires the Cedar C2 reference and official native replay receipts.

```console
PYTHONPATH=backend python -m bench.policy_disagreement.study evidence/policy-disagreement/mutation-study
PYTHONPATH=backend python -m bench.policy_disagreement.evaluate evidence/policy-disagreement/mutation-study evidence/policy-disagreement/mutation-score.json
```

The first command enumerates typed local edits and groups them by decision behavior over the registered finite domains. SMT solves the XOR of each representative decision and the original, then selects the lowest feasible values in the registered field order. A separate interpreter replays the assignment and supplies an exhaustive-enumeration comparison. A seeded uniform sample is drawn independently of the oracle. The freeze records both scenarios, presentation order, and the reserved assignments once per pair. Timing observations are stored separately from the reproducible manifest.

The second command opens the independent references and measures original errors exposed by the frozen scenarios, along with corrections and regressions that would follow from taking the alternative. It excludes both displayed scenarios from the reserved comparison. Counts use policies and families as their units, with Cedar signed-request changes kept separate. These development checks measure scenario quality and potential repairs. Reviewer performance requires a separately registered comparison.

## Run the matched development reviewer comparison

Use the offline mutation freeze and previously qualified local native Luna launcher. The source-only, uniform-example and distinguishing-example arms use the identical two candidates in the same anonymous order. The panel takes one alternative per distinct SMT witness per executable natural policy and a small edit-diverse panel for each control. It does not use the retrospective score to select tasks. The review limit is one response per arm and task.

```console
PYTHONPATH=backend python -m bench.policy_disagreement.review_trial freeze evidence/policy-disagreement/reviewer-study --parent evidence/policy-disagreement/mutation-study
PYTHONPATH=backend python -m bench.policy_disagreement.review_trial launch evidence/policy-disagreement/reviewer-study
PYTHONPATH=backend python -m bench.policy_disagreement.review_trial seal evidence/policy-disagreement/reviewer-study
PYTHONPATH=backend python -m bench.policy_disagreement.review_score evidence/policy-disagreement/reviewer-study evidence/policy-disagreement/reviewer-score.json
```

Scoring uses a common reserved input set per task, excluding both displayed profiles. It retains every abstention, invalid response and timeout. Whole-policy agreement is a separate descriptive measure. Compare the paired differences within each source family. Keep the archived Cedar C3 policies, the reviewed Cedar control and the scoped SARA candidate separate.

## Validate a fresh-policy two-round repair pipeline

The R6 suite defines eight fresh synthetic document-policy families. A deterministic split assigns 16 profiles per family to development guards and 48 to evaluation. The freeze qualifies both the reference Cedar policies and reviewed control formulas against the official executable. It retains the guard and held-out decisions in separate operator files. Native reviewers receive the source, two candidate expressions and a scenario sampled from the development profiles. The uniform and distinguishing arms receive the same pair when the current expressions match. Only the operator uses guard decisions to adjudicate proposals.

Use `python -m bench.policy_disagreement.fresh_trial` with an installed PolicyProof environment and set `PYTHONPATH=backend` in a checkout. Run `freeze RUN` with a fresh path, then `launch RUN --stage author` and `seal RUN --stage author`. For `review1` and `review2` in order, run `prepare`, `launch`, `seal` and `lock`, each with that stage. A proposed change enters the lock only if it corrects one or more guard decisions and preserves every previously correct guard decision. An unavailable or unsuccessful reviewer leaves the last admitted formula in use. Then run `prepare`, `launch` and `seal` for stage `case`, and `python -m bench.policy_disagreement.fresh_score RUN SCORE.json`.

The first endpoint scores all 384 held-out profiles across independent families. The narrative endpoint compares direct answering, the original and guarded policies with shared machine fact extraction, and a reviewed-policy control. Each family has four complete and two incomplete requests. The fixed profiles were withheld from the repair process. The benchmark measures a reference-backed guard and fallback workflow on a synthetic domain.

## Reconstruct and scope-check the archived R6 responses

R7 uses the existing R6 captures as development material. It keeps every completed and failed attempt and reproduces the archived guard comparison against each proposal's exact original parent. The new directory owns its own immutable reconstruction and scope selections. The scoring pass opens the existing R6 reference and mapping receipts afterwards.

```console
PYTHONPATH=backend python -m bench.policy_disagreement.r7_replay freeze evidence/policy-disagreement/r7/study evidence/policy-disagreement/fresh-study
PYTHONPATH=backend python -m bench.policy_disagreement.r7_replay score evidence/policy-disagreement/r7/study evidence/policy-disagreement/r7/score.json
```

Closing-parenthesis candidates are grouped by their complete Boolean behavior. A policy is reconstructed only if the bounded edit yields unique behavior. Partial agreement across ambiguous parses has its own result. One explicitly delimited Boolean conditional can be lowered by rebuilding its typed expression. The lowered expression must agree with the original branch interpretation and the SMT compiler at every input.

The structured authoring format constructs the typed decision from acyclic steps. The host supplies scope-independent rule IDs, resolves exact citation offsets, and preserves both responses during one diagnostic correction. This interface is ready to use in a later generation study.

The scoped replay extracts supported withdrawal conditions from a narrow set of source clause patterns. It separately reports a hand-specified apprentice-bench control. SMT checks both the outside-scope difference and forbidden change directions, and a separate interpreter replays the witness. A restricted candidate also faces the original development guard. Unrecognized scopes and unsuccessful candidates leave the parent formula in use. Per-proposal counterfactual results retain the exact archived parent from each round.

## Evaluate repair preservation on fresh families

R7.7 freezes eight new Cedar source families, independent Cedar 4.16.0 references, and 16 development and 48 held-out profiles per family. The held-out cases and outcomes remain in operator custody through the treatment lock. The primary comparison is the original and scope-limited guards on identical solver-example proposals. Scope rejection, matched uniform-example review, and separately registered manual scopes are controls. The automatic extractor is the fixed R7 clause-pattern recognizer. Reviewers see the same ordered candidates and source in both examples. Each review returns a single proposed policy from the same author baseline.

Run these Python entry points with the pinned development environment and `PYTHONPATH=backend:.`. Use a fresh private study path for `RUN`.

1. Run `python -m bench.policy_disagreement.r7_transfer freeze RUN`.
2. Run `launch RUN --stage author`, then `seal RUN --stage author` through the same module.
3. For each of `correction` and `review` in order, run `prepare RUN --stage STAGE`, `launch RUN --stage STAGE`, then `seal RUN --stage STAGE`.
4. Run `lock RUN` to freeze each proposal and its source scope, then apply the development guards.
5. Run `prepare RUN --stage case`, `launch RUN --stage case` and `seal RUN --stage case`.
6. Run `score RUN --output SCORE.json` through the same module.

The budget is at most 128 isolated medium-reasoning Luna slots. It includes eight structured authors, up to eight fresh sessions correcting captured invalid author responses, sixteen reviews, and 96 narrative direct and shared mapping sessions. Admission is capped at 2,048 metered output tokens per slot. All roles retain failures and abstentions. A claimed interrupted slot is recorded without replacement. The score tracks coverage and paired changes per family, narrative outcomes including open answers, and token usage across roles and families.

## Measure clause-synthesis candidate coverage

R8.0 replays the rejected R7.7 author programs and replacement reviews in a separate directory. The forward review packet has a display question and a host-bound output. Archived replay only normalizes a target that exactly repeats the authenticated question. The diagnostic keeps the original bytes, requires the existing review citation, and preserves unresolved dependencies.

```console
PYTHONPATH=backend:. python -m bench.policy_disagreement.r8_diagnose evidence/policy-disagreement/r7-transfer/study DIAGNOSIS
```

R8.1–R8.2 use the existing R6 and R7.7 development families. One isolated Luna author interprets each source paragraph, with up to three distinct ordered readings per normative sentence. The compiler supplies all source spans and identifiers and implements default denial, grants and overriding restrictions. Cross-sentence exceptions must attach to exactly one rule. An unsupported or missing normative sentence withholds the family. Invalid sentences can receive one paragraph-local diagnostic correction while valid siblings are retained.

Run `python -m bench.policy_disagreement.r8_trial freeze RUN` in the locked development environment with `PYTHONPATH=backend:.`, then `launch RUN --stage clauses` and `seal RUN --stage clauses`. Run `correction RUN`, then `launch RUN --stage clause-correction` and `seal RUN --stage clause-correction`. Run `lock RUN` to freeze the candidate inventory before joining reference decisions, then `score RUN --output SCORE.json`.

For each family, the host enumerates up to 1,024 combinations by increasing sum of source-local preference ranks, with a stable tuple tie-break. It keeps every valid tried combination and groups policies by their complete 64-input decision vectors. The first executable combination supplies the label-free selection. Scoring reports the retrospective fixed-profile oracle, unanimous predictions, and narrative behavior against the original archived fact mappings. The oracle is computed only after the candidate lock.

### Replay fallback, repair individual sentences and expand candidate behavior

Use the frozen R8 archive as `ARCHIVE`. With the locked development Python and `PYTHONPATH=backend:.`, run `python -m bench.policy_disagreement.r83_portfolio ARCHIVE PORTFOLIO`. The two fallback policies select by compile status at family level and use the archived mappings. The optional `--comparison` flag checks the supplied family CSV against the instantiated policies and per-profile decisions.

For targeted repair use `python -m bench.policy_disagreement.r83_recovery freeze RECOVERY --archive ARCHIVE --portfolio PORTFOLIO`. Run `launch RECOVERY --stage priority` and `seal RECOVERY --stage priority`, then prepare the remaining batch with `remaining RECOVERY` and repeat launch and seal with `--stage remaining`. Run `correction RECOVERY` followed by launch and seal with `--stage sentence-correction`. Run `lock RECOVERY`, then `score RECOVERY --output RECOVERY_SCORE.json`. Each packet asks for exactly one unresolved sentence in source context. One further attempt is reserved for newly captured invalid responses. Unaffected policy objects and existing sentence choices stay frozen.

Use `python -m bench.policy_disagreement.r83_alternatives freeze RECOVERY EXPANSION` to add source-linked alternative restrictions and exception attachments. Run `score RECOVERY EXPANSION --output EXPANSION_SCORE.json` after the lock. The expansion keeps the recovered selection, uses the same combination budget, deduplicates by the complete finite behavior, and reports the retrospective oracle and trace of the original unanimous errors. The templates apply to a bounded set of source constructions in this development panel.

### Measure information from trusted development questions

Run `python -m bench.policy_disagreement.r83d_trial export RUN --r83 R83_EVIDENCE` to authenticate the frozen R8.3 expansion and export the 64 candidate vectors, permitted profile indices and recovery-portfolio incumbents. Run `plan RUN` to freeze optimal trees for each budget from zero through three. Planning uses only candidate predictions and development indices. It reports separate trees for minimizing the worst-case number of distinct development signatures and the worst-case number of remaining full behaviors.

Use `select RUN` to apply trusted answers to permitted development profiles. Consistent observations prefer the incumbent among surviving policies and otherwise use frozen order. Contradictions fall back to the incumbent. The uniform control uses a frozen ordering and also reports the exact expectation over equally likely profile subsets. Run `score RUN --output SCORE.json` only after selection. This joins the archived reserved labels and shared mappings. All stages run offline without new model sessions.

### Evaluate a fallible reader at two questions per family

Run `python -m bench.policy_disagreement.r83e_design design OFFLINE --prior R83D_STUDY`, then `controls OFFLINE` and `score OFFLINE --output OFFLINE/score.json`. This replays the trusted budget-two result, freezes one random splitting tree and the original uniform draw, calculates the exact conditional random-splitting expectation, and tests a flip or abstention at each visited adaptive node.

Run `python -m bench.policy_disagreement.r83e_trial register RUN --offline OFFLINE`, followed by `launch RUN`, `seal RUN`, `select RUN` and `score RUN --output SCORE.json`. The registry deduplicates complete source and request packets across all branches and arms. Packets contain no case IDs, development decisions, candidate predictions or receipts. Each fresh reader session returns a verdict and source-grounded support. Invalid, timed-out, abstained or contradictory paths keep the incumbent. The selector seals policies before scoring with the original reserved decisions and mappings. Per-packet, on-path and off-path token usage are preserved separately.

### Expand singleton inventories and recover unanswered mappings

Run `python -m bench.policy_disagreement.r83fg_replay BASELINE REPLAY.json` to join all 96 archived requests, tabulate direct versus random distinguishing answers, and replay the fixed direct fallback on timed-out or abstained mappings.

Use `python -m bench.policy_disagreement.r83f_expansion register-authors AUTHORS --baseline BASELINE --expansion EXPANDED --offline REPLAY.json`, then `launch AUTHORS` and `seal-authors AUTHORS`. Freeze the typed compositions with `freeze STUDY --baseline BASELINE --expansion EXPANDED --authors AUTHORS`, then `register-questions STUDY --baseline BASELINE`. Dispatch with `launch STUDY/questions`, then `seal-questions STUDY`, `select STUDY --baseline BASELINE` and `score STUDY --baseline BASELINE --output POLICY.json`. The authoring trigger is a singleton vector inventory. Both arms have two independent sessions per eligible family. Questions use the same random-split algorithm and precommitted seed across arms and reuse already captured byte-identical packets.

Run `python -m bench.policy_disagreement.r83g_mapping register MAP --baseline BASELINE --offline REPLAY.json`, then `launch MAP` and `seal MAP`. Run `score MAP --baseline BASELINE --output MAPPING.json` to score mapping recovery independently against frozen reviewed and automatic policies. Supply `--policy STUDY` to score the policy-only and combined comparisons on the same narrative requests. Mappings retain exact supporting excerpts and keep unmentioned coordinates absent.

### Run a prospective Cedar transfer panel

Use the locked development Python with `PYTHONPATH=backend:.`. Run `python -m bench.policy_disagreement.r84_replay EVIDENCE REPLAY.json` to reproduce the development selections and recoveries, including the paired comparison and native Cedar replays for the policies that passed all narratives.

For independent custodian inputs use `python -m bench.policy_disagreement.r84_panel screen FAMILIES.json SCREENED.json --archive R8_STUDY`. This qualifies full native reference behavior and excludes aligned archived behaviors. After independent prose-to-reference review, run `freeze SCREENED.json PANEL --review REVIEW.json` through the same module. The freeze enrolls up to one representative of each behavior or structural family in the registered ordering. It stores source text and permitted profiles separately from the reserved reference, and withholds narratives until after policy selection.

Run `python -m bench.policy_disagreement.r84_run freeze STUDY --panel PANEL --replay REPLAY.json`, then `author STUDY`, `select STUDY`, and `narratives STUDY`. The same module's `run STUDY` executes these three steps in order. Each batch seals its exact packets and native captures, and a resumed run verifies earlier artifacts before advancing. To verify and score the sealed run, use `python -m bench.policy_disagreement.r84_score STUDY SCORE.json`. Inference receives source text, input schema and permitted profiles. The scorer joins the locked policy choices, partial mappings and independent Cedar labels, with family-level resampling and native counterexample replay.

### R8.5 offline replay

Pass the R8.4 evidence directory containing `study`, `transfer-results.json`, `transport-sensitivity.json`, and `transport-attestations.json` to `python -m bench.policy_disagreement.r85_replay freeze ARCHIVE REPLAY`. Use a fresh replay directory. Then run `python -m bench.policy_disagreement.r85_replay score REPLAY` to score the frozen routes and inventory bounds against the independent Cedar references. Both commands use archived replies. The original R8.4 runner remains available for its sealed receipts. Future whole-policy authoring can use `r85_contract.packet` and `r85_contract.admit` for a schema-backed response with packet and author binding.

To qualify that contract on the eight development families, run `python -m bench.policy_disagreement.r85_qualification prepare R84_EVIDENCE R85_EVIDENCE STUDY`. Run `live STUDY` through the same module to issue one isolated Luna slot per family, then `score STUDY SCORE.json` to replay the sealed replies against native Cedar. The scorer also evaluates the three historically missing policies on their archived narrative mappings and direct replies.

For the paired host-composition test, run `python -m bench.policy_disagreement.r85_composition_trial prepare QUALIFICATION STUDY` with the whole-policy qualification directory, then `live STUDY` and `score STUDY SCORE.json` through the same module. The authors submit grants and restrictions with local clearances. The host wires them into a single decision and records their source spans.

To replay context-link rejections from that test, run `python -m bench.policy_disagreement.r85_context_replay STUDY SCORE.json CONTEXT.json`. The replay resolves acyclic context links to their executable sentences and preserves the sealed score alongside the revised admission records.

For the source-check comparison, run `python -m bench.policy_disagreement.r85_source_trial prepare COMPOSED_QUALIFICATION STUDY`. Run `offline STUDY SAVED.json` to apply the checks to the prior replies. Run `live STUDY` and `score STUDY SCORE.json` to qualify the source-annotated prompts on the same families. The checks recognize explicit requirement forms and necessary qualifiers in a closed set of source grant forms. Scores retain the unchecked interpretation, the checked decision and any source-linked findings.

### R8.6 independent hybrid comparison

Use `python -m bench.policy_disagreement.r86_panel screen CANDIDATES R8_ARCHIVE R84_PANEL SCREENED.json` for native reference checks and novelty screening. Supply `--initial-screen FIRST.json` when extending a screened pool so its existing order is preserved. After independent prose review, run `freeze SCREENED.json REVIEWS.json PANEL` through the same module.

Run `python -m bench.policy_disagreement.r86_run freeze STUDY PANEL DEVELOPMENT_SCORE.json` to bind the independently screened panel, qualified authoring method, prompts and slot limits. The same module's `author STUDY` step seals policies before `narratives STUDY` issues requests. Use `run STUDY` to execute both steps in order. The direct arm answers every registered narrative. The hybrid preserves formal decisions including OPEN, and uses the same direct reply when formal verification is unavailable. When no policy executes, the hybrid skips mapping.

Run `python -m bench.policy_disagreement.r86_score STUDY SCORE.json` after both stages seal. Scoring reports the paired family-level comparison, policy fidelity, native Cedar witnesses, observed research usage and standalone costs for each actual route.

### R8.7 matched policy authors

Run `python -m bench.policy_disagreement.r87_audit R86_EVIDENCE AUDIT.json` to reconstruct every archived request and replay the wrong formal verdicts over their compatible Cedar profiles. Run `python -m bench.policy_disagreement.r87_trial freeze STUDY R86_EVIDENCE AUDIT.json` to register the 64 source-only author slots. Both arms reuse the byte-identical R8.6 author prompts and share effort, timeout, output cap, and admission rules.

Run `live STUDY` through the same trial module to capture and seal both author arms, then run `python -m bench.policy_disagreement.r87_score STUDY SCORE.json` to compare standalone replacements and agreement routing. The comparison preserves the 32 original direct fallback outcomes, uses the 160 archived accepted mappings, and charges the direct attempts called by each estimated route.

### R8.8 source-scope replay

Run `python -m bench.policy_disagreement.r88_replay seal STUDY R87_EVIDENCE REVIEW_INBOX`
to bind two blinded Luna readings to the five fixed source policies. The inbox holds
the exact source packet and source IDs, plus the native event log, prompt and
reply for each original and schema-correction session. Check all named Boolean
profiles with `python -m bench.policy_disagreement.r88_replay diagnose STUDY`.
This command seals each scope decision before the Cedar tables are consulted.

Run `python -m bench.policy_disagreement.r88_score STUDY SOL_ERRORS.csv SCORE.json`
to compare the locked findings against Cedar and recompute the archived Sol
routes and costs. Any recovered formula is the unchanged saved submission.
The replay preserves the R8.7 captures, scores and reference labels.

### R8.8c prospective scope comparison

Use `r88c_panel.screen` to qualify fresh candidates against native Cedar, the
development archive and the complete R8.4 and R8.6 screened pools. Provide
independent prose/reference decisions for every screening survivor to
`r88c_panel.freeze`. Keep the native Cedar policies, formulas and expected
decisions in panel custody.

Run `python -m bench.policy_disagreement.r88c_trial STUDY PANEL` to freeze the
paired study after enrollment. The protocol binds the same author and direct
packets across models. Use a single saved Sol submission per family for both
admission checks. Only the revised check can release an otherwise executable
submission with exclusively scope findings, and only after two independent
source-only readings support the unchanged formula. Preserve the same mapping
and fallback replies under both routes. Evaluate admission against the full
enrolled cohort, including families with no executable candidate.

With the trial already frozen, run
`python -m bench.policy_disagreement.r88c_run prepare STUDY` to seal the receipt
runner and scorer hashes. Run the module with `source STUDY` to capture authors
and source readings, or with `run STUDY` to complete the trial. Restarting
`run` reuses sealed receipts and preserves claimed,
interrupted slots. Mapping and direct retries are limited to the registered
eligible failures.

Run the module with `verify STUDY` to attest the full receipt chain offline,
then run `python -m bench.policy_disagreement.r88c_score STUDY SCORE.json`. The scorer
opens the Cedar reference after replaying the sealed receipts. The secondary
agreement method uses formal decisions when both revised authors agree over
the mapped request and direct Luna otherwise. Both Sol admission checks use
the same direct Luna fallbacks. Direct Sol is reported independently.

### Versioned source-reader contract

The next reader contract uses host-issued sentence IDs for grants, barriers,
scope and clearances. It records occurrence-specific source spans even when
text repeats. The response schema requires an explicit action, Boolean terms,
barrier scope and a clearance list. A reading must account for every
substantive sentence through cited rules, linked context or an unresolved
entry. Unresolved entries prevent that reading from supporting release. These
checks establish structural coverage and provenance. Source fidelity still
depends on the readings.

Generate a source-only packet with
`python -m bench.policy_disagreement.r88_reader_contract packet POLICY.txt PACKET.json`.
Validate a saved reader response with
`python -m bench.policy_disagreement.r88_reader_contract validate PACKET.json REPLY.json RECEIPT.json`.
For a future paired study, pass two independently captured reply byte strings
under `reviewer-1` and `reviewer-2` to `r88_reader_contract.paired_admission`.
It applies the existing full-profile scope check to the unchanged author
submission. The R8.8c runner and its sealed trial continue to use the original
reader contract.

### Clearance eligibility diagnostic

Run `python -m bench.policy_disagreement.r88_clearance_check PACKET.json REPLY.json RECEIPT.json`
to validate a versioned reader reply and check each clearance over all 64
profiles. A `no_eligible_grant` finding means the clearance can fire, but every
grant it affects remains ineligible at each firing profile. The receipt links
the finding to source sentence IDs and includes a firing profile with each
affected grant's unmet terms.

The diagnostic reports unreachable clearances and incomplete grant coverage
separately. Eligibility is evaluated before barriers, so a separate barrier
can still deny an eligible grant. The diagnostic is advisory and leaves the
reader receipt and the admission decision intact.

### Clearance-aware admission

`r88_clearance_admission.paired_admission` is an opt-in gate for executable
policies with explicit approval-clearance wording. The source cue carries its
sentence ID and character span. It routes the whole candidate to review, so a
denied request can be challenged even when the old necessary-grant check saw
no suspect allow. The cue recognizer covers a narrow set of positive English
phrases and does not try to infer their logical scope.

The gate requires two independently captured v2 source-only responses. Every
retained reading must cover the source, cite each cue in a grant or clearance,
and agree with the submitted formula on all 64 profiles. A held candidate
keeps its original formula in the unchecked receipt. The audit records
disputed allows and denials separately. The caller supplies both saved
replies and is responsible for capture independence. Policies without a cue
follow the existing paired gate. Historical replays continue to call their
registered gate directly.

To inspect source cues or replay a submitted candidate from local captures,
use the following commands. Omit a reviewer flag to record missing evidence.

```sh
python -m bench.policy_disagreement.r88_clearance_admission cues POLICY.txt CUES.json
python -m bench.policy_disagreement.r88_clearance_admission admit AUTHOR.json REPLY.json \
  READER.json RECEIPT.json --reviewer-1 FIRST.json --reviewer-2 SECOND.json
```

### Scoped authoring contract

`r89_scoped_author` issues a self-bound, source-only author packet for one
complete translation. It reuses the cited grant and barrier structures from the
source-reader contract. Each barrier explicitly names its affected grant keys
or declares global scope. Approval can clear a named barrier while other
barriers and grant prerequisites continue to apply. The host compiles the
submitted structure into a typed Boolean formula with default denial.

Use the packet JSON as the complete author prompt, including its embedded
`author` and `packet_sha256`. Use `admit` to validate the saved response and
compile the decision. Read and edit can use separate grant keys when the
source gives the two actions different clearance conditions.

```sh
python -m bench.policy_disagreement.r89_scoped_author packet POLICY.txt AUTHOR_ID PACKET.json
python -m bench.policy_disagreement.r89_scoped_author admit PACKET.json REPLY.json RECEIPT.json
```

The receipt preserves the typed response and host-resolved citations. It flags
unresolved source evidence, unlinked clearance cues, and clearances whose
affected grants are ineligible on every firing profile. It also lists the
profiles affected by each clearance, which can expose shadowing by another
barrier. Compiled formulas from flagged submissions are retained for diagnosis.
The author checks establish structural validity and some scope properties.
Source fidelity remains a separate review task.

### Grant-level document qualifiers

`r89_grant_qualifier_guard` checks supported source phrases such as an active
nonmember owner's grant to edit an unrestricted document with or without
approval. It evaluates the effective permissions of the cited grant on all
64 profiles, applying its own local barriers and any global barriers. This
isolates the permissions contributed by the cited grant. A supported
reading clearance leaves a separate editing qualifier in force. Explicitly
linked clearance scopes and unresolved exception wording are recorded in the
receipt so reviewers can see which qualifiers the check deferred.

Use the same scoped author packet and saved reply. The guard holds a grant
that permits a request outside a protected document qualifier. Its receipt
includes the cited sentence, offending profile indices, concrete facts and
the original compiled formula for review.

```sh
python -m bench.policy_disagreement.r89_grant_qualifier_guard PACKET.json REPLY.json RECEIPT.json
```

### Chained qualifiers and local barrier scope

`r89_scoped_source_guard` extends the grant-level check to complete clauses
with supported chains of document, approval and activity qualifiers. It also
checks a global document barrier cited entirely to one local grant. A finding
requires a concrete profile where the barrier suppresses an independent,
explicitly qualified grant after the remaining barriers apply. Ambiguous
document prohibitions are recorded for review. The receipt retains the
submitted formula, the two source sentences, and the disputed profiles.

```sh
python -m bench.policy_disagreement.r89_scoped_source_guard PACKET.json REPLY.json RECEIPT.json
```

### Either-category grants and overriding prohibitions

`r89_scoped_source_guard_v2` includes grants that explicitly cover either
document category when looking for independent routes suppressed by a local
barrier. It recognizes supported complete overriding-prohibition clauses as
denials, so they leave document qualifications on other grants in force. The
scope check excludes profiles already denied by a recognized source prohibition
and retains ambiguous exception wording for review.

Use the same scoped author packet and first reply. Both checks preserve the
original compiled formula and attach source-linked counterexamples.

```sh
python -m bench.policy_disagreement.r89_scoped_source_guard_v2 PACKET.json REPLY.json RECEIPT.json
```

Use the final-decision guard to check whether the compiled policy permits
any profile that a recognized overriding prohibition denies. It checks all
64 Cedar profiles, so omissions and barriers scoped too narrowly can
produce the same source-linked finding. A hold preserves the compiled
formula and records the violating profiles. The receipt identifies actions
deferred for review when a possible waiver cannot be linked to a grant.

```sh
python -m bench.policy_disagreement.r89_global_prohibition_guard PACKET.json REPLY.json RECEIPT.json
```

Version two of the final-decision guard also recognizes complete
conditional clauses that deny a suspended requester's access to a stated
document category regardless of which grant applies. It checks both
actions for that category. Clauses with additional conditions, exceptions,
or a denial scoped to one grant require separate interpretation.

```sh
python -m bench.policy_disagreement.r89_global_prohibition_guard_v2 PACKET.json REPLY.json RECEIPT.json
```

### Grant scope and approval predicates

The denial-scope guard builds an independent decision table when the full
source fits its supported Cedar grammar. A local denial names the matching
source grant. An approval waiver lifts only the applicable denial and the
request must still meet a grant's prerequisites. The receipt shows false
permissions and false denials, including which grants and denials determine
a source decision. Unrecognized clauses and ambiguous references are reported
with their source IDs. They leave the earlier guards' disposition in effect.

```sh
python -m bench.policy_disagreement.r89_denial_scope_guard PACKET.json REPLY.json RECEIPT.json
```

### Structured source review

This gate checks an unchanged scoped-author submission against two typed
source-only reviews. Use the versioned reader schema to cite each grant,
denial condition, denial scope, and waiver by its issued sentence ID.
A local denial names the grant keys it affects. A clearance is the waiver
for its enclosing denial and leaves the grant's own prerequisites in force.

Each review slot gets a separate, source-bound packet. Supply independently
captured replies and preserve every plausible interpretation. The gate
requires operative citations for each non-host sentence and agreement on all
64 Cedar profiles. Context links may supplement operative citations. Missing,
invalid, abstaining, incomplete, or disagreeing reviews yield
`review_required`. A shared reading that disagrees with the candidate yields
`flagged` and identifies the false permissions and denials. A held submission
keeps its formula only in `unchecked`. Existing author-side holds still
apply. Citations establish provenance and coverage. Semantic fidelity depends
on the supplied source reviews.

```sh
python -m bench.policy_disagreement.r89_structured_source_review packet POLICY.txt reviewer-1 FIRST-PACKET.json
python -m bench.policy_disagreement.r89_structured_source_review packet POLICY.txt reviewer-2 SECOND-PACKET.json
python -m bench.policy_disagreement.r89_structured_source_review admit AUTHOR.json REPLY.json RECEIPT.json \
  --reviewer-1 FIRST-REPLY.json --reviewer-2 SECOND-REPLY.json
```

### Review recovery and timeout retry

The version-two admission command accepts the same review packets. It can
recover a complete JSON object followed by at most two surplus closing
delimiters. The original first-response hash and recovered payload hash
are recorded separately. The recovered object passes the usual schema,
packet binding, coverage, and agreement checks.

The capture runner registers two separate Luna review slots for one source.
Each slot has one initial attempt and one optional retry on a timeout with
startup events alone. Both attempts use the same frozen prompt in separate
isolated sessions. Each attempt retains its own native events, first response,
available token telemetry, and disposition. An interrupted claim or a timeout
after response activity goes to review. The admission command can consume the
sealed captures directly or take individual reply files.

```sh
python -m bench.policy_disagreement.r89_source_review_capture prepare POLICY.txt RUN
python -m bench.policy_disagreement.r89_source_review_capture launch RUN
python -m bench.policy_disagreement.r89_structured_source_review_v2 AUTHOR.json REPLY.json RECEIPT.json --capture RUN
```

### Host-bound source reviews

`r89_host_bound_review` issues content-only reviewer prompts. Each capture has
a unique ID and a separate registered prompt for each slot. The same prompt
is used for an eligible startup-timeout retry. Before sealing the capture,
the host verifies each selected reply against the registered prompt, the
native session journal, and the first response in the event stream.

Admission uses the sealed capture and rechecks the saved evidence. Each
review receipt includes the source, packet, prompt, response, and journal
hashes alongside the slot and session ID. The model supplies the reading and
its citations. The host supplies the packet binding after verification.
Keep the capture directory under trusted local custody. Its snapshots allow
replay after the native sessions end. The older reply-file commands use
their original packet-hash checks.

```sh
python -m bench.policy_disagreement.r89_host_bound_review prepare POLICY.txt RUN
python -m bench.policy_disagreement.r89_host_bound_review launch RUN
python -m bench.policy_disagreement.r89_host_bound_review admit AUTHOR.json REPLY.json RUN RECEIPT.json
```

### Archived per-request source-review replay

`r89_request_replay` reconstructs each retained source reading's decisions
from its validated evidence. It distinguishes reader disagreement, conflict
with the candidate, and incomplete evidence for each profile. An incomplete
pair withholds support for all profiles and retains known contradictions for
diagnosis. This replay describes support relative to the retained readings.
The archived admission commands keep their whole-policy behavior.

The R8.9a study seals this ledger before comparing it with native Cedar.
Its local evidence includes the dispute-only diagnostic, strict per-profile
replay, and scoring-only comparisons of the registered ambiguity controls.

### Source-target alternatives

`r89_source_alternatives` accepts a typed source-only frame of grants, barriers,
waivers, and target references. A shared reference uses the same assignment in
every linked clause. The host considers global and compatible grant scopes,
and checks that a waiver overlaps its target barrier on an eligible grant.
Cited exclusions and typed incompatibilities remain in the receipt. Equivalent
complete readings share a decision class and retain their individual source
links. Incomplete, empty, and truncated results require review. The frame is
an independent source interpretation and needs its own source-fidelity check.

```sh
python -m bench.policy_disagreement.r89_source_alternatives POLICY.txt FRAME.json ENUMERATION.json
```

### Must and may decision regions

`r89_decision_regions` combines trusted, independently sourced frames with the
complete readings in an attested review capture. It constructs the Boolean
conjunction and disjunction of the retained decision classes. A local verdict
requires agreement between all retained readings and the candidate on every
compatible completion. OPEN represents supported completions with different
decisions. Disagreement between policy readings requires review and supplies
a witness with both source-linked classes. An incomplete or truncated frame
holds all profiles. The original gate must pass for whole-policy release.

The frames file maps each reviewer slot to its validated source-only frame.
The optional facts file contains the known Boolean fields for one request.

```sh
python -m bench.policy_disagreement.r89_decision_regions PACKET.json REPLY.json CAPTURE FRAMES.json RESULT.json --facts FACTS.json
```

### Independent source-frame capture

`r89_frame_review` issues two content-only, source-bound frame packets. Each
reader describes grants, barriers, and unresolved target references without
seeing the candidate or reference implementation. The host verifies the slot,
prompt, source, reply, and native session before sealing. The captured frames
feed the enumerator and decision-region gate. Frame validation failures remain
visible and withhold the affected policy's local decisions.

```sh
python -m bench.policy_disagreement.r89_frame_review prepare POLICY.txt FRAME_CAPTURE
python -m bench.policy_disagreement.r89_frame_review launch FRAME_CAPTURE
```

### Schema-constrained inline review

`r814_structured_capture` issues two isolated Luna reviews of a synthetic
Cedar policy. It registers the response schema before launch and passes it to
the native Codex CLI. The host attests the first response, validates its JSON,
and passes the decoded inline frame to the existing target compiler. An
unstated Boolean condition is represented as `null`. Explicit `false`
remains a negative condition. A `direct` target applies to every named rule.
A `one_of` target preserves the named alternatives for enumeration.

Run from the repository root with the development dependencies installed.
`reviews` replays sealed evidence and reports both slots, including failures.

```sh
PYTHONPATH=backend:. python -m bench.policy_disagreement.r814_structured_capture prepare POLICY.txt CAPTURE
PYTHONPATH=backend:. python -m bench.policy_disagreement.r814_structured_capture launch CAPTURE
PYTHONPATH=backend:. python -m bench.policy_disagreement.r814_structured_capture reviews CAPTURE
```

### Certified direct-waiver review

Use the versioned waiver replay on a sealed structured capture to check
empty reviews with exact direct targets. It removes a redundant
`approved:false` restriction term only when existing exact waivers cover
every newly active grant and profile. Admission also checks that the
recovered policy matches the submitted decision on all 64 Cedar profiles.
Uncertain bindings retain their original outcomes. The receipt keeps the
attested response hash and records the normalized response hash and
certificates.

```sh
PYTHONPATH=backend:. python -m bench.policy_disagreement.r816_waiver_review CAPTURE
```

### Certified vacuous local restrictions

`r823_vacuous_scope_review` replays a sealed structured capture with certified
direct-waiver admission. When admission has no compatible bindings, it can
recover a restriction with explicit local targets if its condition and each
named grant condition are disjoint on all 64 Cedar profiles. All local scopes
and waiver targets in the reply must be explicit and fixed. The recovered reading
retains the original grants, restriction conditions, source citations and
attached waivers. Operative restrictions and their waivers still pass the usual
compatibility checks. A second finite evaluator checks the complete
decision vector before issuing the certificate. The certificate lists the
recovered restrictions and their exact grants and binds the decision vector
alongside the original packet and response hashes.

```sh
PYTHONPATH=backend:. python -m bench.policy_disagreement.r823_vacuous_scope_review CAPTURE
```

### Certified targets within joint local restrictions

`r825_vacuous_target_review` extends certified recovery to explicitly bound
joint restrictions that affect some grants and have zero overlap with others.
The certificate lists the disjoint grant targets and the overlap count for
every named grant. The admitted reading retains the complete authored target
set and its waivers. Any restriction with an operative target still goes
through the usual waiver-compatibility check on its full scope. An independent
finite evaluator must agree with the compiled decision on all 64 Cedar profiles.
Existing successful admissions, including earlier certificates, are reused.

```sh
PYTHONPATH=backend:. python -m bench.policy_disagreement.r825_vacuous_target_review CAPTURE
```

### Source-bound approval waiver locators

`r827_waiver_locator_review` can recover a sole approval waiver whose quote
or rule locator failed source validation. It checks a supported named local
restriction or an adjacent two-grant suspension restriction. The literal
grant names and actions must identify the complete submitted direct scope.
Duplicate declarations, competing restrictions, and uncertain targets leave
the original admission in place. The candidate keeps the submitted rule
conditions and proceeds through the existing admission checks.

The `waiver_resolution` receipt records the source spans, original and resolved
targets, original validation error, and hashes for the resolved reply. The top
level retains the original captured response and packet hashes.

```sh
PYTHONPATH=backend:. python -m bench.policy_disagreement.r827_waiver_locator_review CAPTURE
```

### Explicit document categories

`r818_category_capture` registers operator-approved values for the Cedar
`restricted` attribute. Each declaration names one issued sentence, quotes
its category phrase, and supplies the Boolean requirement for one grant
whose first citation is that sentence. Use `inventory` to get the source
hash and sentence IDs.
For a source with a grant for sealed records, a declaration file has this shape.

```json
{
  "source_sha256": "<source hash from inventory>",
  "grants": [
    {"sentence_id": "source:p0001.s01", "phrase": "sealed records", "restricted": true}
  ]
}
```

The host verifies the source hash and quoted phrase before registration.
An omitted category condition can be filled from its declaration. A
conflict, a declaration used as a secondary citation, or a declaration
that matches zero or multiple grants withholds the review. Use a separate
source sentence for each declared grant.
The receipt binds the declaration file, the attested reply, and the
grounded frame used for certified waiver review.

```sh
PYTHONPATH=backend:. python -m bench.policy_disagreement.r818_category_capture inventory POLICY.txt
PYTHONPATH=backend:. python -m bench.policy_disagreement.r818_category_capture prepare POLICY.txt DECLARATIONS.json CAPTURE
PYTHONPATH=backend:. python -m bench.policy_disagreement.r818_category_capture launch CAPTURE
PYTHONPATH=backend:. python -m bench.policy_disagreement.r818_category_capture reviews CAPTURE
```

### Explicit grant activity diagnostics

`r821_activity_review` checks operator-approved activity conditions on a
sealed category capture. Use the category capture's `inventory` command to
get the source hash and sentence IDs. Quote the relevant phrase and give the
action and required Boolean value for `suspended`. Use `false` for a grant
that requires an active actor and `true` for a grant that requires suspension.

```json
{
  "source_sha256": "<source hash from inventory>",
  "grants": [
    {"sentence_id": "source:p0001.s01", "phrase": "Active members", "action": "edit", "suspended": false}
  ]
}
```

```sh
PYTHONPATH=backend:. python -m bench.policy_disagreement.r821_activity_review CAPTURE ACTIVITY.json
```

The host checks the source hash and exact quote. The declaration applies to
the grant whose first citation uniquely names the issued sentence. Supply
`any` when the source activity requirement applies to any action in that
grant. The diagnostic checks each executable binding separately over all
64 Cedar profiles, including its restrictions and waivers. It records
omissions, conflicts, and whether existing restrictions mask them. Findings
include a concrete request the cited grant permits outside its declared
eligibility. Unresolved bindings and unavailable reviews have distinct
outcomes. The receipt hashes the canonical declarations and keeps the
original admission result and capture attestation. Category grounding,
grant activity review, and approval of the source declaration remain
separate operations.

### Opt-in grant activity guard

Run R8.30 on a sealed structured review capture with an independently reviewed
activity declaration file in the format above.

```sh
PYTHONPATH=backend:. python -m bench.policy_disagreement.r830_activity_guard CAPTURE ACTIVITY.json
```

The guard checks a missing `suspended` condition only when the declaration
identifies the grant's sole citation and exact action and the diagnostic
finds an ineligible permit. The finite evaluator verifies that each affected
grant loses exactly its flagged permits, all other routes keep their decisions,
and the amended policy agrees with the compiler on all 64 Cedar profiles.
Conflicts and uncertain bindings can block an amendment.

Each output row contains the original R8.27 admission fields, including its
attestation and enumeration. The nested `activity_guard` records the diagnostic
and whether an amendment applied. An applied amendment includes the amended
enumeration, the original and candidate hashes, and the removed permits for
each changed binding. In Python, use `r830_activity_guard.reviews` for a capture
or `admit` for one structured reply. Pass a returned reviewer row to
`effective_enumeration` to select the guarded decision classes. Verify a
saved result by replaying its sealed capture and reviewed declarations.

### Source-only activity declaration proposals

Generate activity declarations for review from a synthetic Cedar policy source.

```sh
PYTHONPATH=backend:. python -m bench.policy_disagreement.r834_activity_extractor POLICY.txt
```

The extractor keeps the exact issued sentence and outputs the activity
manifest format above. It binds `whose account` to the grant subject and
accepts an explicit requester or requester account in a restrictive
condition. Pronouns and implicit actor conditions require a simple resource
clause with a single referent. Clauses about another owner's suspension or
an unspecified account require source review. Review the proposals against
the original policy before supplying a declaration file to the activity guard.

### Matched narrative evaluation

`r89_narrative_transfer` shares one observed fact mapping and one direct
fallback across formal methods. A request with any withheld completion goes
to fallback. When supported completions disagree, OPEN remains a formal
answer. `r89_frame_review_recovery` retains malformed JSON as an invalid
review slot while verifying the original capture seal and retaining the
other reply. Both helpers are used in the sealed R8.9e narrative replay.

### Source-grounded frame recovery

`r810_frame_grounding` replays unusable frames against their exact source
sentences before applying the original validator. It reconstructs a bounded
literal grant-suspension clause, distinguishes approval independence from a
waiver, and factors one explicit document clearance into its eligible grant.
Miswired waiver references can be reopened across all compatible barriers.
The receipt preserves source anchors, the original frame hash and every
attempted transformation. Complete and truncated enumerations retain their
original disposition. The paired-review and author gates still apply.

`r810_frame_scope` adds exact binding for an explicit restriction on both
preceding grants when the source declares one grant per action. It preserves
later grants and limits the cited waiver to its named action. It also resolves
an unresolved alias when the reply gives one exact issued citation to a
supported suspension clause. Both rules operate on unusable frames only.

`r810_frame_roles` checks the source even when enumeration is structurally
complete. Bounded clause patterns distinguish an approval prerequisite from
a waiver, preserve independent suspension restrictions, and enumerate one
local target per reading for a named singular grant. An explicit plural
clause must cover both antecedents. The checker records a source conflict
when it cannot establish that scope from the supported construction.

`r810_frame_document` restores an omitted document category on a recognized
independent grant when its other terms match the source and the grant can
actually permit requests outside that category. The receipt identifies the
grant, source sentence and affected profiles. An applicable clearance defers
the change. If narrowing changes the feasible target bindings, the frame is
withheld for source review.

`r810_frame_approval` handles a literal grant ending in “even without
approval.” When the existing grant already allows either approval state, it
removes a redundant waiver conditioned on the absence of approval and citing
only that grant sentence. It preserves independent barriers and defers if a
separate approval requirement could apply or the waiver has shared references
or other source evidence.

`r810_frame_scope_preservation` localizes a single global document restriction
when the source explicitly binds it to the two preceding grants and specifies
the action its clearance applies to. The rewritten frame must pass the source
checks, reproduce all 64 decisions, and pass an SMT equivalence check. A
proposed rewrite that changes a decision leaves the original hold in place and
records the changed profiles and a counterexample.

`r810_frame_approval_prerequisite` moves a literal “with approval” prerequisite
onto the cited grant when a reply encoded it as an approval-only waiver. It
checks that the grant's remaining terms match the source and that the waiver
and its reference cite that sentence alone. Separately sourced clearances and
barriers retain their roles. For an already executable frame, the rewrite
preserves the other target bindings and must add no permissions.

`r810_frame_universal_scope` binds an explicit suspension clause such as
“none of the reading grants applies” to every grant that can authorize the
named action during suspension. It removes subset readings only when the
full-scope decision classes and all other reference bindings survive replay.
References with separate evidence, shared targets or a possible clearance
remain subject to source review.

`r810_frame_literal_grant` restores an omitted document qualifier or removes
an unsupported activity condition on one explicitly sourced grant. It checks
that surrounding clauses are separate grants or independently scoped rules for
the other action. Every surviving target binding must still be feasible, and
each changed decision must fall within the source-backed change to that grant.

`r810_frame_reference_recovery` repairs an invalid frame when the explicit
two-grant restriction and action-specific clearance identify the reference
roles. It uses exact citations to attach uniquely identified references or
separate a shared alias. It then runs the existing plural binder and checks
the whole frame. Ambiguous aliases, separate evidence and unresolved source
conditions keep their prior disposition.

`r810_frame_separate_approval` binds a separately stated literal approval
prerequisite to a unique clause with the named action and roles. It checks
both the source declarations and the submitted grants for competing targets.
It can replace an exclusively cited waiver or resolve an anchored note about
the prerequisite. Executable inputs must preserve the other bindings and
gain no permissions.

`r810_frame_approval_exception` reconstructs a literal approval requirement
for the named action and document category together with its adjacent role
exception. The host binds the waiver to the recovered restriction alone and
replays every profile to check the restriction's effect. Independently
authored grants, denials and clearances retain their roles. Competing evidence
or a clearance with an uncertain target keeps the frame withheld.

`r810_frame_plural_uncertainty` resolves a narrowly identified review note
about the request's approval or the role of a later independently stated
grant. It verifies the two preceding grants and action-specific clearance,
restores a missing literal document category, and checks the whole scoped
decision table against the clause conditions. Other review doubts stay held.

`r810_frame_source_constraints.recover` applies source constraints to an
executable frame. Pass `stages=("roles",)`, `("waivers",)`, or `("groups",)`
to measure one check in isolation, or use the default to run all three.

- Clause roles require an affirmative source grant for eligibility. An explicit
  approval requirement and its sole exception can restrict and clear an existing
  grant. The checker independently replays every binding and records the source
  span and affected profiles. A detected role conflict with no verified repair
  is held for review.
- Waiver targets bind the clearance to an identified restriction. The receipt
  records the waiver, restriction and affected grant spans. This check leaves
  the restriction's own scope as submitted.
- Quantified scopes use the affected grant IDs and cardinality. An exclusive
  reference keeps both singleton alternatives when the source leaves their
  identity open. The checker preserves independently introduced grants outside
  a preceding group and holds proposals whose scope cannot be verified.

`r810_frame_typed_reference_repair.recover` also checks unavailable frames
for source clauses that identify a missing restriction, an approval
prerequisite, or the typed scope of a waiver. A repaired frame must compile
and reproduce the decision classes computed directly from its source-backed
conditions. The receipt records the original failure, the supporting spans
and the proposed rule changes. An exactly-one restriction with an unresolved
target retains both supported bindings.

`r812_frame_validation_audit.inspect` collects validation defects across a
legacy reply, including the uses and citations of each reference. Its
`deduplicate` operation collapses repeated sentence IDs within one evidence
field and records each edited field.

`r812_frame_inline.packet` issues a source-only packet with the inline schema.
`admit` binds the packet, checks citations, assigns internal IDs and runs the
existing target enumerator. Restrictions carry grant targets and waivers carry
barrier targets. A source locator selects a rule by its first cited sentence
and an occurrence when multiple rules share that sentence. Shared targets
require their own source evidence. Local references include a global
alternative only with explicit evidence. Each unresolved note names an issued
source sentence, and the host indexes the note by that sentence.

`r812_frame_inline_replay` migrates valid legacy frames and verifies their
complete decision classes, materialized bindings and source links after
renaming host identities. The legacy capture and scoring entry points remain
available for historical replay.

`r812_frame_inline_targets` adds versioned inline `direct`, `one_of`, and
`shared_use` targets. A direct target applies to the entire named rule set.
An exactly-one choice names each possible rule. The evaluator holds the frame
if any asserted choice cannot be materialized. Sharing names another target
use and preserves that use's binding. Use `admit` or `enumerate_compiled` to
evaluate the full compiled object, including its exact target sets.

### Source-aligned reference for the archived owner-read scope

Use `python -m bench.policy_disagreement.r88_source_reference freeze PANEL REVIEW VERSION`
to build the source-aligned reference version from the sealed paired review.
The output is a one-family patch and a manifest bound to the original panel.
The host derives the narrowed owner grant independently of the submitted Sol
formula and verifies the complete revised vector in native Cedar.
The version preserves the enrolled requests, their completions and the
reserved profiles. Use the same command with `verify` to check the saved
version against its evidence.

Use `python -m bench.policy_disagreement.r88_source_rescore ARCHIVE FEEDBACK REVIEW VERSION SCORE.json`
to replay the sealed control and witness admissions on both reference
versions. The output records the profile and narrative label changes,
the original and versioned outcomes, and the preserved routes for affected
requests. Treat the versioned results as an archived reference sensitivity.
