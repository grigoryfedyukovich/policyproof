# PolicyProof case studies

These case studies test whether a policy can be translated once and reused across many cases. They leave the closed ConditionalQA scores untouched.

| Suggested order | Deliverable | Independent control |
| --- | --- | --- |
| [Academic requirements](#academic-requirements) | Smallest transcript distinguishing two formulations | Enumeration of course selections |
| [Statutory reasoning](#statutory-reasoning) | Accuracy and cost on unseen cases | Published SARA labels and Prolog |
| [Access control](#access-control) | Exact description of changes between versions | Cedar authorizer |

Start with the first model-free control. Each study can stop independently. All numerical gates are proposed feasibility criteria. Freeze them before model evaluation.

## Shared implementation contract

1. Put domain adapters under a separate benchmark directory per study. Produce one typed PolicyModule per source, a Claim per question and independent reference answers. Keep domain vocabulary and scoring out of the core. Use verify_many for a fixed policy. Search for distinguishing inputs under a joint model when comparing policies.
2. Register source revisions, applicability, text hashes, reference evaluator, development and test splits, deadlines, model versions and budgets. Keep related examples together. Freeze the policy before exposing its test cases. Hide labels, reference code and filenames that imply answers. Any failed translation counts against all affected cases.
3. Run the same model directly and with formalization using identical source information. Use one attempt per unit. Track manual work separately. An independently authored theory is an upper-bound diagnostic, never a model result.
4. Save manifest.json, policies.jsonl, claims.jsonl, decisions.jsonl, witness records and summary.csv. Keep references separate until decisions are frozen. Require independent replay of every claimed witness. Distinguish unknown, abstained, invalid, unmapped and timeout from incorrect binary answers.
5. Report paired wins, losses, coverage, wrong answers and total cost by policy family. Include setup, extraction and review. For setup cost S and per-case direct and formal costs D and F, the formal approach saves money when n(D−F) > S. If D ≤ F, reuse alone cannot pay for setup. Never infer savings from missing billing receipts.

Keep failed cases in the denominator. Passing a pilot allows a separate held-out replication. It establishes no general accuracy claim.

---

# Academic requirements

**Which students are affected by a change?**

## A1 · Establish an exhaustive control

Freeze the [FSU MS program description](https://www.cs.fsu.edu/academics/graduate-programs/ms-in-computer-science/) and [course-based checklist](https://www.cs.fsu.edu/academics/graduate-programs/ms-course-checklist/) with dates, option and applicable catalog years. If their scopes differ or remain unclear, report a wording difference only. This study makes no graduation decisions.

The 2025–26 bulletin requires coursework in Software, Systems, and Theory for the Computer Science major. The 2026–27 bulletin allows three of four core areas, including AI/ML as the fourth. Keep the undated checklist and both dated bulletin editions in the source record. [2025–26 bulletin](https://www.registrar.fsu.edu/sites/default/files/documents/publications/Arts%20and%20Sciences.pdf#page=60) · [2026–27 bulletin, Graduate Studies](https://as.bulletin.fsu.edu/as-bulletin/compsci#graduate-studies)

Hold unrelated requirements fixed. Model coverage of Software, Systems, Theory and AI/ML as four Booleans. Assume distinct qualifying courses. The program wording permits any three areas. The checklist requires the first three. Encode the program predicate as a disjunction of the four three-area conjunctions. Compute the independent reference by counting covered areas.

The file [area reference table](area_oracle.csv) enumerates the 16 possible profiles. Five satisfy the first reading and two satisfy the second. Each distinguishing example includes AI/ML and omits exactly one traditional area. A concrete candidate contains COP 5621, COP 5611 and CAP 5605 with no Theory course.

**Exit.** Reproduce all 32 decisions. Check both directions of implication. Recover three and zero distinguishing profiles respectively. Confirm that removing any covered area from each witness eliminates the distinction. This stage needs no LLM.

Run the control from the source checkout using a Python interpreter with the PolicyProof wheel installed.

```sh
python -I bench/academic_requirements/area_control.py \
  --reference docs/opportunities/area_oracle.csv \
  --output evidence/academic-area-control/run
```

Use a fresh output directory. The manifest records the source excerpts, package versions, input and output digests, and qualification result. The receipt keeps the 32 individual decisions, two implication checks, and the distinguishing profiles.

## A2 · Find a smallest course selection

Build a table of versioned course IDs, credits, grades, areas, repeat identities and approvals. Use a Boolean per course for whether it counts. Encode non-overlap only where documented. Check a fixed transcript separately from whether some permissible selection meets the requirements. Minimize the number of counted courses by trying increasing cardinality bounds.

Create 12 synthetic fixtures of at most 12 courses. Include duplicate credit, exclusions, outside approvals, exactly at and one below grade thresholds, missing grades and alternative selections. Enumerate all subsets independently in Python. For incomplete inputs compare all allowed completions. Mixed outcomes are open. Verify a positive selection directly and an infeasible claim by exhaustion.

**Exit.** Require exact agreement on all fixtures before a blind comparison. Record unresolved applicability explicitly.

Run the synthetic control with the installed wheel and a fresh output directory.

```sh
python -I bench/academic_requirements/course_control.py --output evidence/academic-course-control/run
```

The fixtures require at least ten courses, 30 credits, B− or better in each counted course, at least six B+ grades or higher, and at most one approved outside course. The dated area predicates from A1 are applied to those synthetic constraints. Repeat-credit restrictions come from explicitly shared repeat identifiers. The fixed check counts every listed course. The selection check tries cardinality bounds and replays each claimed selection against direct Python checks. Missing grades and approvals are enumerated over the fixture's declared possibilities. Each completion retains its claims, solver results, and exhaustive reference.

## A3 · Blind transfer

Reserve six independently adjudicated pairs of published requirements across three programs, three equivalent and three different. Hide the distinguishing transcripts. Compare direct document review with a single translation per document followed by bidirectional solver checks. Require the same replayable evidence from both methods. Score the selected courses, satisfied clauses, failed clause and witness size.

**Decision.** Expand only if two of three real differences are reproduced, no equivalent pair is falsely flagged, and the formal approach contributes an additional verified detection or a strictly smaller valid witness on a shared detection. Otherwise retain the finite checker and stop the transfer claim. A study of program wording does not determine which catalog governs a student.

### Run the blinded protocol

Use the installed wheel and [the A3 runner](../../bench/academic_requirements/blind_transfer.py). Register six pairs and their dated source URLs in an operator-held cohort. Cite only the clauses under review. Fix applicability and a finite inventory of up to 12 candidate courses per pair. Each transcript is a subset of that inventory. An equivalence finding covers the registered clauses and course inventory.

The cohort JSON contains `public`, `programs`, `sources`, and two `reviews`. The public packet contains `settings` and `pairs`. Each pair supplies a `pair_id`, `courses`, and `left` and `right` documents. Documents contain a `document_id`, a `scope`, and a map of stable clause IDs to excerpt text. A course supplies its `course_id`, a description of its facts, and its credits. The program map identifies the program for each pair. The source map supplies the URL and edition for each document. A review supplies its reviewer ID and, for every document clause, an independent disjunction of conjunctions of course-count or credit thresholds. Each threshold has `ids`, a `metric` of `courses` or `credits`, a `relation` of `at_least` or `at_most`, and a `limit`. Use an empty list of alternatives for false and a single empty alternative for true.

The runner exhausts the finite inventories before accepting the freeze. Both reviews must agree on every clause evaluation across all selections. The accepted cohort has three equivalent pairs and three different pairs across three programs. Hold the cohort, custody file, and digests under operator control. Give a direct author only the assigned file from `direct/`. Give a formal author only the assigned file from `formal/`. The exported packets contain the frozen model settings, instructions, and response schema. Each response must carry the SHA-256 of its exact packet file and identify its independent author session. Save one response per slot in the corresponding inbox, using the packet basename. Keep missing slots in the denominator.

```sh
runner=bench/academic_requirements/blind_transfer.py
python -I "$runner" freeze cohort.json frozen
python -I "$runner" seal frozen/packet.json direct direct-inbox direct.json
python -I "$runner" seal frozen/packet.json formal formal-inbox formal.json
python -I "$runner" score frozen/packet.json \
  frozen/custody.json "$custody_sha256" \
  direct.json "$direct_sha256" formal.json "$formal_sha256" score.json
```

Record the custody digest from `freeze` and the two receipt digests from `seal` before scoring. Use fresh outputs for each run. The formal arm evaluates both signed differences under the shared course inventory and searches increasing selection bounds. Both arms use the same witness contract. The scorer independently checks the asserted direction, selected courses, satisfied and failed clauses, and witness size. The locked receipts retain original responses, failures, abstentions, and the formal bound checks.

---

# Statutory reasoning

**Can repeated cases amortize formalization?**

**Question.** Does translating one statute once lower total cost without sacrificing correct answers on new cases? Use [Johns Hopkins SARA 3.1](https://nlp.jhu.edu/law/sara_v3/) with its [dataset and Prolog instructions](https://nlp.jhu.edu/law/sara/). These simplified statutes are benchmark material only.

## S1 · Qualify the adapter

Pin the release and reference interpreter. Inventory statute sections, dependencies, cases, official splits, and reference test directives. Preserve the split. Hide reference code, filenames indicating polarity and answer labels from both model arms. Execute the published tests independently and report any discrepancy with dataset labels.

Start with ten training entailment cases across at least two sections. Hand-map typed entities, years, money units and statutory exceptions. Preserve implication direction. Record exactly which predicates assume completeness. Failure to derive a proposition in Prolog need not prove its negation under classical logic. Distinguish explicit refutation from an open result. Report both entailment-task accuracy under the published convention and the full distribution of logical findings. Never silently turn an open answer into a verified NO.

**Exit.** All ten cases must load, reproduce the reference result and have a documented interpretation. Add controls for adjacent threshold values, a satisfied exception, a missing fact and reversed polarity. If negative labels cannot be interpreted consistently, stop and document the incompatibility before accessing test cases.

### Run the training control

Download the [SARA 3.1 archive](https://nlp.jhu.edu/law/sara_v3/sara_v3.1.tar.gz) into a local directory. Use an installed PolicyProof wheel and SWI-Prolog 10.0.2. Set `sara_archive` and `sara_swipl` to the absolute paths of the archive and executable. Both commands require fresh output paths.

```sh
python -I bench/statutory_reasoning/sara_reference.py \
  --archive "$sara_archive" --swipl "$sara_swipl" \
  --output evidence/statutory-sara-s1/reference
python -I bench/statutory_reasoning/sara_control.py \
  --archive "$sara_archive" \
  --reference evidence/statutory-sara-s1/reference/reference.json \
  --output evidence/statutory-sara-s1/typed
```

The reference runner inventories the official splits and executes the training entailment directives. The typed control maps ten of those scenarios to two reusable statute fragments under sections 63 and 68. Every output distinguishes the Prolog reference result, the published task label, and the validated logical finding. Open and refuted findings both project to non-entailment for the benchmark, with their original findings retained. The case records state the benchmark assumptions about filing choices, itemization, and the base deduction amount. The statutory source and case digests identify the excerpts and scenarios used locally.

## S2 · Separate policy translation and case extraction

Select up to 60 held-out entailment cases across at least three sections. Balance sections by round-robin selection of related fact groups in ascending SHA-256 order of the group ID prefixed with policyproof-sara-1. Keep groups intact. Publish the eligible pool, exclusions and actual count. Fewer than 30 cases is a feasibility study only. Supply referenced sections to both arms.

| Arm | Operation | What it measures |
| --- | --- | --- |
| Direct | Same model, raw statute text, facts and question on each case | End-to-end baseline |
| Formal | Translate each statute once, then extract facts and target from each new case | End-to-end performance under reuse |
| Reference facts | Same translated statute with independently supplied facts and target | Contribution of case extraction |
| Reference program | Published Prolog and benchmark cases | Independent comparison |

Apply the shared protocol above. Measure paired outcomes by section, exception, threshold and cross-reference. Compare cumulative expense after 1, 5, 10 and all available cases per statute. Charge translation once per policy, including failed translations.

### Freeze the held-out comparison

Run from the checkout with an installed PolicyProof wheel. Supply the qualified S1 output directory and a fresh S2 output path.

```sh
python -m bench.statutory_reasoning.sara_holdout freeze \
  --archive "$sara_archive" --qualification evidence/statutory-sara-s1/typed \
  --output evidence/statutory-sara-s2/frozen
```

The selector connects cases that share a template stem or identical normalized scenario text. It excludes a whole test group when a member is related to an official training case. It assigns each remaining group to its lowest numbered section and visits the sections in numeric order. Each section takes groups in ascending SHA-256 order using the `policyproof-sara-1:` prefix. A group that exceeds the remaining capacity is skipped intact. The local operator record preserves the eligible pool, exclusions, and selected order.

The manifest fixes the prompts, response schemas, Luna settings, source digests, outcome projections, and stopping criteria. Each policy packet contains its primary statute and the released sections reached by explicit statutory cross-references. Direct review and case extraction receive identical statute text. Reference-facts reviewers receive the same case and locked declarations in separate sessions from both authoring arms.

Run the selected original Prolog directives as an operator-only reference. Pass the SHA-256 of `operator/selection.json` recorded in the frozen manifest.

```sh
python -I bench/statutory_reasoning/sara_reference.py \
  --archive "$sara_archive" --swipl "$sara_swipl" \
  --selection evidence/statutory-sara-s2/frozen/operator/selection.json \
  --selection-sha "$sara_selection_sha256" \
  --output evidence/statutory-sara-s2/reference
```

Issue only the individual files from `policy-packets/` during policy translation. Keep the `operator/` files and the Prolog reference under operator custody. A terminal attempt ledger supplies one record per policy slot with its status, observed author, model, reasoning, wall time, and available tokens. The lock preserves raw responses and checks policy type correctness, packet identity, and source spans. Issue case packets only after recording the policy lock digest.

```sh
sara_cohort=evidence/statutory-sara-s2/frozen
python -m bench.statutory_reasoning.sara_holdout lock-policies \
  "$sara_cohort" "$sara_manifest_sha256" policy-inbox policy-attempts.json policy-lock.json
python -m bench.statutory_reasoning.sara_holdout issue \
  "$sara_cohort" "$sara_manifest_sha256" policy-lock.json "$sara_policy_lock_sha256" case-packets
```

Failed policy slots block extraction and reference-facts authoring for their dependent cases. Those cases remain in the formal denominators. The issuance receipt lists each blocked case and the issued file hashes. The comparison uses one attempt per authoring slot and preserves technical failures and explicit abstentions.

### Seal and replay the case comparison

Record the SHA-256 of `bench/statutory_reasoning/sara_scoring.py` before authoring. Run `seal` for `direct`, `extract`, and `reference_facts` with separate inboxes and terminal attempt ledgers. Each ledger covers the issued slots for its role. Blocked cases enter the receipts through the policy lock. Sealing validates the case packet and author bindings and preserves the original response bytes. Formal claims and reference-facts claims use the same locked policy and the installed verifier. Sealing reads the issued case material and leaves reference labels in custody.

```sh
python -m bench.statutory_reasoning.sara_scoring seal \
  "$sara_cohort" "$sara_manifest_sha256" policy-lock.json "$sara_policy_lock_sha256" \
  case-packets "$sara_issuance_sha256" "$sara_role" \
  "$sara_inbox" "$sara_attempts" "$sara_receipt" --scorer-sha "$sara_scorer_sha256"
```

Record all three receipt digests before joining the Prolog reference and publication labels. Use the SHA-256 of the selected Prolog receipt and the original issuance digest.

```sh
python -m bench.statutory_reasoning.sara_scoring score \
  "$sara_cohort" "$sara_manifest_sha256" policy-lock.json "$sara_policy_lock_sha256" \
  case-packets "$sara_issuance_sha256" "$sara_reference" "$sara_reference_sha256" \
  direct.json "$sara_direct_sha256" extract.json "$sara_extract_sha256" \
  reference-facts.json "$sara_facts_sha256" score --scorer-sha "$sara_scorer_sha256"
```

The scorer preserves unanswered and inconsistent cases, and withholds correctness judgments on cases whose independent reference disagrees. It reports paired outcomes, coverage, section-level results and overlapping strata. A reference discrepancy pauses the expansion decision. Cost summaries include the policy attempt once per section, and show cumulative consumption for the first 1, 5, 10 and all cases where available. Token and time totals include a measured-record count.

An optional `--billing` file maps author session IDs to measured `currency`, `amount_micros` and `receipt_id` values. Use the three-letter currency code and integer millionths of a currency unit. A monetary comparison requires measured charges for every relevant attempt and matching currencies. An optional `--manual-review` file lists entries with `role`, `slot` and `elapsed_ms`. The report counts review time separately from authoring usage. Keep the sealed receipts, score CSV, policy and claim records, and solver evidence under operator custody.

## S3 · Decision

Expand to remaining test cases only if formal produces at least as many correct answers and at most as many wrong as direct, with a strict improvement in one of those counts or at least 20% lower measured total cost. Require the favorable direction in at least two sections. Report all regressions. Missing billing data cannot qualify a cost gain.

A gain confined to the reference-facts arm supports further study of input extraction only. Leave the numerical tasks for a separately registered trial with exact arithmetic, frozen rounding rules and independent calculation checks.

---

# Access control

**Which requests change when a rule changes?**

**Question.** Can a typed model enumerate exactly the requests affected by a policy revision and explain them more reliably than a direct reading? Use a fictional document-sharing service, synthetic principals and a local [Cedar authorizer](https://docs.cedarpolicy.com/auth/authorization.html). This experiment does not access a real service or change permissions.

## C1 · Build a reference before using a model

Fix a Cedar version and schema. Begin with six binary dimensions for membership, ownership, restricted document, suspension, read versus edit and temporary approval. Generate all 64 complete requests. Treat the coordinates as independent in this synthetic fixture. Document any constraints introduced in later policies.

Start with a permit for members reading a document, a permit for owners editing it, and a forbid for suspended users. Add a restriction for confidential documents unless temporary approval is present in the revised policy. Create independent rules in Cedar and a typed PolicyProof model. For this total, error-free fragment, permission means at least one applicable permit and no applicable forbid. Encode the decision as an equivalence so the default is explicit. Record errors separately. Never use missing data as a convenient denial.

**Exit.** Before revision, exactly 16 requests are allowed across the two action branches. The revision withdraws four permissions and adds none. The expected input table in [request reference table](request_oracle.csv) records this hand-derived control. Validate it independently in Cedar before treating it as experimental evidence. Require all 128 decisions to match the independently executed authorizer. An invalid entity, missing required attribute or unsupported construct blocks the affected comparison. Preserve diagnostics.

### Run the synthetic authorization control

Use an installed PolicyProof wheel and the [Cedar CLI 4.16.0 release](https://github.com/cedar-policy/cedar/releases/tag/cedar-policy-cli-v4.16.0). Verify the release archive against its published checksum and set `cedar_cli` to the path of the extracted `cedar` binary. Use a fresh output path.

```sh
python -I bench/access_control/cedar_control.py \
  --cedar "$cedar_cli" --reference docs/opportunities/request_oracle.csv \
  --output evidence/cedar-c1/run
```

Cedar's schema requires a typed requester, a document with a user owner, one of two actions, and a Boolean context approval. The fixture supplies all six coordinates independently. Cedar validates both policy sets and each request. The runner compares the native decisions, the independently written PolicyProof equivalences, and the existing 64-row oracle. It preserves the request inputs, both policy sets, solver evidence, and CLI diagnostics. A separate control shows that Cedar can report a denial with a policy evaluation error. The runner records that case as an error and leaves its comparison decision unresolved.

## C2 · Check revision equivalence

Model both versions over the same request variables. Ask separately whether a request was allowed only before or only after. Enumerate models, blocking just the six input values after each witness. Confirm each example in Cedar. Compare both complete change sets against the independent 64-row reference diff. Require zero missing and zero spurious requests. Validate empty change sets by exhaustion.

Build 12 version pairs from four independently written policy families. Include one equivalent rewrite, one tightening and one relaxation per family. Keep one family for development and nine pairs for the frozen trial. Include overlapping permits, an exception and a dominant forbid. Screen the reference versions for unintended errors before blinding.

## C3 · Blind comparison

Write plain-language specifications independently of the typed encoding. One reviewer checks that they describe the intended synthetic policy. Hide Cedar, reference tables and change types. Compare direct analysis and translation plus solver using the shared protocol above. Ask each for both change directions and one concrete request per nonempty direction. Also evaluate direct per-request classification against the complete truth tables. Separate the hand-encoded and model-translated results.

**Decision.** Require all three equivalent pairs to remain equivalent, at least five of six changed pairs to have a replayable witness in the correct direction, and at least one paired gain over direct analysis without additional false changes. Any failed witness replay blocks promotion. If only the hand-built adapter succeeds, publish a bounded policy-comparison demonstration and stop claims about language translation. No result extends beyond the enumerated domain without a separate argument.
