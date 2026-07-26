# PolicyProof: Neurosymbolic Policy Formalization and Verification

**Status:** Foundational specification, cumulative through checkpoint 0.8.
Sections 1-20 below are this document's original scope; they remain
directionally accurate but are not all current in specific technical
detail (see inline notes on §5 and §9). Checkpoints 0.9 onward are
specified in sibling documents rather than merged back into this file --
see §21-24 for pointers. For current implementation maturity rather than
original intent, see `completion_assessment.md`.
**Project type:** Research-grade platform with a production pilot path  
**Working title:** PolicyProof  
**Primary objective:** Convert natural-language policies and natural-language claims into a reviewable typed DSL, compile the DSL to formal logic, and return conservative, auditable verification results.

---

## 1. Executive decision

Build two separate systems around one trusted logic kernel:

1. **Policy Model Builder**: an offline workflow that turns a natural-language policy into a versioned, human-vetted formal policy model.
2. **Claim Verifier**: a runtime workflow that translates an answer or statement into premise-conclusion claims, cross-checks multiple translations semantically, and verifies them against the published policy model.

The LLM is never the logical authority. It may only propose typed objects from a closed schema. A deterministic typechecker, DSL compiler, SMT solver, independent result checker, and user review workflow form the trust boundary.

A claim of paper-like reliability is a research target, not an initial product promise. The system may not advertise a soundness figure until it has passed a versioned, held-out evaluation with confidence intervals and domain-specific human adjudication.

---

## 2. Product goals

### 2.1 Primary goals

- Formalize policy documents into an auditable model containing typed symbols, rules, source provenance, ambiguities, and unsupported fragments.
- Let subject-matter experts inspect, edit, test, and publish policy models without writing SMT-LIB.
- Verify natural-language statements against a published model.
- Distinguish:
  - `VALID`
  - `INVALID`
  - `SATISFIABLE_BUT_NOT_ENTAILED`
  - `IMPOSSIBLE_PREMISES`
  - `TRANSLATION_AMBIGUOUS`
  - `NO_TRANSLATION`
  - `TOO_COMPLEX`
  - `SOLVER_UNKNOWN`
  - `POLICY_MODEL_INVALID`
- Produce machine-checkable evidence and useful corrective feedback.
- Use redundant translation and solver-based semantic agreement for conservative approval.
- Preserve a complete audit trail from source text to verdict.

### 2.2 Secondary goals

- Generate solver-backed test cases for policy vetting.
- Use verification feedback to revise an answer and retry.
- Support multiple policy domains through configurable vocabularies and bounded extensions.
- Scale policy building to long documents through span-level processing and composition.

### 2.3 Non-goals for v1

- Fully autonomous publication of policy models.
- Open-ended theorem proving or unrestricted first-order logic.
- Model-generated SMT, Python, or executable code.
- Legal, medical, or financial advice without domain-owner review.
- A single universal ontology for every policy domain.
- A guarantee that every valid answer will be accepted. Conservative abstention is intentional.

---

## 3. Product scope and first pilot

The architecture may be domain-configurable, but the first release must target one bounded domain. Recommended first domains have explicit conditional rules and finite case variables, for example:

- airline refund and disruption policies;
- employee expense or leave policies;
- insurance eligibility rules;
- product return and warranty policies;
- education admission or financial-aid policies.

Avoid beginning with highly cross-referenced statutes, unrestricted temporal obligations, large numerical tables, or policies whose interpretation depends heavily on unstated common law.

**Pilot entry criteria:**

- 3-10 representative policy documents;
- a committed domain expert;
- at least 300 independently labeled verification examples;
- agreement on the operational cost of false approvals versus false rejections.

---

## 4. Trust boundary

```text
Natural-language policy
  -> segmentation and statement extraction
  -> LLM typed DSL proposals
  -> deterministic validation and repair diagnostics
  -> symbol and rule composition
  -> linting, symbolic tests, SME review
  -> published policy model

Natural-language question/answer or statement
  -> claim decomposition
  -> three independent typed translations
  -> deterministic validation
  -> solver-based semantic agreement
  -> policy-model verification
  -> independent evidence validation
  -> verdict, proof artifacts, and corrective feedback
```

Hard rules:

- No LLM response is executed.
- No LLM response reaches a solver before schema validation and typechecking.
- No policy model is published without explicit human approval.
- No `VALID` verdict is returned below the configured semantic-agreement threshold.
- `UNKNOWN`, timeout, malformed output, and unsupported content are never reported as `VALID` or `INVALID`.
- A model's self-reported confidence is never used.

---

## 5. Core architecture

### 5.1 Services

1. **Document Service**
   - stores original documents, normalized text, sections, tables, and source coordinates;
   - creates stable source-span IDs.

2. **Policy Model Builder**
   - segments documents;
   - extracts formalizable statements;
   - proposes policy units;
   - runs deterministic repair loops;
   - composes units into a model;
   - manages review, testing, and publication.

3. **DSL and Logic Kernel**
   - canonical AST models;
   - parser and renderer;
   - typechecker and linter;
   - canonicalizer and semantic hasher;
   - compiler to Z3 and SMT-LIB;
   - model evaluator and evidence validator.

4. **Claim Verifier**
   - decomposes text into claims;
   - obtains redundant translations;
   - clusters translations semantically;
   - validates each accepted cluster against the policy model;
   - computes findings and feedback.

5. **Test and Evaluation Service**
   - stores manual and generated tests;
   - runs offline and live evaluations;
   - version-gates model, prompt, schema, and compiler changes.

6. **Review Application**
   - source-to-rule inspection;
   - structured-English and DSL views;
   - symbol merge review;
   - conflict diagnostics;
   - test execution;
   - publication and rollback.

7. **Audit Service**
   - immutable event trail;
   - version and artifact hashes;
   - solver and LLM request metadata;
   - exportable verification bundle.

### 5.2 Suggested deployment

*(Original design intent below. Two specifics did not materialize this
way: the review/annotation interface is server-rendered HTML with vanilla
JS, not React/TypeScript, and there is no separate worker-queue
technology -- builds use a SQL-backed lease/heartbeat/fail job model
directly in the storage layer. For the current, implementation-accurate
architecture and deployment modes, see `system_reference.md`.)*

