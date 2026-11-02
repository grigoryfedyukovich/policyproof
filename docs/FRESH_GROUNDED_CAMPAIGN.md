# Fresh grounded campaigns and exact paired replay

The offline coordinator creates a fresh experiment using the unchanged native
0.12.34 formula/grounding workflow. It calls neither a model nor an evaluator.
An external responder supplies one immutable first response to each issued task.
The original ARC workflow and every historical profile remain available.

## Public inputs and initialization

Provide a nonempty JSON array containing exactly these keys per case:

```json
[
  {
    "id": "case-001",
    "policy_text": "The complete public policy text.",
    "scenario": "The public scenario.",
    "question": "The actual public question?",
    "candidates": []
  }
]
```

IDs must be unique and contain only letters, digits, underscores and hyphens.
Initial candidate lists must be empty for this fresh-generation protocol.
Do not include answers, annotation evidence, track labels or private evaluator
fields. The coordinator rejects extra fields; it does not select cases by gold.

```bash
python bench/fresh_grounded_campaign.py init \
  --inputs /absolute/public-inputs.json \
  --out /absolute/new-campaign \
  --max-rounds 3 \
  --pool all
```

The output must be a new directory outside the source checkout. Initialization
registers the exact public input bytes, source profile, operator-source hashes,
pool choice and complete refinement budget. It materializes an isolated
`grounded-034` runtime. Existing historical native defaults, including the 500 ms
SAT timeout, are unchanged.

`--max-rounds` accepts 2 through 5. Its number counts refinements after the initial
generation: one calibration followed by grounded rounds 2 through the selected
maximum. The default therefore permits one initial generation and three
refinements, rather than counting an empty pre-generation snapshot as stage 0.

## Fill and collect one stage

```bash
python bench/fresh_grounded_campaign.py export --out /absolute/new-campaign
```

Read `stages/stage-N-KIND/export.json` for the exact task-to-job mapping. Every
job contains an unchanged native `request.json`: prompt, complete public
payload, earlier hypotheses/diagnostics when applicable, schema and request
hash. Give the entire request to the responder. The original source text is
input data, not permission to override the experiment's isolation rules.

The responder writes the first complete `response.json` envelope at its listed
path, using a JSON serializer for the original submission:

```json
{
  "request_sha256": "the exact hash in this request",
  "provider": "actual provider or explicit unavailable value",
  "model": "actual selected model or explicit unavailable value",
  "settings": "actual settings; identify unavailable settings explicitly",
  "response": {}
}
```

`response` must be the requested formula/refinement object. Preserve the first
submission, including mistakes. Do not run a solver or validator to replace it,
resample an inconvenient answer, infer missing provider metadata, or supply
evaluator annotations. Separate tasks and separate stages require fresh first
responses even when their request hashes happen to match.

After **all issued tasks** have first responses:

```bash
python bench/fresh_grounded_campaign.py collect --out /absolute/new-campaign
python bench/fresh_grounded_campaign.py status --out /absolute/new-campaign
```

Collection archives exact response bytes and reconstructs a returned pack with
every nonresponse member unchanged. Native import, validation, SAT execution and
freezing follow. Schema-invalid response dictionaries are retained and receive
the native rejection/fallback behavior. Invalid JSON or envelopes are retained
and stop transport without repair. An interrupted or failed native operation is
recorded; the coordinator does not silently issue a replacement model attempt.

Repeat export, independent filling and collect until the registered budget is
complete. A global lack of active hypotheses stops with the actual completed
stage count; no synthetic empty round or model response is created.

## Actual stages and candidate pools

| Stage | Model work | Frozen result |
| --- | --- | --- |
| 0 | Initial generation using empty seeds and native `scope=all` | Actual completed solver-first decision freeze |
| 1 | Separate calibration seeded by every accepted initial canonical formula | Actual completed calibration decision freeze |
| 2 and later | Native grounded updates for cases with active hypotheses | Append-only native pool and whole-cohort stage freeze |

