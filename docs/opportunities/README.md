# PolicyProof case studies

These proposals test whether a policy can be translated once and reused across many cases. They leave the closed ConditionalQA scores untouched. No model experiments have been run for these plans.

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

## A2 · Find a smallest course selection

Build a table of versioned course IDs, credits, grades, areas, repeat identities and approvals. Use a Boolean per course for whether it counts. Encode non-overlap only where documented. Check a fixed transcript separately from whether some permissible selection meets the requirements. Minimize the number of counted courses by trying increasing cardinality bounds.

Create 12 synthetic fixtures of at most 12 courses. Include duplicate credit, exclusions, outside approvals, exactly at and one below grade thresholds, missing grades and alternative selections. Enumerate all subsets independently in Python. For incomplete inputs compare all allowed completions. Mixed outcomes are open. Verify a positive selection directly and an infeasible claim by exhaustion.

**Exit.** Require exact agreement on all fixtures before a blind comparison. Record unresolved applicability explicitly.

## A3 · Blind transfer

Reserve six independently adjudicated pairs of published requirements across three programs, three equivalent and three different. Hide the distinguishing transcripts. Compare direct document review with a single translation per document followed by bidirectional solver checks. Require the same replayable evidence from both methods. Score the selected courses, satisfied clauses, failed clause and witness size.

**Decision.** Expand only if two of three real differences are reproduced, no equivalent pair is falsely flagged, and the formal approach contributes an additional verified detection or a strictly smaller valid witness on a shared detection. Otherwise retain the finite checker and stop the transfer claim. A study of program wording does not determine which catalog governs a student.

---

# Statutory reasoning

**Can repeated cases amortize formalization?**

**Question.** Does translating one statute once lower total cost without sacrificing correct answers on new cases? Use [Johns Hopkins SARA 3.1](https://nlp.jhu.edu/law/sara_v3/) with its [dataset and Prolog instructions](https://nlp.jhu.edu/law/sara/). These simplified statutes are benchmark material only.

## S1 · Qualify the adapter

Pin the release and reference interpreter. Inventory statute sections, dependencies, cases, official splits, and reference test directives. Preserve the split. Hide reference code, filenames indicating polarity and answer labels from both model arms. Execute the published tests independently and report any discrepancy with dataset labels.

Start with ten training entailment cases across at least two sections. Hand-map typed entities, years, money units and statutory exceptions. Preserve implication direction. Record exactly which predicates assume completeness. Failure to derive a proposition in Prolog need not prove its negation under classical logic. Distinguish explicit refutation from an open result. Report both entailment-task accuracy under the published convention and the full distribution of logical findings. Never silently turn an open answer into a verified NO.

**Exit.** All ten cases must load, reproduce the reference result and have a documented interpretation. Add controls for adjacent threshold values, a satisfied exception, a missing fact and reversed polarity. If negative labels cannot be interpreted consistently, stop and document the incompatibility before accessing test cases.

## S2 · Separate policy translation and case extraction

Select up to 60 held-out entailment cases across at least three sections. Balance sections by round-robin selection of related fact groups in ascending SHA-256 order of the group ID prefixed with policyproof-sara-1. Keep groups intact. Publish the eligible pool, exclusions and actual count. Fewer than 30 cases is a feasibility study only. Supply referenced sections to both arms.

| Arm | Operation | What it measures |
| --- | --- | --- |
| Direct | Same model, raw statute text, facts and question on each case | End-to-end baseline |
| Formal | Translate each statute once, then extract facts and target from each new case | End-to-end performance under reuse |
| Reference facts | Same translated statute with independently supplied facts and target | Contribution of case extraction |
| Reference program | Published Prolog and benchmark cases | Independent comparison |

Apply the shared protocol above. Measure paired outcomes by section, exception, threshold and cross-reference. Compare cumulative expense after 1, 5, 10 and all available cases per statute. Charge translation once per policy, including failed translations.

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

## C2 · Check revision equivalence

Model both versions over the same request variables. Ask separately whether a request was allowed only before or only after. Enumerate models, blocking just the six input values after each witness. Confirm each example in Cedar. Compare both complete change sets against the independent 64-row reference diff. Require zero missing and zero spurious requests. Validate empty change sets by exhaustion.

Build 12 version pairs from four independently written policy families. Include one equivalent rewrite, one tightening and one relaxation per family. Keep one family for development and nine pairs for the frozen trial. Include overlapping permits, an exception and a dominant forbid. Screen the reference versions for unintended errors before blinding.

## C3 · Blind comparison

Write plain-language specifications independently of the typed encoding. One reviewer checks that they describe the intended synthetic policy. Hide Cedar, reference tables and change types. Compare direct analysis and translation plus solver using the shared protocol above. Ask each for both change directions and one concrete request per nonempty direction. Also evaluate direct per-request classification against the complete truth tables. Separate the hand-encoded and model-translated results.

**Decision.** Require all three equivalent pairs to remain equivalent, at least five of six changed pairs to have a replayable witness in the correct direction, and at least one paired gain over direct analysis without additional false changes. Any failed witness replay blocks promotion. If only the hand-built adapter succeeds, publish a bounded policy-comparison demonstration and stop claims about language translation. No result extends beyond the enumerated domain without a separate argument.