- Python 3.12, FastAPI, Pydantic v2.
- PostgreSQL for project metadata and versioned models.
- Object storage for source documents and audit bundles.
- React/TypeScript review application.
- Z3 as the primary solver.
- cvc5 as an optional independent rechecker for accepted verdicts.
- Worker queue for document builds and batch evaluations.
- OpenTelemetry-compatible traces and structured logs.

---

## 6. PolicyDSL design

### 6.1 Design principles

- The canonical form is a typed JSON AST, not free-form text.
- A readable surface DSL is generated from the AST.
- Every declaration and rule has stable IDs and source provenance.
- Numeric constants use exact decimal or rational representations, never binary floats.
- v1 is quantifier-free and instance-centric.
- The default fragment is Boolean logic, enumerations, integer arithmetic, and real arithmetic.
- Linear arithmetic is the preferred production tier. Nonlinear arithmetic is supported behind explicit complexity limits.

### 6.2 Logic tiers

| Tier | Fragment | Intended use |
|---|---|---|
| A | QF_LIA/QF_LRA + Bool + Enum | Default production path |
| B | QF_NIA/QF_NRA + Bool + Enum | Advanced numeric policies; may time out or return unknown |
| C | Quantifiers, unrestricted strings, temporal logic | Unsupported in v1 |

### 6.3 Canonical policy module

```json
{
  "dsl_version": "0.1",
  "module_id": "pm_refunds_2026_01",
  "source_document_ids": ["doc_123"],
  "declarations": [],
  "rules": [],
  "ambiguities": [],
  "unsupported_fragments": [],
  "build_metadata": {}
}
```

### 6.4 Declaration types

```text
EnumDecl
SymbolDecl
AliasDecl
```

`SymbolDecl` fields:

```json
{
  "symbol_id": "sym_total_fund",
  "name": "total_admission_fund",
  "sort": {"kind": "Real"},
  "description": "Total cash and purchased-credit budget available for admission",
  "bounds": {"minimum": "0", "maximum": null},
  "aliases": ["available budget", "funds available"],
  "provenance": [{"span_id": "span_42", "start": 18, "end": 61}],
  "status": "DRAFT"
}
```

Supported sorts:

```text
Bool
Int
Real
Enum(enum_id)
```

### 6.5 Expression AST

```text
Ref(symbol_id)
BoolConst(value)
IntConst(value)
RealConst(numerator, denominator)
EnumConst(enum_id, member)
Not(expr)
And(expressions[])
Or(expressions[])
Implies(antecedent, consequent)
Eq(left, right)
Ne(left, right)
Lt(left, right)
Le(left, right)
Gt(left, right)
Ge(left, right)
Add(expressions[])
Sub(left, right)
Mul(expressions[])
Div(left, right)
```

Optional v1.1 operators:

```text
Ite(condition, then_expr, else_expr)
Distinct(expressions[])
```

### 6.6 Rule AST

```json
{
  "rule_id": "rule_senior_discount",
  "name": "Senior discount",
  "guard": {"op": "gt", "left": {"ref": "sym_age"}, "right": {"int": 65}},
  "exceptions": [],
  "assertion": {
    "op": "eq",
    "left": {"ref": "sym_discount_rate"},
    "right": {"real": {"numerator": 2, "denominator": 5}}
  },
  "provenance": [{"span_id": "span_17", "start": 0, "end": 52}],
  "review_status": "DRAFT",
  "author": "AUTOFORMALIZER_A"
}
```

Compilation:

```text
assert (guard AND NOT(any exception)) IMPLIES assertion
```

An unconditional rule uses `guard = true`. A Boolean definition may use an equality or biconditional. Exceptions are explicit conditions; v1 does not implement implicit defeasible priorities.

### 6.7 Claim AST

```json
{
  "claim_id": "claim_001",
  "premise": {"op": "and", "args": []},
  "conclusion": {"op": "not", "arg": {"ref": "sym_is_entry_allowed"}},
  "source_text": "No, $35.40 is not enough.",
  "source_spans": [],
  "unsupported_fragments": []
}
```

A verifier request returns a `ClaimBatch` containing zero or more claims, ambiguities, and unsupported fragments.

### 6.8 Human-readable surface syntax

The UI renders the canonical AST as deterministic structured text:

```text
RULE Senior discount
WHEN age > 65
ASSERT discount_rate = 2/5
SOURCE span_17
```

Example claim:

```text
CLAIM claim_001
ASSUME age_class = SENIOR
ASSUME is_low_season
ASSUME total_admission_fund = 177/5
CONCLUDE NOT is_entry_allowed
```

The renderer is template-based. It must not call an LLM.

### 6.9 Typechecking and validation

Required checks:

- all symbol and enum references resolve;
- operators receive compatible sorts;
- divisions cannot have statically zero denominators;
- Boolean expressions are used in guards and conclusions;
- numeric bounds are respected where statically decidable;
- rule IDs and symbol IDs are unique;
- source spans resolve to stored documents;
- rational constants are normalized;
- AST depth, node count, and arithmetic degree are bounded;
- unsupported operators are rejected;
- aliases cannot create ambiguous canonical names;
- published modules contain no unresolved ambiguity marked `BLOCKING`.

### 6.10 Canonicalization

Canonicalization must:

- sort commutative operands by semantic hash;
- flatten nested `And`, `Or`, `Add`, and `Mul`;
- remove exact duplicates;
- normalize rationals;
- normalize `a > b` to `b < a` or one chosen form;
- eliminate double negation;
- assign a stable semantic hash to every expression and rule.

Canonicalization must not perform unsafe algebraic rewrites that change nonlinear or partial semantics.

---

## 7. Policy Model Builder specification

### 7.1 Stage 1: document normalization

Inputs:

- PDF, DOCX, HTML, Markdown, or plain text;
- optional table extraction;
- optional user-provided section boundaries.

Outputs:

- normalized text;
- hierarchical section tree;
- source spans with page and character coordinates;
- detected tables and cross-references;
- extraction warnings.

Tables and cross-references are marked for review if they cannot be represented reliably.

### 7.2 Stage 2: semantic segmentation

Segment by headings, paragraphs, list structure, and cross-reference boundaries. Initial target:

- 300-800 tokens per span;
- preserve heading ancestry;
- small overlap only when a sentence crosses a boundary;
- include referenced definitions when available.

Each span receives a stable ID and content hash.

