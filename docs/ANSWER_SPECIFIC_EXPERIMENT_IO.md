# Answer-specific experiment identity and reply I/O

`bench.answer_specific_experiment_io` is an opt-in operator boundary. It does not
change old requests, target/reference bindings, validators, scoring or model-call
limits. Apply it before a new experiment is frozen; never reblind a closed run.

`blind_public_cases` accepts only the four public fields and replaces their IDs
with keyed opaque IDs. Keep its private seed and original-ID mapping evaluator-side.
Policy, question and scenario text remain exact. Build source-target requests and
every later bound request from this projection. Job directory names must also be
opaque (`j-` plus 24 hex characters), with no arm or mechanism cues.

`check_model_request` checks the public ID and rejects structural evaluator data
in the entire instance payload, including nested fields. Response-schema field
definitions are separate from instance data, since source-only authors need a
schema that asks them to produce a reference. This preflight is not a semantic
leak detector: review prompts, schemas, path names and source context for design
cues before dispatch. It cannot make previously exposed policies held out.

To persist a first response, use the fixed standard-library writer. Give it the
pre-created opaque job directory and the frozen request's actual byte SHA-256.
`capture_command` builds a shell-quoted invocation; append a **quoted** heredoc
with a delimiter that does not occur as a line in the response:

```sh
.venv/bin/python -B -m bench.answer_specific_experiment_io capture \
  --job-dir /absolute/experiment/jobs/j-aaaaaaaaaaaaaaaaaaaaaaaa \
  --request-sha256 FROZEN_REQUEST_FILE_SHA256 <<'PP_RAW_END'
{"answer":"yes","other_fields":"follow the actual frozen response schema"}
PP_RAW_END
```

The example object illustrates transport only, not a valid answer protocol. Supply
the actual full schema-root response. Do not embed the response in Python code,
use an interpolating heredoc, or splice it into an executable expression. The
heredoc's final physical newline is part of the captured raw response.

The writer verifies the request bytes and creates only `response.json` with
exclusive creation. It returns a receipt on stdout, outside the raw response.
It does not parse, trim, canonicalize, fix or retry a reply. Empty, malformed,
BOM-prefixed and literal-trailer responses are preserved for the native validator
to accept or reject. An existing response or symlink cannot be overwritten.
Missing or failed capture consumes its registered slot; the operator still owns
the immutable dispatch ledger, whole-wave freezes and complete denominators.

The writer reads stdin fully before creating the output. A filesystem write
failure can leave a partial first file; retain it as an operational failure rather
than replace it. Hash checks bind normal operator use; they do not establish
semantic truth or protect against a malicious actor changing the request later.
No Python executable bytes, modes or dependencies are modified.

## Schema and dispatch preflight

New runs can use `bench.answer_specific_dispatch_preflight` after each stage's
request has been prepared. This additive boundary checks the request seal,
opaque public identity, structural data separation, complete response schema,
isolated `fork_turns="none"`, and tool task-name grammar (`[a-z0-9_]+`). It rejects
uppercase or otherwise invalid task labels; it never renames them silently.
The supported schema dialect is JSON Schema 2020-12, used when `$schema` is
omitted as well. The declared `jsonschema` development dependency is required;
unavailable validation fails closed. Existing `check_model_request` and the raw
reply writer retain their original contracts.

```python
from bench.answer_specific_dispatch_preflight import freeze_dispatch, reserve_dispatch

# job_dir already contains the exact frozen request.json. The hash is over the
# actual file bytes, including whitespace, not its decoded/canonicalized object.
preflight = freeze_dispatch(job_dir, frozen_request_byte_sha256, {
    "task_name": "campaign_review_001",
    "model": registered_model,
    "fork_turns": "none",
    "message": frozen_worker_instruction,
})
# Freeze the preflight record/hash into the operator's registered wave manifest.
# Immediately before the single actual tool call:
arguments = reserve_dispatch(job_dir, preflight["record_sha256"])
```

`freeze_dispatch` exclusively creates `spawn-arguments.json` and
`dispatch-preflight.json` only after input checks pass. `reserve_dispatch`
rechecks the request/argument bytes, schema, task name and trusted preflight
binding, then exclusively creates `dispatch.json`. It returns the exact frozen
arguments; **neither function sends a model call**. The marker records
`reserved_not_sent`, not a successful dispatch or terminal response. The operator
must perform the actual tool call once and retain its real result/terminal receipt.
An interrupted reservation cannot be reused automatically. Keep the campaign call
limit, failure accounting and all-response wave freeze in the operator ledger.

