# PolicyProof Local Review Workspace Tutorial

**Applies to:** PolicyProof `v0.11.5`  
**Workflow:** Local policy ingestion, LLM formalization, deterministic review, build composition, mandatory tests, and publication  
**Interface:** `/review` plus `/docs`

---

## 1. What the current page does

The page shown in the screenshots is the manual review and build workspace.

Its controls remain disabled until the required preceding state exists.

Two important details:

1. **Generate source-bound template does not call the LLM.**  
   It creates a skeleton proposal containing a blocking ambiguity.

2. **Live LLM formalization and mandatory test-suite creation are currently API or CLI operations.**  
   Use `/docs` alongside the review page, then paste the returned proposal into the workspace.

For the first end-to-end run, use a single paragraph:

```text
General admission is $50. Seniors older than 65 receive a 40% discount.
```

A blank line normally creates two source spans. That means two build jobs and two separate proposals.

---

# Part A — Start the server correctly

## 2. Stop the currently running server

The LLM provider is constructed when the application starts. Exporting the API key after Uvicorn has already started will not enable it.

Press:

```text
Ctrl+C
```

in the terminal running Uvicorn.

## 3. Activate the repository environment

From the PolicyProof repository root:

```bash
source .venv/bin/activate
```

Install the provider dependencies when needed:

```bash
python -m pip install -e '.[dev,operations,llm]'
```

## 4. Use a persistent SQLite database

Without this setting, the default database may be in memory and disappear when the server restarts.

```bash
export POLICYPROOF_DB_PATH="$PWD/policyproof.db"
policyproof init-db "$POLICYPROOF_DB_PATH"
```

## 5. Configure the LLM provider

```bash
export POLICYPROOF_LLM_PROVIDER=openai
export OPENAI_API_KEY='your-api-key'
export OPENAI_MODEL='a-model-available-to-your-api-project'
export OPENAI_API_MODE=responses
export OPENAI_TIMEOUT_SECONDS=30
export OPENAI_MAX_ATTEMPTS=2
```

To review against a local model instead, with no API key, run `ollama serve` and set `POLICYPROOF_LLM_PROVIDER=ollama` (see `docs/llm_api_integration.md`).

Do not put the API key into:

- the review page;
- a policy document;
- a JSON API request;
- the repository;
- a verification evidence bundle.

The server reads the key from its environment.

PolicyProof also auto-loads a local `.env` file from the current working directory at startup, so restarting the app or CLI is enough after editing it.

## 6. Start PolicyProof

```bash
uvicorn app.main:app \
  --app-dir backend \
  --host 127.0.0.1 \
  --port 8000 \
  --reload
```

Open:

```text
http://127.0.0.1:8000/review
http://127.0.0.1:8000/docs
```

Keep both tabs open.

---

# Part B — Verify session and LLM status

## 7. Check the browser session

### Authentication-disabled local mode

Leave the **Bearer token** field empty and click:

```text
Check session
```

Expected session information resembles:

```text
development-user · tenant default · ADMIN
```

### Authentication-required mode

Paste only the token value, without the literal word `Bearer`, then click:

```text
Check session
```

For the complete workflow, the principal needs permissions equivalent to:

```text
READ
EDIT_POLICY
RUN_WORKER
REVIEW_POLICY
PUBLISH_POLICY
```

An `ADMIN` principal is the simplest option.

A plain `REVIEWER` role may be unable to submit build-span jobs because those operations require worker privileges.

## 8. Confirm the LLM provider

In `/docs`:

1. Find `GET /api/llm/status`.
2. Click **Try it out**.
3. Click **Execute**.

Expected response shape:

```json
{
  "enabled": true,
  "provider": "openai",
  "model_name": "...",
  "api_mode": "responses",
  "cache_enabled": true,
  "credential_source": "server_environment"
}
```

You can also check from the terminal:

```bash
policyproof llm-status
```

When the response says `"enabled": false`, restart Uvicorn from the same terminal in which the LLM environment variables were exported.

---

# Part C — Ingest the source document

## 9. Fill section 1

Use the following values.

### Source name

```text
sample-policy.txt
```

### Actor

```text
reviewer@example.com
```

### Natural-language policy

For the first run, use one paragraph:

```text
General admission is $50. Seniors older than 65 receive a 40% discount.
```

Click:

```text
Normalize and create stable spans
```

Expected results:

- a document ID such as `doc_...`;
- a SHA-256 value;
- one or more stable span IDs;
- source-span cards below the button;
- the template, diagnostics, and build controls become enabled.

The page keeps track of the document ID and every span ID for you now --
you don't need to copy them down by hand for the button-based flow in Part D
below. They're only worth recording if you plan to use the raw `/docs`
endpoint directly instead (see the "Using `/docs` directly" box in Part D).