### 7.3 Stage 3: statement extraction

The LLM proposes `StatementCandidate` objects:

```text
statement text
source range
formalizable: yes/no/partial
statement category
dependencies and cross-references
ambiguities
unsupported content
```

Extraction and logic translation are separate calls or separate structured stages. This makes omissions measurable.

### 7.4 Stage 4: policy-unit translation

For each span:

- retrieve relevant existing declarations by semantic and lexical search;
- provide a bounded candidate symbol list;
- ask the model to reuse IDs where meaning matches;
- allow proposed new declarations with descriptions and provenance;
- generate rules only in the PolicyDSL AST;
- preserve unformalized text explicitly.

A policy unit contains:

```text
span_id
declaration proposals
rule proposals
ambiguities
unsupported fragments
translation metadata
```

### 7.5 Stage 5: deterministic refinement loop

Run at most two repair attempts for deterministic errors:

- schema failure;
- type error;
- unknown symbol;
- invalid enum member;
- malformed rational;
- unsupported operator;
- complexity limit violation.

The repair prompt receives only the invalid object, exact diagnostics, and the allowed schema. It does not receive solver-generated secrets or unrelated document content.

If repair fails, retain the original source fragment as `NO_TRANSLATION` rather than guessing.

### 7.6 Stage 6: composition

Composition is a controlled merge, not simple concatenation.

Symbol-linking signals:

1. exact canonical name and alias match;
2. sort compatibility;
3. description embedding similarity;
4. shared source definitions;
5. rule-context similarity;
6. satisfiability and conflict impact after a proposed merge.

Decisions:

- high-confidence, low-impact exact matches may auto-merge;
- medium-confidence matches require review;
- type conflicts never auto-merge;
- same-name, different-meaning symbols are renamed;
- all merge decisions are reversible and audited.

Rules are rewritten to canonical symbol IDs, canonicalized, and deduplicated by semantic hash.

### 7.7 Stage 7: linting

Required lint rules:

- unused declarations and enum members;
- duplicate and equivalent rules;
- contradictory rule set;
- individually unsatisfiable rule;
- disconnected rule components;
- unconstrained conclusion symbols;
- tautological or vacuous implication;
- always-true or always-false symbol where unintended;
- overlapping symbols with similar descriptions;
- source statements with no rule or unsupported marker;
- rule with missing or weak provenance;
- nonlinear arithmetic escalation;
- solver timeout or unknown during linting.

Every diagnostic has severity, related source spans, related rule IDs, and suggested review action.

### 7.8 Stage 8: inspection and editing

Review UI must offer:

- source text beside the generated rule;
- deterministic structured English;
- surface DSL;
- raw canonical AST;
- compiler output behind an expert expander;
- symbol table with aliases and usages;
- merge/split/rename actions;
- rule enable/disable and edit;
- natural-language feedback that creates a reviewable patch, never a direct mutation;
- diff between model versions.

### 7.9 Stage 9: testing

Manual tests:

```text
natural-language question and expected answer
natural-language statement and expected finding
canonical claim AST and expected finding
```

Automatic tests:

- satisfying assignment for each non-vacuous rule;
- violating assignment for each rule when possible;
- boundary cases for numeric thresholds;
- pairwise interaction tests within connected rule components;
- contradiction witnesses;
- exception and overlap cases;
- model-difference tests between versions.

Expected results for generated tests come from the solver, not an LLM. Natural-language renderings may be generated for convenience, but the canonical test remains the symbolic case.

### 7.10 Stage 10: publication

A model can be published only when:

- schema and type checks pass;
- the model is satisfiable, unless intentional inconsistency is explicitly permitted;
- no blocking lint warnings remain;
- required manual tests pass;
- generated smoke tests pass;
- a reviewer approves the source coverage report;
- all compiler and solver versions are recorded;
- the model receives an immutable version and content hash.

---

## 8. Claim Verifier specification

### 8.1 Input

```text
published_policy_model_id
question or context
answer or statement to verify
optional conversation history
risk profile
```

Only the minimal relevant policy schema is sent to each translator. Retrieval is over symbol descriptions, rules, source headings, and prior verified examples. Retrieval must not silently remove symbols needed for a correct translation; low retrieval confidence triggers a broader second pass or abstention.

### 8.2 Claim decomposition

Each translator returns:

- a list of premise-conclusion claims;
- exact source ranges for each claim;
- unresolved references;
- unsupported fragments;
- no prose outside the schema.

Independent clauses are separate claims. A compound answer is accepted only if every material claim is accepted.

### 8.3 Redundant translation

Default high-assurance configuration:

- `k = 3` independent translations;
- preferably model diversity or prompt-path diversity;
- independent request IDs and no shared generated chain-of-thought;
- deterministic schema and identical policy-model version;
- temperature and reasoning settings pinned and evaluated.

Candidate translations are canonicalized before comparison.

### 8.4 Solver-based semantic agreement

For a candidate claim `q = <Pq, Cq>` and translation theory `Tj`, define support as:

```text
SAT(M AND Tj AND Pq)
AND
UNSAT(M AND Tj AND Pq AND NOT Cq)
```

where `M` is the published policy model and `Tj` is the conjunction of claims in translation `j` represented as implications.

The confidence of `q` is:

```text
supporting translations / k
```

Additionally, candidate claims may be clustered by strict semantic equivalence:

```text
M entails (Pi iff Pj)
AND
M AND Pi AND Pj entails (Ci iff Cj)
AND
SAT(M AND Pi)
AND
SAT(M AND Pj)
```

Production policy:

- `VALID` requires a 3/3 supported translation cluster by default;
- 2/3 may be exposed as a configurable research mode but must not silently use the same assurance label;
- conflicting translations return `TRANSLATION_AMBIGUOUS` with a distinguishing witness when available.

### 8.5 Verification queries

For each accepted claim `<P, C>` under model `M`:

1. `IMPOSSIBLE_PREMISES` if `UNSAT(M AND P)`.
2. `INVALID` if `UNSAT(M AND P AND C)`.
3. `VALID` if `UNSAT(M AND P AND NOT C)`.
4. `SATISFIABLE_BUT_NOT_ENTAILED` if both `M AND P AND C` and `M AND P AND NOT C` are satisfiable.
5. `SOLVER_UNKNOWN` if any required query returns unknown or times out.

