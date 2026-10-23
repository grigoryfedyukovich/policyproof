# Unmatched targets: bounded repair ownership (0.12.13)

An unmatched Boolean placeholder still skips the verifier and abstains. Previously
that early exit could issue a question retry, but bypassed the existing later
unsupported-policy fallback. A missing CAR sink therefore could not reach its
repair owner through `--refine-bundle`.

The no-target branch now uses the existing planner and persistent controller:

1. Continue only for `NO_TARGET`. `OTHER` and meaningful diagnostic candidates
   retain their existing paths; this does not reinterpret question prose.
2. Run the existing unmatched-policy localizer. Retain only candidate fragments
   that are verbatim substrings of the current policy. These are review signals,
   not proofs of a CAR error, representability or query equivalence.
3. If policy candidates exist, issue the existing isolated `refine_car` phase
   before a question retry. Its payload contains the policy, existing CAR and
   source fragments; it contains no question, scenario, answer or solver finding.
4. Otherwise, a plausible existing outcome or an explicitly blocking ambiguity
   can issue `refine_question`, with `verifier_ran=false`. An explanatory note
   alone is insufficient. With no positive evidence, stop without a pack.
5. Owner budgets, repeated-request handling and stopping use the existing
   controller. A stopped CAR request does not spill into a question retry.

The manifest records `unmatched_target_refinement`, including both candidate
inventories and the route. No placeholder is submitted to SAT. No new source
rule, fact, action alias, target or committed answer is synthesized.

The CAR repair prompt uses the same eligibility-force contract as initial
extraction. Tentative wording alone does not establish a grant; a separate
source-backed definite clause and all its conditions are required. The older
repair instruction was weaker than the first-pass instruction at this point.
The isolated repair prompt also includes the shared Boolean CAR contract and
the JSON schema rendered from the live model. Scope offsets refer to the repair
payload's `policy_text` field, rather than the initial extraction field `text`.

Returned CAR repairs use the existing validation/apply workflow. A changed CAR
requires regenerated dependent prompts; reuse a filled phase only when its
prompt and semantic dependencies still match. A failed or unchanged repair is
not a reason for an unlimited new filling round.

This change restores reachability of a documented repair route. Lexical routing
can select the wrong actor, object, modality or source scope; the candidate set
must not be reported as a count of confirmed translation errors. The normal
consume path, initial extraction prompts, answer gates and verifier semantics are
unchanged. Existing frozen fills are therefore expected to keep their answers
until a source-warranted repair and its dependent translations are applied.

## 0.12.14: raw repair acceptance

Each filled `refine_car.json` must validate against the complete live
`AtomListEnvelope` before a preview or promotion. Unlike legacy first-pass
compatibility parsing, policy repair acceptance does not coerce bad supported
records into unsupported text, drop atoms or accept a partially salvaged theory.
A correct JSON shape is necessary, not a certificate of source faithfulness.

This check precedes semantic no-op comparison and retirement of old preview or
auxiliary artifacts. Candidate validation checks the raw policy again, so an
older preview cannot bypass the rule. Unchanged legacy base CARs remain readable
on scenario/question-only paths; newly submitted CAR repairs use the strict rule.

Construction and validation failures mark the bounded session `rejected` without
changing the live base files. Rejected requests cannot be reissued or previewed
again. A fresh request is not created merely to rescue the same invalid reply.
An exhausted budget still allows finishing work already issued before exhaustion.

An operator that prepares packs programmatically must attach the existing
`RefinementRuntime` before invoking the phase writer, or explicitly issue the
same source-only payload through that runtime. The public CLI does this. Writing
prompt files alone does not register a controller request. Do not fabricate
controller JSON or past request histories to work around missing registration.