Do not use the generated skeleton as a real proposal. It intentionally contains a blocking ambiguity.

---

# Part D — Create the build, then generate a proposal with the live LLM

## 10. Create the persisted build

In section 3, use:

### Policy model ID

```text
demo_policy
```

### Build actor

```text
reviewer@example.com
```

Click:

```text
Create resumable build
```

Expected output:

- a build ID such as `build_...`;
- one job per source span;
- every job initially marked `PENDING`;
- **Generate proposal with live LLM** and **Submit proposal to first pending span** both become enabled.

Record the build ID.

## 11. Generate a proposal with the live LLM

Click:

```text
Generate proposal with live LLM
```

This calls `POST /api/policy-units/formalize-live` for you, using the
document ID and the first pending job's span ID automatically -- there's
nothing to copy or paste. It makes one LLM call per clause in the span
rather than a single call for the whole span, so it can take noticeably
longer than a single round-trip on longer spans -- that's expected, not a
stall. If the provider accepts the result, the
**PolicyUnitEnvelope JSON** box in section 2 is filled in automatically and
the status turns green: *"Live proposal accepted -- review it below, then
submit it to this span."*

The button does not submit anything on its own. Read what's in the box
first. The LLM's output is a proposal, never solver authority -- a human
still decides whether it goes any further, the same as if you'd pasted it in
by hand.

### Using `/docs` directly instead

You don't need this for the normal walkthrough, but it's useful if you want
to see the raw request and response, or to script this step. In `/docs`,
find `POST /api/policy-units/formalize-live`, click **Try it out**, and use
the document ID and span ID you recorded in Part C:

```json
{
  "document_id": "doc_REPLACE_ME",
  "span_ids": [
    "span_REPLACE_ME"
  ],
  "proposal_id": "proposal_sample_001",
  "proposer_id": "reviewer@example.com",
  "base_policy_model": null
}
```

Click **Execute**. A successful response has this general shape:

```json
{
  "accepted": true,
  "proposal": {
    "schema_version": "0.2",
    "proposal_id": "proposal_sample_001",
    "proposer_id": "reviewer@example.com",
    "document_id": "doc_...",
    "span_ids": ["span_..."],
    "declarations": [],
    "rules": [],
    "ambiguities": [],
    "unsupported_fragments": []
  },
  "diagnostics": [],
  "provisional_policy_model": {},
  "provider_result": {}
}
```

Copy only the object under `proposal` into the **PolicyUnitEnvelope JSON**
box in section 2 -- not the complete response containing `accepted`,
`diagnostics`, `provisional_policy_model`, and `provider_result`.

## 12. When the proposal isn't accepted

Whichever path you used, run:

```text
Run deterministic diagnostics
```

The desired result is:

```text
Accepted: no blocking diagnostics.
```

The source span should also be highlighted according to the proposal's provenance ranges.

Do not proceed until blocking errors are resolved. Common causes:

- incorrect `document_id`;
- the proposal omits the current `span_id`;
- a source range extends beyond the span;
- an undeclared symbol is referenced;
- arithmetic types are incompatible;
- the proposal contains a blocking ambiguity;
- the proposal contains an unsupported fragment;
- declarations are duplicated or incompatible.

The LLM output is only a proposal. Deterministic validation decides whether it enters the build.

---

# Part E — Submit and complete the build

## 13. Submit the accepted proposal

Ensure that the proposal currently shown in section 2 belongs to the first non-accepted span.

Click:

```text
Submit proposal to first pending span
```

Expected job status:

```text
ACCEPTED
```

When it becomes:

```text
REPAIR_REQUIRED
```

the common cause is that the proposal's `span_ids` did not include the exact job span.

## 14. Repeat for every remaining span

For each remaining job:

1. Click **Generate proposal with live LLM** again -- it automatically
   targets whichever span is still pending, so there's nothing to copy
   between spans either. (Using `/docs` instead, give each call a unique
   proposal ID, e.g. `proposal_sample_002`, `proposal_sample_003`, and copy
   only the returned `proposal` into section 2 as before.)
2. Run deterministic diagnostics and confirm acceptance.
3. Click **Submit proposal to first pending span**.

When all jobs are accepted, the build should become:

```text
READY_TO_COMPOSE
```

The **Compose accepted units** button then becomes enabled.

---

# Part F — Compose the policy

## 15. Compose accepted units

Click:

```text
Compose accepted units
```

Inspect the **Composition evidence** section.

The desired build status is:

```text
COMPOSED
```

Review:

```text
applied_merges
symbol_candidates
conflicts
dropped_duplicate_rule_ids
```