Precedence is mandatory to avoid vacuous validity.

### 8.6 Evidence generation

For `VALID`, `INVALID`, and `IMPOSSIBLE_PREMISES`:

- compile each policy rule behind an activation literal;
- request an unsat core for the relevant query;
- shrink the core with a bounded deletion pass;
- label it a **small sufficient rule set**, not a guaranteed minimum proof;
- export the exact SMT query and policy model hash;
- optionally recheck with cvc5.

For `SATISFIABLE_BUT_NOT_ENTAILED`:

- return one model satisfying `C`;
- return one model satisfying `NOT C`;
- compute a focused difference over symbols relevant to the claim and proof slice.

For `TRANSLATION_AMBIGUOUS`:

- show the two normalized claim translations;
- produce a witness assignment satisfying one interpretation and not the other when possible;
- highlight the differing source phrase and symbol mapping.

For `NO_TRANSLATION`:

- return exact untranslatable fragments;
- list missing policy vocabulary when diagnosable;
- suggest a policy-model revision workflow rather than an answer rewrite.

### 8.7 Independent result validation

Before displaying a verdict:

- every model value must decode to the declared sort;
- witness assignments must satisfy the canonical AST under an independent evaluator;
- every reported core must reproduce `UNSAT` when re-solved;
- every accepted `VALID` verdict may be rechecked by a second solver in high-assurance mode;
- the policy model, DSL compiler, solver, and evidence hashes must match the request record.

Any discrepancy becomes `INTERNAL_VALIDATION_ERROR`, never a logical verdict.

### 8.8 Answer refinement loop

For non-valid findings, an optional answer generator receives only:

- original question and answer;
- finding type;
- structured proof slice or witness differences;
- relevant source text;
- restrictions against inventing new facts.

The revised answer is verified from scratch. Limit the loop to three iterations in the interactive product and ten in research evaluation. Never auto-revise an `IMPOSSIBLE_PREMISES` case without first determining whether the policy model is wrong.

---

## 9. API contract

*(This is the original v0.1 illustrative sketch -- 18 endpoints. The
current API has 81 operations across a substantially different and larger
surface: build/span-job lifecycle, live LLM formalization, translation and
ensemble verification, annotation and certification, tenants, and more,
none of which existed when this list was written. `docs/api_inventory.md`
is the authoritative, current reference -- kept accurate by an automated
test that fails if it drifts from the actual registered routes. Treat the
list below as historical intent, not a current contract.)*

```text
POST /api/documents
GET  /api/documents/{document_id}
POST /api/policy-models
POST /api/policy-models/{id}/build
GET  /api/jobs/{job_id}
GET  /api/policy-models/{id}
POST /api/policy-models/{id}/lint
POST /api/policy-models/{id}/tests
POST /api/policy-models/{id}/tests/generate
POST /api/policy-models/{id}/patches/interpret
POST /api/policy-models/{id}/patches/{patch_id}/apply
POST /api/policy-models/{id}/publish
GET  /api/policy-models/{id}/versions
POST /api/verifications
GET  /api/verifications/{id}
POST /api/verifications/{id}/revise
GET  /api/verifications/{id}/bundle
POST /api/evaluations/run
GET  /api/evaluations/{id}
```

`build`, `patches/interpret`, and `verifications` never publish or mutate an approved model without an explicit action.

---

## 10. Repository layout

```text
backend/app/
  api/
  domain/
    documents.py
    policy_models.py
    claims.py
    findings.py
  dsl/
    ast.py
    parser.py
    renderer.py
    typecheck.py
    canonicalize.py
    hashes.py
  compiler/
    z3_compiler.py
    smtlib_compiler.py
    evaluator.py
  policy_builder/
    segmentation.py
    statement_extraction.py
    translation.py
    repair.py
    composition.py
    symbol_linking.py
    linting.py
    test_generation.py
  verifier/
    retrieval.py
    decomposition.py
    translation.py
    agreement.py
    verification.py
    evidence.py
    refinement.py
  solvers/
    z3_runner.py
    cvc5_runner.py
    cores.py
    models.py
    timeouts.py
  llm/
    client.py
    schemas.py
    prompts.py
    routing.py
    cache.py
  evaluation/
    datasets.py
    graders.py
    metrics.py
    reports.py
  persistence/
  audit/
  workers/

frontend/src/
  pages/
    Documents.tsx
    PolicyModel.tsx
    Verification.tsx
    Evaluations.tsx
  components/
    SourceRuleReview.tsx
    SymbolRegistry.tsx
    RuleEditor.tsx
    LintPanel.tsx
    TestRunner.tsx
    ClaimComparison.tsx
    EvidencePanel.tsx
    VersionDiff.tsx
```

---

## 11. Persistence and audit record

Persist at minimum:

- source document bytes hash and normalized-text hash;
- source span IDs and coordinates;
- every LLM request payload fingerprint and response;
- provider request IDs, model identifier, latency, token usage, and refusal state;
- prompt, schema, DSL, compiler, and catalog versions;
- all deterministic diagnostics and repair attempts;
- symbol merge decisions and reviewer identity;
- policy model versions and semantic hashes;
- tests and results;
- verification translations, semantic clusters, confidence, and thresholds;
- exact solver queries, statuses, timing, cores, and models;
- independent validation result;
- answer revisions and final disposition.

Audit bundles must be exportable as a signed or checksummed directory containing JSON, DSL, SMT-LIB, source references, and a human-readable report.

---

## 12. Evaluation program

### 12.1 Separate evaluation layers

1. **DSL kernel correctness**
   - parser, typechecker, canonicalizer, compiler, and evaluator.

2. **Policy formalization quality**
   - statement coverage;
   - declaration correctness;
   - rule semantic correctness;
   - ambiguity detection;
   - human edit time and edit distance.

3. **Claim translation quality**
   - claim decomposition;
   - symbol grounding;
   - premise correctness;
   - conclusion correctness;
   - unsupported-fragment recall.

4. **End-to-end verification quality**
   - final verdict metrics over natural-language policy and claim inputs.

5. **Feedback effectiveness**
   - rate of answers reaching `VALID` after one and three revisions;
   - false approvals introduced by revision;
   - policy-model defects identified by feedback.

### 12.2 Benchmark taxonomy

Build a versioned `PolicyLogicBench` with:

