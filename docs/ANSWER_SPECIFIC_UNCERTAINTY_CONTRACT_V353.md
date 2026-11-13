# V3.5.3 uncertainty-contract presentation

V3.5.3 is an opt-in successor to V3.5.2. It changes the model-visible review contract and request/result protocol identities. It does not rewrite or rescore any earlier response.

The change addresses two representation failures exposed by the closed V3.5.2 answer-invariance pilot. First, the truth status of an atomic unknown is now stated separately from the aggregate truth of an expression that contains it. A false conjunction does not make a different unknown conjunct false, and `supported_complete` still requires the candidate status to match the complete mapped source expression. Second, `status: partial` now requires a non-null, nonempty `residual_uncertainty` in the published JSON schema, matching the existing native Pydantic rule.

The prompt explicitly permits truthful non-complete mappings when an atomic candidate uncertainty is only one part of an inactive exception. The atomic unknown must remain visible. Every source activator is still assessed independently. A partial mapping that spans several ordinary prerequisites likewise keeps each prerequisite visible and supplies a residual explanation. Such a mapping does not inherit exception materiality. A negative answer still needs its independently sufficient denial, exact branch-materiality assessment, and alternative-basis coverage.

No safety gate is relaxed. Literal-target truth, source/context citation requirements, code-owned fact roles, exact exception activation and override sets, supported-complete status/effect checks, alternative-basis coverage, negative-branch witnesses, and retain-or-abstain reduction remain native requirements. Missing activation evidence is not predicate-specific falsehood, and a requested grant is not a granted request.

Experiment source exposure is also registration-owned in V3.5.3 development checks. Report metadata derives `locally_unused_issuer_policy_families` from the frozen `source_exposure` registration field rather than copying a separate literal novelty flag. This metadata repair does not change historical pilot bytes or scores.

The focused regression suite covers both exposed contract failures and unsafe near neighbors: inactive conjunction plus atomic unknown, false complete-expression equivalence, partial multi-prerequisite mapping with an independent denial, missing partial residual, answer-changing active restriction, branch-specific materiality conflict, and the pre-existing supported-complete ordinary atomic identity path.