Apply this boundary separately to target, interpretation, anchor, source,
generation and dynamically prepared binary review, as well as source-only jobs.
A schema or task-name error is a pre-dispatch operational failure with zero sent
calls. Correct it in a separately frozen future request; never change a frozen
request, retry an adjudication, rewrite raw bytes, or omit the failed case.
The boundary checks schemas without normalization. For new V2 sessions needing
the versioned schema presentation, select the explicit
[V2 basis profile](ANSWER_SPECIFIC_FACT_COMPLETION_V2.md#opt-in-json-schema-presentation)
before any requests are prepared.

## Authored QA control references

Pass the blinded public control to
`answer_specific_control_preflight.prepare_source_review`. Before dispatch,
use `prepare_authored_reference` to seal the private answer, answer mode, verbatim
question clause, and approval dependency. Register its digest evaluator-side.
Send the source-only request to a fresh reviewer and collect its first response
with the byte writer above.

Pass the reply, authored reference, and registered reference digest to
`freeze_scoped_control`. The reviewer independently cites the same question
clause and classifies the mode and approval dependency. This accepts a longer
verbatim excerpt when it adds only a declarative preface to the same intact
question. A scope or verdict mismatch blocks enrollment. A YES also requires
support for every declared prerequisite and any required discretionary decision.

V4 and V5 source reviews require decisive evidence for NO. For an
`approved_outcome` question, the authored reference and review agree on
whether the question asks about a reported event or an outcome determined by
policy. A factual NO requires a verbatim negative scenario observation. A
policy-derived NO requires a verbatim cited rule or a refuted requirement tied
to a quoted scenario fact. An independent blocker can settle NO while other
facts remain open. An unreported condition alone leaves the answer unresolved.

V5 is the default source review for new controls and produces a V6 freeze.
When a V5 NO agrees with the authored reference, call
`prepare_negative_support_check` with the source request, first reply, and
registered reference. Register the returned checker request ID and freeze its
canonical `request.json` bytes before sending it to a fresh session.
The checker sees the public inputs
and the cited negative claim. It judges whether the evidence settles the exact
question, including whether an unresolved route or exception could allow YES.

Capture the checker's first reply with `capture_reply`. Keep the receipt it
returns in the evaluator's capture record alongside the raw reply. Pass the
reply as `negative_check_raw`, the registered request ID as
`trusted_negative_check_sha256`, and the stored receipt as
`trusted_negative_check_receipt` to `freeze_scoped_control`. The receipt's
request hash covers the complete canonical request bytes, including the
request ID. The operator supplies the receipt emitted at capture time.

A V6 NO qualifies only when the receipt matches both byte streams and the
checker sustains the claim with the required citation. Missing, rejected, and
invalid replies leave the case out of candidate dispatch. Keep their captured
bytes and dispositions in the experiment record. YES and abstain use source
qualification alone.

Register the returned freeze digest evaluator-side and pass it as
`trusted_sha256` to `prepare_control_prediction`. It replays the source and
required checker replies and binds the candidate request to the reviewed
question, policy and scenario. The runtime rechecks the V6 receipt during
replay. Entailment remains a reviewer judgment. Historical V1 through V5
freezes use their recorded protocols. For direct reconstruction, pass the
archived source protocol to `prepare_source_review` and use `freeze_control`
for V1 or `freeze_scoped_control` for V2 and later. Select
`freeze_protocol=FREEZE_PROTOCOL_V5` when reconstructing a historical V5
freeze from its source and checker replies.

## Receipt-bound policy QA predictions

New requests from `prepare_prediction` and `prepare_control_prediction`
default to V7. V7 uses the V6 prediction prompt and response schema. Freeze the
canonical request bytes and capture the first reply with `capture_reply`.
Keep the returned receipt in the evaluator's capture record.

Pass the original reply bytes and `trusted_prediction_receipt` to
`validate_prediction`. V7 verifies both byte streams before interpreting the
reply. Supply the evaluator's original receipt again when calling
`verify_prediction_result`, `prepare_challenge`, `validate_challenge`, or
`reduce_answers`. Replay also checks the copy stored in the validated result.
The receipt stays evaluator-side.

A missing or mismatched receipt raises a binding error. Keep that case in the
experiment denominator as an operational failure. A correctly captured
malformed reply produces a recorded invalid result. For historical V1 through
V6 request reconstruction, select the archived prediction protocol explicitly.