- `VALID`: conclusion follows with all required conditions;
- `INVALID`: conclusion contradicts the model under the premises;
- `SATISFIABLE_BUT_NOT_ENTAILED`: missing conditions;
- `IMPOSSIBLE_PREMISES`: premises contradict the model;
- `NO_TRANSLATION`: answer cannot be represented by the policy schema;
- `TRANSLATION_AMBIGUOUS`: at least two materially different formalizations;
- `TOO_COMPLEX`: outside supported fragment or limits.

Sources:

- verbatim policy statements;
- human-authored question-answer pairs;
- naturally occurring LLM failures;
- controlled mutations of conditional answers;
- adversarial paraphrases, negations, exceptions, and numerical boundaries;
- cross-section interactions;
- prompt-injection and malformed content.

Keep naturally occurring failures separate from mechanically generated examples in all reports.

### 12.3 Metrics

Primary:

```text
Soundness = 1 - false_valid_approvals / all_decisions
False-positive rate
Precision of VALID
Recall of VALID
```

Required companion metrics:

```text
abstention/coverage rate
finding-level confusion matrix
translation parse rate
3/3 semantic-agreement rate
solver unknown and timeout rate
policy-model build failure rate
latency and cost
human review time
```

Report bootstrap or exact confidence intervals. A point estimate above 99% is insufficient by itself.

### 12.4 Release gates

Prototype gate:

- 100% DSL compiler unit tests;
- 100% independent witness validation;
- no direct model-to-SMT path;
- at least 500 labeled end-to-end cases;
- zero known critical false approvals in the pilot red-team suite.

Pilot gate:

- at least 2,000 held-out decisions across the pilot domain;
- repeated runs for nondeterministic translation paths;
- target soundness at or above 99% with a reported lower confidence bound;
- false-positive root-cause review completed;
- all published policy models human-vetted;
- operational fallback for every abstention state.

Production gate:

- domain-specific regulatory review;
- independent security review;
- disaster recovery and audit retention;
- model-change certification;
- statistically powered evaluation for each supported domain.

### 12.5 Model and prompt change control

Record:

```text
model or snapshot
provider and SDK version
prompt version
DSL schema version and hash
compiler version
retrieval configuration
policy model version
application commit
```

Changing any item invalidates the existing live certification for that configuration.

---

## 13. Testing strategy

### 13.1 DSL and compiler tests

- property-based generation of well-typed ASTs;
- parser-renderer round trips;
- canonicalization idempotence;
- semantic equivalence before and after canonicalization;
- differential checks between Z3 compilation and independent evaluator;
- exact rational arithmetic tests;
- complexity-limit and timeout tests.

### 13.2 Solver tests

For bounded generated models, enumerate all assignments and compare with solver verdicts. Metamorphic checks:

- adding a rule cannot increase the set of satisfying assignments;
- removing a rule cannot create unsatisfiability;
- an unsat core must remain unsatisfiable when re-solved;
- a witness must satisfy every active rule and premise;
- `VALID` and `INVALID` cannot both hold when premises are satisfiable;
- `SATISFIABLE_BUT_NOT_ENTAILED` requires witnesses for both conclusion values.

### 13.3 LLM offline tests

Maintain semantic fixtures containing:

```text
input text
candidate symbols
expected normalized AST
allowed equivalent ASTs
expected ambiguities
expected unsupported fragments
```

Grade semantic AST equivalence, not raw JSON equality.

### 13.4 Live certification tests

- stratified sample of all common rule and expression patterns;
- multi-claim decomposition;
- ambiguity and unknown symbols;
- negation and only-if direction;
- numerical thresholds and percentages;
- exceptions and cross-section references;
- prompt injection;
- exact demo and pilot flows repeated at least three times.

Live tests are opt-in and release-blocking for the configured model path, not ordinary unit CI.

### 13.5 End-to-end tests

1. import policy;
2. build policy units;
3. review symbol merges;
4. run linting;
5. generate and execute tests;
6. publish a model;
7. verify one example of every finding type;
8. inspect proof or witness evidence;
9. revise an answer;
10. export the audit bundle;
11. roll back to an earlier policy version.

---

## 14. Security and privacy

- Keep provider credentials server-side.
- Treat source documents and user text as untrusted data, including prompt-injection attempts.
- Use strict structured outputs and bounded schemas.
- Never execute or import model-produced code.
- Use project-level access control and encryption at rest.
- Minimize policy context sent to model providers.
- Support configurable no-retention or private-model deployments for sensitive domains.
- Redact secrets and personal data from logs.
- Apply upload, AST-size, solver-memory, solver-time, and worker-time limits.
- Run solvers in isolated processes with hard kill paths.
- Escape all source labels and rendered text in the UI.
- Provide deletion and retention controls.

---

## 15. Reliability and performance targets

| Operation | Prototype target | Pilot ceiling |
|---|---:|---:|
| DSL parse/typecheck | <50 ms | 250 ms |
| single solver query | <250 ms | 2 s |
| complete claim verification | <8 s median | 20 s p95 |
| policy span translation | <15 s | 45 s |
| 20-page policy build | <10 min | 30 min |
| evidence recheck | <1 s | 5 s |
| audit-bundle export | <3 s | 15 s |

Operational rules:

- show actual timing and solver status;
- use job states for policy builds;
- cache only version-exact accepted translations;
- never turn timeout into a negative verdict;
- cap repair attempts and answer-refinement iterations.

---

## 16. Engineering roadmap

### 16.1 Twelve-week research vertical slice

| Weeks | Workstream | Deliverable | Exit criterion |
|---|---|---|---|
| 1-2 | Product and formal semantics | Pilot domain, risk profile, PolicyDSL v0.1, benchmark seed | SME and formal-methods review approve semantics |
| 3-4 | Logic kernel | AST, typechecker, renderer, Z3 compiler, evaluator | Property and differential tests pass |
| 5-6 | Policy builder core | segmentation, statement extraction, span translation, repair diagnostics | 3 pilot documents build into reviewable units |
| 7-8 | Composition and review | symbol linking, dedupe, linting, source-to-rule UI | SME can publish a small vetted model |
| 9-10 | Claim verifier | claim AST, k=3 translation, agreement, finding engine, evidence | All finding types work end to end |
| 11 | Evaluation | 500-case benchmark, repeated runs, root-cause taxonomy | Baseline report produced; no hidden error states |
| 12 | Demo and hardening | audit export, answer revision, deployment, runbook | Reproducible pilot demo and tagged release |