The native initial prompt calls its slot a calibration. The coordinator records
its empty-seed use as initial generation. A rejected initial first reply remains
rejected; the separately registered stage-1 attempt is not a hidden replacement.
Accepted formulas are retained even if SAT reports open, uncertain or erroneous
execution. No formula is selected by its correctness against evaluator labels.

`--pool all` retains every distinct canonical initial/calibrated formula, with
stage-qualified IDs and retained origin records. `--pool latest` selects the
latest valid formula per case, while leaving every earlier raw reply, canonical
formula and freeze intact. Choose the mode before collecting any responses.
The accumulated pre-grounding pool diagnostic is separate from the actual
stage-1 result and must not be counted as another refinement.

Before grounded preparation, the coordinator independently reexecutes both
closed solver-first checkpoints. It binds the audit report hashes to those
closed stages. Each closed stage also retains its exact `native-state.json`,
including the grounded state before a later round appends new tasks.

## Independent reexecution and evaluation

Use new report paths outside the source checkout, runtime and native checkpoint:

```bash
python bench/solver_first_replay.py \
  --runtime /absolute/new-campaign/runtime \
  --run /absolute/new-campaign/runs/initial \
  --report /absolute/reports/initial-reexecution.json

python bench/solver_first_replay.py \
  --runtime /absolute/new-campaign/runtime \
  --run /absolute/new-campaign/runs/calibration \
  --report /absolute/reports/calibration-reexecution.json

python bench/historical_replay.py \
  --runtime /absolute/new-campaign/runtime \
  --run /absolute/new-campaign/runs/grounded \
  --report /absolute/reports/grounded-reexecution.json
```

The solver-first checker reconstructs native requests and recomputes the closed
run on a temporary copy. The grounded checker reconstructs the full native
update/pool/stage chain. Both compare complete canonical JSON, including SAT
witnesses and cores, and fail conservatively on differences. They do not rewrite
source fingerprints, repair saved outcomes or certify source-faithful meaning.

After the fixed campaign and integrity checks complete, use the original native
scorers through `bench/policyproof_profiles.py`, or pass annotations to the
grounded replayer's optional scoring step. Keep unconditional binary confusion
counts, conditional binary cases, other answer types and unanswerable cases
separate. Report every recorded stage, actual model replies, accepted/rejected
responses and per-case refinement counts. Do not infer completed refinements
from emitted prompts or preview output.

The native progress report contains inherited wording about historical seed
reuse. A fresh-campaign report must instead state the actual initial-generation
cost and qualify all formula answers as provisional. Preserve the native output
as evidence rather than silently editing its provenance.

## Exact original/refactored comparison

Prepare the original runtime from the exact supplied original archive and the
same historical overlay, plus an external manifest binding every original file.
Then replay a completed fresh campaign:

```bash
python bench/fresh_grounded_pair.py \
  --campaign /absolute/new-campaign \
  --original-runtime /absolute/original-runtime \
  --source-manifest /absolute/original-runtime-manifest.json \
  --out /absolute/new-original-replay \
  --report /absolute/reports/original-refactor-parity.json
```

Before each response reuse, every issued ZIP member must match exactly. Returned
ZIP bytes are reused unchanged. The comparator independently reconstructs seed
and pool choices, then compares native receipts, formulas, outcomes, diagnostic
witnesses/cores, pools, history and per-stage state. Necessary external history
path relocation is explicitly recorded; frozen content is never normalized.
Stopped no-active campaigns replay only their actual stages and stopping state.

The report distinguishes fresh model generations from repeated executions of
the same responses. Passing replay establishes parity for the recorded campaign;
it does not prove identical stochastic responses from independent fresh model
calls. A newly measured score also does not recover an unavailable historical
checkpoint. Exact historical reproduction still requires that checkpoint's
original first responses, pools and freezes.
