# Exact ordinary correspondence (V3.5.2)

V3.5.2 preserves the V3.5.1 target anchor and code-owned empty-override behavior, but separates two meanings that previously shared `supported_complete`.

A complete exception correspondence still names one code-owned exception, exactly its activation predicates, and the same activation structure. That path alone can delegate candidate-uncertainty materiality to the exception logic.

A complete ordinary correspondence instead has `exception_id: null`, `mapping_kind: atomic`, `operator: single`, and exactly one source fact whose code-owned role is `ordinary_prerequisite`. The candidate uncertainty and mapped source fact must agree on both truth status and materiality effect, and the correspondence itself must cite independent policy and question/scenario evidence. Exception activators, overrides, other substantive conditions, mixed identities, bogus IDs, status disagreement, and materiality disagreement are contract errors.

Ordinary correspondence is an identity assertion, not an uncertainty waiver. If the ordinary source fact is still unknown and answer-changing, both the source fact and the corresponding candidate uncertainty remain native blockers. This is intentional and prevents the narrow unreported-exception relaxation from leaking into ordinary prerequisites.

The response schema advertises this distinction directly: a `supported_complete` mapping with null exception identity is constrained to one ordinary source fact. Historical V3.5.1 validation is unchanged and still rejects complete mappings without an exception identity.
