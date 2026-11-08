# V3.4 code-derived source inventory freeze

V3.3 remains a failed first-response result. Its native `Inventory` validator is unchanged and its frozen response must not be repaired or relabeled.

V3.4 adds a separate authoring envelope in `app.translation.source_frontend_scoped_v34`. The source author no longer writes metadata that is a pure function of executable expressions:

- requirement `predicate_ids` are derived from assertion AST references;
- conditional-guard `predicate_ids` are derived from guard AST references;
- acquisition `action_predicate_ids` and `external_predicate_ids` are derived from condition references and declared semantic roles.

Semantic link fields that are not mechanically determined by one expression remain authored, including fact-request predicates, policy-gap links, requirement ownership, scopes, alternatives, citations, and acquisition requirement links.

Materialization strictly decodes the raw JSON response, rejects duplicate JSON keys, rejects unknown executable symbols, derives the omitted lists, then validates the resulting object through the unchanged V3.3 native `Inventory` and source-parent checks. Native type, role, source-citation, scope, ownership, exact-reference, and six-action-budget checks therefore remain authoritative.

Before review, V3.4 creates an `InventoryFreeze` containing hashes for the V3.3 source request, V3.4 authoring request, exact raw author response, typed authored inventory, native inventory, and the complete derived-reference table. `make_review_request` requires the authoring request and raw response as well as the freeze. It replays materialization and compares the full artifact before passing only the frozen native inventory to independent semantic review. A self hash alone is not proof that an inventory was derived from the recorded response.

The controller freezes the artifact bytes before the review callback, checks both review-request and freeze bytes afterward, and replays materialization before readiness or dispatch. Missing or changed lineage therefore cannot be silently replaced by rehashing an altered inventory or reference table. Policy gaps and findings retain their native blocking behavior, and the initial candidate path still requires full V3.3 parent preflight and native formula validation.

This stage performs no live model calls and no semantic-review sampling. It removes the mechanical reference-list failure mode only; source meaning, policy-gap completeness, citations, and the English target remain independently reviewable and blocking.