### When the result is `REVIEW_REQUIRED`

Do not create a version yet.

A symbol candidate may require one of:

```text
MERGE
KEEP_SEPARATE
```

Use:

```text
POST /api/builds/{build_id}/compose
```

in `/docs` with a reviewed merge decision.

Example merge:

```json
{
  "actor": "reviewer@example.com",
  "merge_decisions": [
    {
      "source_symbol_id": "candidate_symbol_a",
      "target_symbol_id": "candidate_symbol_b",
      "action": "MERGE",
      "actor": "reviewer@example.com",
      "reason": "Both symbols represent the same admission fee."
    }
  ]
}
```

Example keep-separate decision:

```json
{
  "actor": "reviewer@example.com",
  "merge_decisions": [
    {
      "source_symbol_id": "candidate_symbol_a",
      "target_symbol_id": "candidate_symbol_b",
      "action": "KEEP_SEPARATE",
      "actor": "reviewer@example.com",
      "reason": "The two values have distinct policy meanings."
    }
  ]
}
```

Proceed only after the build returns:

```text
COMPOSED
```

## 16. Create the draft version

Click:

```text
Create draft policy version
```

The server returns a version ID such as:

```text
pv_...
```

The page should automatically insert it into **Policy version ID**.

Copy and retain that ID.

---

# Part G — Review every target

## 17. Load the version

Click:

```text
Load review workspace
```

The page displays review targets for:

- symbols;
- rules;
- other reviewable declarations, when present.

## 18. Review each target

Before recording any decision, set the two fields above the target list:

- **Reviewer** (`reviewerId`) -- defaults to `reviewer@example.com`. This is
  the value recorded as `reviewer` on every decision, and is reused
  unchanged as the `actor` when you publish in Part I.
- **Review rationale** (`reviewRationale`) -- defaults to "Verified against
  the cited source text and policy intent." **This one field is shared
  across every target on the page, not per-target.** Whatever it contains
  at the moment you click a decision button is what gets submitted for
  that target. If you want a distinct rationale per target, change this
  field before clicking each target's decision button, not after.

For every target:

1. Compare it with the cited source.
2. Enter a substantive rationale (see above).
3. Choose one decision:

```text
APPROVE
REQUEST CHANGES
REJECT
```

For a successful walkthrough, every required target must ultimately have its latest decision set to:

```text
APPROVE
```

The review summary should reach a state resembling:

```text
N approved · 0 pending · 0 changes requested
```

A later review decision supersedes an earlier one.

The authenticated session principal is the persisted actor. Text fields do not grant permissions.

---

# Part H — Create and run the mandatory test suite

The current review page does not include test-suite controls. Use `/docs` or the terminal.

Set:

```bash
BASE='http://127.0.0.1:8000'
VERSION_ID='pv_REPLACE_ME'
```

For authentication-required mode:

```bash
export POLICYPROOF_TOKEN='your-token'
```

Build an optional authorization-header array:

```bash
AUTH=()
if [[ -n "${POLICYPROOF_TOKEN:-}" ]]; then
  AUTH=(-H "Authorization: Bearer $POLICYPROOF_TOKEN")
fi
```

## 19. Retrieve the policy model

```bash
curl -fsS "${AUTH[@]}" \
  "$BASE/api/policy-models/versions/$VERSION_ID/review" \
  > /tmp/policyproof-review.json
```

Extract the model:

```bash
jq '.version.policy_model' \
  /tmp/policyproof-review.json \
  > /tmp/policyproof-model.json
```

## 20. Generate deterministic rule tests

Create the request:

```bash
jq -n \
  --slurpfile model /tmp/policyproof-model.json \
  '{
    policy_model: $model[0],
    timeout_ms: 2000
  }' \
  > /tmp/policyproof-generate-tests.json
```

Call the generator:

```bash
curl -fsS "${AUTH[@]}" \
  -H 'Content-Type: application/json' \
  -X POST \
  "$BASE/api/policy-models/tests/generate" \
  --data-binary @/tmp/policyproof-generate-tests.json \
  > /tmp/policyproof-generated-tests.json
```

Inspect the result:

```bash
jq '{
  all_entailment_tests_passed,
  test_count: (.tests | length),
  findings: [.tests[].entailment_result.finding]
}' /tmp/policyproof-generated-tests.json
```

The desired result includes:

```json
{
  "all_entailment_tests_passed": true
}
```

## 21. Create an active mandatory suite

Extract the generated test cases:

```bash
jq '[.tests[].entailment_test]' \
  /tmp/policyproof-generated-tests.json \
  > /tmp/policyproof-test-cases.json
```