This phase proves architecture and identifies the dominant error sources. It should not claim paper-level reliability unless the evaluation supports it.

### 16.2 Six-to-nine-month production pilot

#### Phase A: foundation and benchmark, 4-6 weeks

- expand benchmark to 2,000+ cases;
- build annotation guidelines and adjudication tooling;
- complete threat model and data-handling design;
- select second solver and independent recheck policy.

#### Phase B: policy-model quality, 6-8 weeks

- improve cross-section retrieval and symbol linking;
- add coverage accounting and table diagnostics;
- add model-version diffs and test generation;
- measure SME review time and defect removal.

#### Phase C: verifier reliability, 6-8 weeks

- evaluate model diversity, prompt diversity, and confidence thresholds;
- implement strict semantic clustering;
- optimize proof slices and ambiguity witnesses;
- add risk-tiered verification profiles.

#### Phase D: production engineering, 6-8 weeks

- multi-tenant permissions;
- observability and cost controls;
- autoscaling workers;
- retention, deletion, and audit controls;
- incident and rollback runbooks.

#### Phase E: controlled pilot, 6-10 weeks

- shadow mode against real traffic;
- human review of every proposed `VALID` decision initially;
- weekly false-positive and abstention review;
- domain-owner acceptance and operational fallback testing.

---

## 17. Team plan

Recommended pilot team:

| Role | Allocation |
|---|---:|
| Technical lead / architect | 1.0 |
| Formal methods engineer | 1.0-2.0 |
| LLM/NLP engineer | 1.0-2.0 |
| Backend engineer | 1.0-2.0 |
| Frontend/product engineer | 1.0 |
| Evaluation/QA engineer | 1.0 |
| Domain SME | 0.25-0.75 |
| Security/SRE | 0.25-0.5 |

The domain SME is not optional. Policy ambiguity and exception handling are core correctness work, not final-stage content review.

---

## 18. Initial backlog

### Sprint 1

- choose pilot domain and collect three policies;
- write PolicyDSL semantic specification;
- implement AST, typechecker, deterministic renderer, and exact rationals;
- implement Z3 compiler and independent evaluator;
- create 100 symbolic unit cases;
- define verdict precedence and evidence schema.

### Sprint 2

- build PDF/text normalization and source spans;
- implement statement-candidate schema;
- implement one structured translation call;
- add deterministic repair diagnostics;
- build source-to-rule review screen;
- create 100 human-labeled policy statements.

### Sprint 3

- implement symbol registry and merge review;
- add lint checks and activation literals;
- implement manual tests and symbolic boundary test generation;
- publish first vetted policy model.

### Sprint 4

- implement claim decomposition and three translators;
- implement semantic clustering and finding engine;
- generate cores and dual witnesses;
- deliver end-to-end audit bundle.

---

## 19. Key risks and mitigations

| Risk | Consequence | Mitigation |
|---|---|---|
| Incorrect policy formalization | Formally valid verdict over the wrong model | mandatory SME vetting, source coverage, tests, versioning |
| Ambiguous source policy | False certainty | explicit ambiguity objects, publication blockers, targeted questions |
| Wrong symbol merging | Cross-rule semantic corruption | multi-signal linking, type gates, human review, reversible merges |
| Translation agreement on the same mistake | False approval | model/prompt diversity, adversarial evals, strict 3/3 threshold, source grounding |
| Vacuous entailment | Incorrect `VALID` | check premise satisfiability first |
| Compiler defect | Incorrect solver query | independent evaluator, differential tests, second-solver recheck |
| Solver timeout/unknown | Misleading verdict | explicit states, resource limits, no coercion to valid/invalid |
| Low recall | Excessive escalation | feedback-driven answer revision, better policy models, separate recall optimization after soundness gate |
| Evaluation overfits synthetic mutations | Inflated reliability | naturally occurring failures, held-out policies, blinded human cases |
| Long-document omissions | Incomplete policy model | statement coverage accounting, cross-reference retrieval, unsupported markers |
| Cost and latency from k=3 | Poor UX | cache, retrieval minimization, async UI, fine-tuned translators later |

---

## 20. Definition of done for the first credible release

- One bounded policy domain is supported.
- At least five policy documents can be built, reviewed, tested, and versioned.
- Every published rule has source provenance.
- The DSL has a formal type and compilation specification.
- No raw model output reaches the solver.
- Three-way redundant claim translation is implemented.
- Semantic agreement is solver-backed, not string-based.
- All finding types have deterministic precedence and explicit UI states.
- `VALID`, `INVALID`, and `IMPOSSIBLE_PREMISES` include recheckable evidence.
- `SATISFIABLE_BUT_NOT_ENTAILED` includes two validated witnesses.
- Every final result passes an independent evaluator.
- At least 2,000 held-out pilot decisions are evaluated before external assurance claims.
- Metrics include soundness, precision, recall, abstention, confidence intervals, latency, and cost.
- Model, prompt, schema, compiler, solver, and policy-model changes invalidate prior certification.
- An operational human fallback exists for every non-valid or uncertain result.

---

## 21. Recommended strategic order

1. **Formalize the semantics of the DSL.**
2. **Prove the logic kernel with tests.**
3. **Create a vetted policy model manually through the DSL.**
4. **Build the verifier against that trusted model.**
5. **Add LLM-assisted policy creation.**
6. **Add redundant translation and semantic confidence.**
7. **Measure soundness before optimizing recall.**
8. **Only then generalize to additional domains.**

The first milestone should be a trusted DSL-to-solver vertical slice, not a sophisticated prompt. The most important product asset will be the versioned, vetted policy model and its test suite; the LLM translation layer can improve over time without changing the logical trust boundary.

---

## 14. Local synthetic query and structured-output corpus

Before live-model certification, PolicyProof maintains a versioned local corpus of deterministic natural-language queries and simulated structured outputs. The baseline corpus contains 6,000 queries and 18,000 translator outputs across six invented domains.

The corpus is part of the engineering trust boundary, not a benchmark claim. It covers clean single- and multi-claim translation, semantically equivalent AST variations, translator disagreement, declared ambiguity, unsupported content, stale hashes, unknown symbols, schema violations, malformed JSON, duplicate claim IDs, prompt-injection pressure, and partial translator failure.

