# Bidirectional literal target qualification

`TARGET_PROTOCOL_V3` in `bench.answer_specific_reference_v3` is an opt-in prompt
version. The default remains V1; V1 and V2 requests retain their exact historical
bytes. The response schema, source projection, citation domains and target-binding
checks are unchanged. The new prompt does not decide or certify an answer.

Earlier target instructions explicitly guarded against narrowing an outcome into
route existence and restricting a broad question to one better-evidenced route.
Those guards were asymmetric. A source author could instead strengthen a
possibility question into completed approval or expand a contextually specified
route into every other program, then abstain because the stronger proposition
was not established. Independent reviewers can share this framing bias.

The V3 prompt guards both directions. It distinguishes possibility, routes,
permission to apply, eligibility, likely outcomes, actual approval and guarantees;
requires agreement between answer mode and YES wording; preserves contextual and
causal scope; and asks authors to explain ambiguity rather than automatically
choose the strongest or broadest reading. A missing future administrative outcome
does not by itself defeat a route or possibility proposition. Genuine material
eligibility facts, deadlines, explicit blockers and real source gaps remain
limitations. Neither missing facts nor unstated alternative charges are invented
to force a polarity or uncertainty.

```python
from bench import answer_specific_reference_v3 as targets

request = targets.prepare_target_request(
    public_case,
    protocol=targets.TARGET_PROTOCOL_V3,
)
```

Apply opaque public identities before preparing this request. Use the exact new
prompt in source-author instructions and `TARGET_REVIEW_GUIDANCE_V3` in independent
reviewer instructions, with the reviewer's own response schema. Do not append an
older instruction that again requires completed approval for a weaker question.
Freeze new source decisions before any candidate dispatch. Do not rewrite old
targets, relabel a failed cohort, reuse its unused call slots, or compare old
candidate answers against a new target as if the contract had stayed fixed.

Mechanical tests establish protocol isolation, old-byte compatibility, complete
binding reconstruction and preservation of authored modes in downstream answer
bundles. They do not establish that a model follows the new semantic instruction.
A prospective modality/scope contrast and independent target review are required
before claiming that this refinement improves definite-reference coverage or
precision. Model agreement alone remains fallible evidence.