Build the suite request:

```bash
jq -n \
  --slurpfile cases /tmp/policyproof-test-cases.json \
  '{
    name: "Generated mandatory rule tests",
    cases: $cases[0],
    created_by: "reviewer@example.com",
    mandatory: true,
    activate: true
  }' \
  > /tmp/policyproof-create-suite.json
```

Create the suite:

```bash
curl -fsS "${AUTH[@]}" \
  -H 'Content-Type: application/json' \
  -X POST \
  "$BASE/api/policy-models/versions/$VERSION_ID/test-suites" \
  --data-binary @/tmp/policyproof-create-suite.json \
  > /tmp/policyproof-suite.json
```

Capture the suite ID:

```bash
SUITE_ID="$(jq -r '.suite_id' /tmp/policyproof-suite.json)"
echo "$SUITE_ID"
```

## 22. Execute the suite

```bash
curl -fsS "${AUTH[@]}" \
  -H 'Content-Type: application/json' \
  -X POST \
  "$BASE/api/policy-models/test-suites/$SUITE_ID/runs" \
  --data '{
    "runner": "reviewer@example.com",
    "timeout_ms": 2000
  }' \
  > /tmp/policyproof-suite-run.json
```

Inspect:

```bash
jq '{
  run_id,
  suite_id,
  passed,
  results: [
    .results[] |
    {
      test_id: .test_case.test_id,
      expected: .test_case.expected_finding,
      actual: .actual.finding,
      passed
    }
  ]
}' /tmp/policyproof-suite-run.json
```

The suite-level result must be:

```json
{
  "passed": true
}
```

---

# Part I — Evaluate readiness and publish

## 23. Return to the review page

Click:

```text
Evaluate strict publication readiness
```

The page uses gates equivalent to:

```text
review decisions required
tests required
minimum source coverage = 0.95
```

Expected readiness indicators (each is a raw count from the API response,
not descriptive text -- "Review approvals" shows a number equal to the
total target count once every target is approved):

```text
Ready: YES
Review approvals: N
Mandatory tests: 1/1
Blocking issues: 0
```

When ready, the publish button becomes enabled.

## 24. Publish

Click:

```text
Publish with review and test gates
```

Expected result:

```text
Published immutable version pv_...
```

The publish button becomes disabled again because the version is immutable.

---

# Part J — Verify the published result

## 25. List versions

```bash
curl -fsS "${AUTH[@]}" \
  "$BASE/api/policy-models/demo_policy/versions" \
  | jq '.versions[] | {
      version_id,
      version_number,
      status,
      semantic_hash,
      published_at
    }'
```

Expected status:

```json
{
  "status": "PUBLISHED"
}
```

## 26. Verify the audit chain

```bash
curl -fsS "${AUTH[@]}" \
  "$BASE/api/audit-events/verify?full=true" \
  | jq
```

Expected:

```json
{
  "chain_valid": true
}
```

---

# Common failure states

| Symptom | Cause | Resolution |
|---|---|---|
| LLM status says disabled | Provider environment was absent when the server started | Export variables and restart Uvicorn |
| `503 authentication` | API key was rejected | Check the server-side key and API project |
| `503 model_unavailable` | Configured model is unavailable | Change `OPENAI_MODEL` and restart |
| `422 deterministic intake` | LLM output failed schema or semantic checks | Inspect diagnostics, edit, or rerun |
| Job becomes `REPAIR_REQUIRED` | Proposal does not bind to the exact span | Regenerate with the pending job's span ID |
| `403` on span submission | Principal lacks worker permission | Use `ADMIN` or an appropriately combined role |
| Build never reaches `READY_TO_COMPOSE` | At least one job is not accepted | Repair and resubmit every span |
| Build becomes `REVIEW_REQUIRED` | Symbol candidate or conflict needs resolution | Submit reviewed merge decisions through `/docs` |
| Readiness says no mandatory suite | No active mandatory test suite exists | Create one with `mandatory: true` and `activate: true` |
| Readiness says latest run did not pass | Suite exists but has not passed | Execute it and inspect failing cases |
| Source coverage below `0.95` | Provenance does not cover enough source text | Correct source references |
| Work disappears after restart | In-memory database was used | Set `POLICYPROOF_DB_PATH` before startup |
| Page reload loses current controls | Browser state is page-memory only | Retain IDs; persisted objects remain in SQLite |

---

# Minimal first demonstration

```text
one paragraph
→ one stable span
→ one live LLM proposal
→ deterministic diagnostics
→ one accepted build job
→ composition
→ draft policy version
→ approve every review target
→ generate mandatory test suite
→ passing test run
→ strict publication readiness
→ immutable publication
```
