# Scoped source frontend V3.3

`app.translation.source_frontend_scoped` is a prospective successor to V2. It
does not reinterpret V2 replies or change recorded pilot results. Source
interpretation and classification remain cited, fallible hypotheses; the
frontend checks structure, lineage and review rather than English truth.

The scoped protocol requires a reviewed `question_kind`: an ordinary policy condition,
feasible acquisition ("can obtain"), or realized acquisition ("has obtained").
Choosing that kind remains a fallible interpretation of the fixed English
question. Acquisition targets require an explicit cited relation joining
distinct eligibility, feasibility and actual-result predicates. Old V3/V3.1/V3.2
request bytes are rejected; frozen experiments use their saved runtime.

Inventories bind the exact reviewed target program and action stages. Supported
stages are eligibility, application, acquisition, activation and use. Every
requirement belongs to one program/stage. The compiled operative requirement
list includes only the target's program and stages; other clauses remain visible
in the inventory and vocabulary. Scope labels are independently reviewed.

Review requests now include a code-derived `ScopeProjection`: operative and
contextual requirement, fact-request and acquisition-relation IDs. Contextual
clauses must still be reviewed, including their scope assignments, but are not
target prerequisites or requested observations. A cited finding about a
contextual clause remains blocking; the projection never suppresses findings.

An exception has explicit cited links to the base requirements it modifies.
Links must remain in the same program and stage. This prevents an associated
educator-card exception from silently waiving an ordinary-card prerequisite.
Represent unsupported relationships as policy issues, not invented exceptions.

`FactRequest` has owner `scenario_fact`, references declared primitive facts and
the source requirements/guards that use them, and has no observed value field.
For example, a clear rule requiring available tickets can request the visit's
availability without claiming the source failed to define the rule. A fact
request does not establish its predicates and does not authorize an answer.

Every predicate declares a semantic kind and value domain. Only `observation`
predicates have primitive `fact` roles. Controllable Boolean `action` choices,
Boolean actual `result` states and other `derived` predicates cannot be requested
or supplied as prior observations. Moving an action into a fact description is
not a valid substitute for modeling acquisition. Predicate meanings and domain
choices still require source review; the code cannot infer them from English.

An `AcquisitionRelation` has one direction, `enables` or `necessary`, with cited
requirement links in the same program's eligibility/acquisition stages. Its
Boolean condition names its declared external observations and, for enabling
relations, explicit action choices and the route's eligibility predicate.
Necessary conditions are action-free and may omit eligibility, for example when
availability is independently necessary. All declared external/action inputs
must occur; no undeclared inputs may occur. A complete enabling condition
describes a feasible plan; the
compiler existentially eliminates at most six Boolean actions jointly within
that condition. It emits a sufficient implication to feasibility, never a
guarantee of actual issuance. Necessary implications are retained separately;
no converse, closed-world denial or exhaustive alternative set is inferred.
The fixed output is bound to feasibility or actual result according to the
reviewed question kind. Necessary-only feasibility needs a linked policy gap
for unresolved sufficiency and therefore cannot pass strict source admission.

V3.3 permits different route eligibility predicates with one shared feasibility
and actual-result pair per program. It does not force all alternative route
eligibilities to hold at once. Necessary implications preserve the authored
condition exactly; no branch membership, guard or eligibility condition is
silently inserted. Any restricted necessary implication must encode a cited
restriction rather than applying a branch-only rule globally.

The discovery schema explicitly forbids using the fixed target output as a
source predicate's executable symbol. Native parent validation rejects such a
collision before independent review, rather than waiting for readiness.
The source may declare its own feasibility symbol; code binds the fixed output
to it later. Discovery schema lineage includes this target-specific reservation.

Conditions must describe complete source-backed plans, including any relevant
action restrictions. Cited source review must check that claim and its relation
to linked requirements; the compiler does not discover omitted plan constraints
or prove eligibility definitions from English. Different enabling relations are
alternative plans. A later source/candidate qualification remains necessary.

`PolicyGap` instead has owner `policy_semantics`, an explicit unresolved rule,
program/stage, citations and optional affected requirement/predicate IDs. It
cannot be read as a fact request. All such issues remain attached to the frozen
inventory and block strict source admission. A model can still misdescribe an
issue in English; exact independent review of both classification sets is
required. An unsupported classification finding blocks readiness as well.

