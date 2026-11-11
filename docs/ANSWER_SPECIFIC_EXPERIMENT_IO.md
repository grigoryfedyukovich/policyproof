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