Required properties:

- all records are local and usable without an API key;
- generation is deterministic from a recorded seed and generator version;
- every query binds to one exact policy model ID and semantic hash;
- exactly three translator positions are preserved per query, including rejected outputs;
- clean examples carry typed gold claims and expected logical findings;
- abstention and rejection examples carry expected alignment/intake behavior;
- data is sharded JSONL with SHA-256 checksums and exported JSON Schemas;
- a replay provider exercises the same structured-output service protocol as a live model;
- generated data is never reported as evidence of live-model accuracy.

The normative file contract, category matrix, test requirements, leakage controls, and generation commands are defined in [`synthetic_corpus_spec.md`](synthetic_corpus_spec.md).

---

## 18. Checkpoint 0.4 executable reliability contracts

### 18.1 Alias declarations

An `AliasDecl` is reviewable policy vocabulary, not a solver declaration:

```json
{
  "kind": "alias",
  "alias_id": "alias_funds_on_hand",
  "name": "funds on hand",
  "target_symbol_id": "available_budget",
  "description": "Common customer wording for the available budget",
  "provenance": [{"span_id": "span_42", "start": 10, "end": 23}],
  "status": "REVIEWED"
}
```

Requirements:

- the target must be an existing `SymbolDecl`;
- declaration IDs and normalized names remain globally unique;
- one normalized alias may resolve to only one target symbol;
- expressions continue to use the target `symbol_id`;
- alias declarations create no SMT constants or constraints;
- publication requires provenance and a non-draft status.

### 18.2 High-assurance validity recheck

High-assurance mode applies only after the primary engine reaches `VALID` and independently reproduces the Z3 unsat core. It exports the exact `M AND P AND NOT C` SMT-LIB query and replays it through cvc5.

```text
cvc5 UNSAT       -> VALID with secondary-solver evidence
cvc5 SAT         -> INTERNAL_VALIDATION_ERROR
cvc5 UNKNOWN     -> SOLVER_UNKNOWN when high assurance is required
cvc5 unavailable -> SOLVER_UNKNOWN when high assurance is required
parser/runtime error -> INTERNAL_VALIDATION_ERROR
```

The evidence records solver name, version, query kind, raw result, elapsed time, and typed status. Optional background rechecks may preserve a primary `VALID` result when the second solver is unavailable, but a positive disagreement may never be ignored.

### 18.3 Answer revision schema

```json
{
  "schema_version": "0.4",
  "revision_id": "rev_1",
  "reviser_id": "answer_reviser",
  "revised_answer": "The answer depends on whether credits are used...",
  "change_summary": ["Added the missing condition identified by the witnesses."],
  "unsupported_additions": [],
  "no_change_reason": null
}
```

The reviser receives only:

- question, original answer, and current answer;
- finding type per aligned claim;
- small sufficient rule IDs and deterministic rule renderings;
- witness differences for under-specified claims;
- source excerpts for cited rules when available;
- explicit instructions not to invent facts.

The reviser never receives authority to mark an answer valid. Every revision is translated by the full independent translator ensemble and verified from scratch.

### 18.4 Refinement stopping rules

Interactive refinement permits at most three revisions; research mode permits at most ten. The loop terminates when:

- all aligned claims receive independently validated `VALID` findings;
- the answer text hash repeats;
- the normalized logical-translation fingerprint repeats;
- the reviser declares an unsupported addition;
- translation or provider execution fails;
- `IMPOSSIBLE_PREMISES`, `POLICY_MODEL_INVALID`, `TOO_COMPLEX`, `SOLVER_UNKNOWN`, `INTERNAL_VALIDATION_ERROR`, or unsupported policy vocabulary requires manual review;
- the iteration limit is reached.

A non-valid result is never rewritten into an approval without a new complete verification run.

### 18.5 Source coverage accounting

For every normalized source span, the system tracks non-whitespace characters covered by:

```text
formalized declarations or rules
blocking/non-blocking ambiguity records
unsupported-fragment records
unaccounted gaps
```

The default review gate requires:

- the document ID to be bound to the policy module;
- no unknown span IDs in provenance;
- at least 95% of meaningful source characters to be accounted for.

Coverage is a review-completeness measure, not proof that the formalization is semantically correct.

### 18.6 Semantic version difference tests

A policy diff reports added, removed, and semantically changed declaration and rule IDs. It may also execute a stable regression-claim suite against both versions and report any finding transition, for example:

```text
VALID -> INVALID
VALID -> SATISFIABLE_BUT_NOT_ENTAILED
non-VALID -> VALID
```

Any transition to `VALID` is a safety-sensitive expansion and should require explicit reviewer approval.

### 18.7 Evaluation confidence and certification gate

Evaluation reports include Wilson 95% confidence intervals for soundness, false-positive rate, recall, and accuracy. The default research certification gate requires:

- the 95% lower bound for soundness to be at least 0.99;
- zero observed false positives;
- zero `INTERNAL_VALIDATION_ERROR`, `POLICY_MODEL_INVALID`, or `SOLVER_UNKNOWN` outcomes.

Synthetic fixture-corpus success is reported separately and cannot satisfy the live or human-authored certification gate.

## 19 Operational deployment, tenancy, and isolation (checkpoint 0.6)

### 19.1 Authentication and membership

Every required-mode API request must present a signed bearer token containing `iss`, `sub`, `tenant_id`, `roles`, `iat`, `exp`, and `jti`. Signature verification uses HMAC-SHA256 with constant-time comparison. Required-mode secrets contain at least 32 bytes, token lifetime is bounded to 24 hours, and issuer and timestamps are checked with a bounded clock-skew allowance.

A valid token is necessary but not sufficient. The server loads the active persisted membership for `sub` and `tenant_id`. The token's roles must be a subset of the membership roles. Disabled users, absent memberships, invalid persisted roles, expired tokens, and role escalation are rejected before routing.

The built-in token service is replaceable by an OIDC gateway as long as the same normalized principal contract reaches PolicyProof.

### 19.2 RBAC

Permissions are closed enums and roles are explicit permission sets:

```text
VIEWER     -> READ
VERIFIER   -> READ, VERIFY
EDITOR     -> READ, VERIFY, EDIT_POLICY
REVIEWER   -> READ, VERIFY, EDIT_POLICY, REVIEW_POLICY
PUBLISHER  -> READ, VERIFY, EDIT_POLICY, REVIEW_POLICY,
              PUBLISH_POLICY, VIEW_AUDIT
WORKER     -> READ, RUN_WORKER
ADMIN      -> all permissions for its own tenant
```

Publication, review, worker leasing, tenant administration, and verification are separately authorized. Request-body `actor`, `reviewer`, `runner`, and `created_by` fields are compatibility inputs only; the persisted actor is the authenticated principal.

### 19.3 Tenant isolation

Each persisted root resource has one immutable `(resource_type, resource_id) -> tenant_id` binding. The tenant-scoped repository verifies bindings before reads and mutations and applies bindings immediately after successful root-resource creation. Covered resources include documents, policy models and versions, builds and jobs, test suites, verifications and bundles, refinements, translation runs, and symbol indexes.

Cross-tenant access returns not-found semantics. Tenant administrators can manage users and memberships only for their own tenant. New-tenant provisioning is a control-plane/bootstrap operation rather than an ordinary tenant API operation.

### 19.4 Repository selection and PostgreSQL

`create_repository()` selects SQLite for local paths/URLs and PostgreSQL for `postgres://` or `postgresql://` URLs. PostgreSQL supplies the complete repository contract through a DB-API compatibility layer and packaged idempotent migrations.

PostgreSQL-specific concurrency rules:

- build-job leases use `FOR UPDATE SKIP LOCKED`;
- the global audit hash chain uses a transaction-scoped advisory lock;
- policy-version number allocation uses a per-model transaction-scoped advisory lock;
- nested repository transactions use savepoints and never close the shared connection;
- migration application is transactional and recorded in `schema_migrations`.

SQLite remains the deterministic single-process development backend.

### 19.5 Isolated solver and provider execution

High-risk or potentially unbounded work can execute in spawned child processes. The supervisor enforces:

- a wall-clock deadline;
- a CPU-time limit;
- a writable-heap limit on supported POSIX systems;
- forced terminate, join, and final kill if required;
- typed timeout, crash, and provider/solver failure outcomes;
- no public child traceback exposure;
- outcome and duration metrics.

Serialized Pydantic inputs cross the solver boundary. Structured-provider outputs are parsed against the requested schema inside the child before returning to the parent.

### 19.6 Embedding-backed symbol retrieval

Embedding backends expose a stable model ID, fixed dimensions, and batch embedding operation. The deterministic offline backend uses signed feature hashing over normalized token unigrams and adjacent token pairs. Production semantic models may replace it without changing the index contract.

Stored vectors are keyed by policy model ID, policy semantic hash, symbol ID, and embedding model. Search combines cosine similarity and lexical overlap. Candidate ordering is deterministic for equal scores. Merge preview is read-only and reports sort compatibility, all affected rules and aliases, overlapping names, and warnings before a merge decision is committed.

### 19.7 Telemetry and privacy

Every request receives an `X-Request-ID`. Metrics use a bounded label vocabulary and expose Prometheus text at `/metrics`. Operation events include operation, status, duration, request/trace IDs, and non-content metadata.

The following are forbidden as metric labels: policy text, source excerpts, questions, answers, claims, tokens, provider outputs, arbitrary user-generated strings, and unbounded resource IDs.

### 19.8 Deployment baseline

The reference container runs as a non-root user, uses a read-only root filesystem, drops Linux capabilities, enables `no-new-privileges`, and uses PostgreSQL health checks. Secrets are supplied through the deployment secret manager or environment injection and are never committed to the repository.

### 19.9 Acceptance criteria

- tampered and expired tokens are rejected;
- insufficient permissions and role escalation are rejected;
- one tenant cannot enumerate or read another tenant's resources;
- resource ownership cannot be rebound;
- authenticated identity controls audit attribution;
- PostgreSQL SQL translation and conflict behavior are deterministic;
- concurrent PostgreSQL leases use row locking and skip already leased rows;
- symbol embeddings round-trip and search deterministically;
- merge previews enumerate impacted rules;
- isolated solver and provider results remain schema-valid;
- all previous checkpoint tests and local corpus regression remain green.

## 20. Checkpoint 0.8 benchmark governance and provider certification

The normative benchmark-package, annotation, adjudication, split-leakage, repeated-provider, and certification-artifact requirements are defined in `spec_0.8.0.md`. A local fixture package may exercise those mechanisms, but only independently adjudicated hidden-test data and actual live-provider runs can support external accuracy or soundness claims.

## 22. Checkpoint 0.9 human evaluation and release governance

The normative requirements for human-adjudicated benchmark splits, release attestation, and certification-drift gating are defined in `spec_0.9.0.md`. This addendum was never folded back into the numbered sections above; treat `spec_0.9.0.md` as authoritative for that scope rather than looking for it here.

## 23. Checkpoint 0.10 enterprise operations and multi-tenancy

The normative requirements for OIDC integration, enforced row-level security, isolated evaluation workers, and enterprise deployment posture are defined in `spec_0.10.0.md`. Section 19 above (checkpoint 0.6) covers the earlier, narrower tenancy and isolation design; `spec_0.10.0.md` supersedes it for enterprise deployments.

## 24. Checkpoint 0.11 live LLM provider integration

None of §5-9 above describe live LLM provider integration -- it did not exist when this document's normative sections were written. The current live provider (request-ID tracing, latency metadata, bounded retry, response caching, and structured failure categorization) is specified in `llm_api_integration.md`. `GET /api/llm/status` and `POST /api/policy-units/formalize-live` are the two operations most relevant to the workflows in §7-8; `docs/api_inventory.md` covers the rest.

## 25. Skill Verification

Skill Verification -- rule-kind semantics, trace/package referential integrity, and corpus/benchmark path sandboxing for the skill-verification evaluation surface (`app.skill_verification.*`) -- is a substantial subsystem with no mention anywhere in §1-20 above; it is not a refinement of an earlier section, but an addition. It is fully specified in `skill_verification_spec.md`. The implementation plan that sequenced its delivery has been removed now that the subsystem it planned is shipped and tested (`app/skill_verification/*.py`, `tests/test_phase4_skill_semantics_integrity.py`).