A policy gap's scope is its primary question locus, not a limit on its effects.
Its explicit affected requirement IDs may span multiple programs/stages. The
frontend derives the affected scope set from those links and preserves it in
readiness; authors do not duplicate that metadata. This does not waive or modify
any requirement. Unlike ambiguity links, exception waivers and fact requests
retain their exact same-program/stage checks. All policy gaps still block strict
admission, including ones outside the target stage.

The first V3 development comparison exposed the overly restrictive single-stage
gap check. Its requests/outcomes stay pinned to its original runtime. Protocol
`source-formula-frontend-v3.1` corrected that representation prospectively. The
current V3.3 protocol retains the correction without adapting older responses.

Alternative groups default to open coverage. An exhaustive claim needs an
explicit cited basis and review. The frontend never derives an off-season
predicate by negating another period or invents an exhaustive calendar partition.
It does not prove the source supports a model's exhaustiveness claim.

Two separate artifacts carry different permissions:

- `VocabularyReadiness` records a reviewed typed inventory, operative/nonoperative
  requirement IDs, fact requests and every open policy gap. It has no candidate
  dispatch or answer-release authority.
- `Admission` requires readiness with no open policy gaps. It may support a new
  initial request only after full byte-bound preflight. It still has no answer-
  release authority; native candidate and source/observation qualification remain
  necessary downstream.

The provider-neutral controller is `bench/source_frontend_scoped_pilot.py`.
With unresolved policy meaning it returns `VOCABULARY_READY_SOURCE_PENDING` and
does not call the initial provider. Findings or incomplete classification stop
earlier. Callback failures and request mutation preserve attempt counts; there
are no retries or repairs. Source, inventory, review request, review, initial and
registration bytes are separately bound and replayed before dispatch.

Initial requests carry the reviewed predicate semantics, operative source
requirements, scope projection and acquisition relations. Code generates
mandatory directional acquisition rules, target binding and nonnegative-count
domain rules. These are prospective source constraints, not hidden reference
answers. Optional explicit observations use predicate IDs and strict Bool/Int
values; negative counts and action/result assignments fail before initial
dispatch. Omission means unknown. Prose is never silently converted into
observations. Other integer domains permit negative integers where appropriate;
Real-valued explicit observations are not yet supported by this interface.

The controller validates a returned initial formula against the native schema,
exact declarations/query/outputs and every mandatory rule before accepting it.
Its premise may reference only observations. A lazy native solver check rejects
premises inconsistent with count domains or supplied observations, separately
from policy solving; invalid observations are not interpreted as a policy NO.
An unknown/timeout result blocks acceptance. Discovery and review imports remain
solver-free. This boundary does not certify additional candidate rules, the
truth of a source-authored acquisition relation, or answer release.

The V2 structural validator is reused only for expression/reference/type checks.
Its internal validation view retains every policy issue as unresolved; it is
never admitted. Program/stage ownership and the original V3 gap records are
validated separately and remain bound by the V3 inventory hash.

## Case-specific qualification boundary

V3 deliberately does not clear a policy issue because it was labelled irrelevant,
assigned a different stage or accompanied by a fact request. The existing V2
source-condition mechanism can prove restricted issue relevance in an eventual
case. A separate opt-in [review-driven correction and structured-case proof
path](SOURCE_REVIEW_CORRECTION_AND_CASE_PROOFS.md) binds the frozen issue, cited
effect restriction, actual target, native source assertions, primitive
observations and proof replay. It requires a fresh independent source/effect
review and native observation qualification before a conditional structured-case
decision. It does not grant global admission or candidate dispatch through this
controller. Readiness with open policy gaps remains insufficient for this
controller's dispatch gate. Old answers and scores remain unchanged.

## Local qualification

Run `tests/test_source_frontend_scoped.py` and
`tests/test_source_frontend_acquisition.py` alongside the V2 frontend and native
repair/source tests. Controls use authored reconstructions of the exposed pilot
failure classes; they are not new live source results. Keep executed reports and
benchmark evidence local and out of commits.
