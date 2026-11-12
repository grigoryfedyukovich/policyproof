# V3.4 interpretation-aware generation

`bench.answer_specific_interpretation_v34` is an opt-in end-to-end research
path. Legacy target, answer, applicability and review protocols keep their
request/replay contracts. A selected reading may differ from the original target;
this is a new treatment of the original question, not same-target repair.

`prepare_interpretation_request(target_request, bound_target)` binds the complete
source, question, scenario and original literal target before a candidate exists.
The qualification response separates one preferred contextual reading, plausible
alternatives and scope/mode mismatches, with actual missing facts and source
resolvability recorded per reading. Preference must come from context rather than
which reading is easiest to answer. Citation-only differences cannot make two
copies of one proposition into different readings. Semantically equivalent
paraphrases and claimed source support still require independent judgment.

Pass `protocol=PROTOCOL_V341` to opt into the V3.4.1 source request. It publishes
question/policy/context citation domains and preference-count constraints in the
response schema, and states those existing requirements explicitly in the prompt.
Native preference and evidence validation is unchanged. V3.4 remains the default
and preserves its request bytes, including the two rejected first replies from
the development check; V3.4.1 is a new request, never a repair of those replies.

`validate_interpretation_qualification` preserves exact first bytes in
`qualification_raw_hex`, assigns stable reading IDs and binds the original inputs.
`verify_interpretation_binding` reconstructs from those bytes. Structural
validation enforces preference/support consistency and citation provenance; it
does not prove question fidelity, the selected reading's truth, missing-fact
materiality, or the absence of polarity hints in free text.

`prepare_answer_bundle` emits a candidate request only for one preferred,
source-definite reading. Otherwise it returns `request=None` and an explicit
no-call abstention reason. Do not dispatch such a bundle or replace it with a
favorable alternative. Missing facts that can change the preferred claim prevent
a source-definite designation; irrelevant unknown facts remain visible.

For a dispatched candidate, `selected_literal_target` is immutable. Only readings
marked `plausible_alternative` enter `qualified_alternative_readings`; mismatches
remain separately visible in `rejected_readings`. Candidate uncertainty must
concern the selected proposition rather than silently strengthen it with another
reading. `validate_answer` checks the existing LiteralAnswer contract against that
selected target and preserves both alternative and rejected-reading provenance.
It is not independent semantic revalidation.

The experiment operator must freeze an enrollment denominator and call budget,
independently check interpretation preference/source support before candidate
calls, capture first bytes without retries, and validate generated claims against
the selected reading and original question. Any native-review projection must be
explicitly registered as a deterministic projection, not a new source-author
response or a transport correction. Original targets and results remain unchanged;
changed-target results and exposed development diagnostics cannot establish
same-target recovery or held-out coverage gains.
