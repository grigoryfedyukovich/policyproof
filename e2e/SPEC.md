# PolicyProof end-to-end test spec

Status: **implemented** (35/35 tests written; not yet executed against a
real browser -- see "Verification status" below).
Owner surface: `e2e/`.
Source of this requirement: `docs/checkpoint_0.11.5_migration_notes.md` §
Phase 5, itself carried over from the unit-test coverage audit that
identified `backend/app/web/*.html` as having **zero automated browser
coverage**.

## 1. Purpose

`backend/app/main.py` serves exactly two HTML pages, both plain
server-delivered files with inline vanilla JS -- no build step, no
framework, no client-side persistence:

| Route | File | Role |
|---|---|---|
| `/review` | `backend/app/web/review.html` | ingest a document, propose a policy unit per span, compose, version, review, and publish |
| `/annotate` | `backend/app/web/annotate.html` | claim, annotate, and release benchmark cases for a certification project |

Every workflow these pages drive already has API-level test coverage
(`tests/test_api_*.py`, `tests/test_checkpoint_*.py`). What was untested was
the pages *themselves*: whether the JS correctly calls those APIs, parses
their responses, and updates the DOM -- the layer a Python test can't see.
This suite exists to close exactly that gap, nothing more.

## 2. Scope

### In scope
The 15 items enumerated in the audit doc's Phase 5 section, each mapped to
one or more tests below. Also in scope, discovered as a direct consequence
of writing real browser tests: **`review.html`'s ingest handler had a
response-shape bug that broke the workspace from a fresh session** (see
§6). Finding and fixing that kind of defect is the suite's whole reason to
exist, not a side effect.

### Out of scope
- Visual regression / pixel-level assertions.
- Load, performance, or concurrency testing of the browser pages.
- Any workflow not reachable from `/review` or `/annotate` (e.g. CLI-only
  or worker-only flows already covered by `tests/test_phase1_cli.py` etc.).
- Cross-browser matrices. One engine (Chromium) is configured; adding
  Firefox/WebKit projects is a future, separately-scoped decision given the
  added CI time cost.
- Live LLM formalization (`POST /api/policy-units/formalize-live`) and
  mandatory-test-suite creation. `docs/local_review_workspace_tutorial.md`
  confirms these are intentionally API/CLI-only steps performed alongside
  `/review` (via `/docs`), never called by `review.html`'s own JS -- so
  they're out of scope by definition, not merely because this environment
  has no live OpenAI credential. `review-readiness-publish.spec.js`
  satisfies both prerequisites the same way that tutorial does: direct API
  calls as an arrange step, before exercising the actual page buttons.

## 3. Requirements → test mapping

| # | Audit doc item | Spec file | Test(s) |
|---|---|---|---|
| 1 | local session check | `session-and-tokens.spec.js` | initial-state + successful check (2) |
| 2 | document ingestion | `document-ingestion-diagnostics.spec.js` | normalize/render spans, multi-span doc, empty-text edge case (3) |
| 3 | proposal diagnostics | `document-ingestion-diagnostics.spec.js` | template ambiguity, valid-proposal acceptance, malformed JSON (3) |
| 4 | build creation | `build-compose-version.spec.js` | job-per-span creation (1) |
| 5 | span submission | `build-compose-version.spec.js` | valid acceptance, unparseable → repair-required (2) |
| 6 | composition | `build-compose-version.spec.js` | compose produces evidence (1) |
| 7 | version creation | `build-compose-version.spec.js` | version ID populated (1) |
| 8 | review decisions | `review-readiness-publish.spec.js` | load targets, approve-all, request-changes (3) |
| 9 | readiness | `review-readiness-publish.spec.js` | fails before decisions, passes once satisfied (2) |
| 10 | publication | `review-readiness-publish.spec.js` | successful publish, rejected-when-not-ready (2) |
| 11 | annotation assignment and submission | `annotation-workflow.spec.js` | load, progress, claim→submit, release, not-found, blank-ID (6) |
| 12 | visible error states | spread across all files + `error-and-button-states.spec.js` | every failure path asserts a visible status change, never a silent no-op |
| 13 | disabled/enabled button transitions | spread across all files + `error-and-button-states.spec.js` | fresh-load matrix, ordered unlock (2), plus inline checks throughout |
| 14 | token rejection | `session-and-tokens.spec.js` | invalid token, no token, against an auth-*required* instance (2) |
| 15 | page reload and persisted IDs | `reload-persistence.spec.js` | state is not persisted client-side; server-side resume via manual ID re-entry (2) |

35 tests total (target was 20-30 in the audit doc; exceeded because items
12/13 are cross-cutting and earned dedicated tests on top of the inline
checks already satisfying them elsewhere).

## 4. Architecture

### 4.1 Two backend instances, one config

`playwright.config.js` declares two `webServer` entries, both running
`server.py`, both against **fresh in-memory SQLite** (no fixtures on disk,
no shared state with the Python test suite):

- **:8931** -- `auth_required=False`. Used by everything except the
  token-rejection tests. `server.py` seeds one `ACTIVE` annotation project
  here before serving, via the real `POST /api/evaluations/annotation-projects`
  route (not a direct repository write -- see §4.2) -- `annotate.html` has
  no UI path to create a project, so one must already exist.
- **:8932** -- `auth_required=True`, launched via
  `POLICYPROOF_E2E_AUTH_REQUIRED=1`. Exists solely because an
  auth-*disabled* instance accepts any bearer token (or none), so rejection
  can only be demonstrated for real against an instance with auth on.

### 4.2 Why setup goes through the API, not the repository directly

`_repo(request)` (the dependency every route uses) wraps the raw storage
layer in a `TenantScopedRepository`. Resources only become visible to
subsequent requests once bound to a tenant, which happens at
lease/creation time *through that wrapper*. A direct write via
`app.state.repository` bypasses it, producing resources the API can find at
creation time but 404s on immediately after -- this was hit and fixed
during development (see the "Findings" section of `README.md`). `server.py`
therefore seeds the annotation project through `TestClient`, and
`tests/helpers.js` always drives the build lifecycle through its actual API
sequence (lease/submit/compose), never by injecting state.

### 4.3 State model

Both pages keep workflow state in an in-page `const state = {...}` /
closure -- never `localStorage`/`sessionStorage`, never a cookie. This is
why:

- every test that needs an ingested document, build, or version calls the
  relevant `tests/helpers.js` function itself; nothing can be shared across
  tests via storage.
- `reload-persistence.spec.js` can assert that a reload genuinely wipes
  in-page state (§ item 15) -- there's no persistence layer to test around.
- `page.evaluate(() => state.document)` works to read that state from
  Playwright (top-level `let`/`const` in a page's own inline `<script>` are
  visible to `page.evaluate`, even though they aren't `window` properties).

### 4.4 What the UI can't do by itself

`review.html` has no control for creating a mandatory policy test suite,
and a proposal's declarations/rules need `status: "PUBLISHED"` set
explicitly for the version to ever become publishable -- neither is
something the page's own "generate template" button produces. The
publish-path tests in `review-readiness-publish.spec.js` treat this as a
legitimate **arrange** step: satisfy both via direct API calls (the same
calls an operator would make before ever opening the review workspace),
then exercise the actual readiness/publish buttons through the browser for
**act** and **assert**.

### 4.5 The Reviewer and rationale fields are shared, not per-target

`#reviewerId` and `#reviewRationale` are single inputs above the target
list, not one pair per target -- whichever value they hold at the moment a
decision button is clicked is what's submitted for that click, for
whichever target it belongs to. `docs/local_review_workspace_tutorial.md`
calls this out explicitly for the same reason it's worth noting here: it's
easy to assume each review-target card has its own rationale field when it
doesn't. This suite never changes either field from its default (both
click every target's decision button in sequence, per §3 item 8), so it
doesn't exercise per-target-distinct rationale text -- worth knowing if a
future test needs to assert on a *specific* rationale being recorded for a
*specific* target.

## 5. Non-functional requirements

- **Determinism.** `fullyParallel: false`, `workers: 1` -- tests share
  server-side state across a run within each describe block by design
  (e.g. building on a previously-created version), so ordering within a
  file matters and parallel workers would race.
- **CI cost.** A dedicated `browser` job (`.github/workflows/ci.yml`),
  separate from `quality` and `postgres`, because it's the slowest job
  (Node setup + browser binary download + real page loads).
- **Failure artifacts.** `trace: "retain-on-failure"` and
  `screenshot: "only-on-failure"` are configured so a CI failure is
  debuggable without reproducing locally first.

## 6. Verification status

Every payload shape and status-text assertion in this suite was checked
against the actual running backend during development -- not guessed --
by constructing real requests, reading real responses, and
cross-referencing every assertion against the literal `review.html` /
`annotate.html` source. That process found and fixed five real mistakes
before they shipped, including one genuine product bug (`review.html`'s
ingest handler broke the whole workspace on first use; see `README.md` for
the full list).

`docs/local_review_workspace_tutorial.md` -- a human-facing operator
walkthrough written independently of this suite -- provided a further,
independent check: every env var, permission name, enum value, endpoint
shape, and error code it documents was cross-verified against the current
codebase while updating it (see that doc's own revision for what needed
fixing there, which was version-staleness and two precision issues, not
anything contradicting this suite). Agreement between two independently
authored artifacts checking the same surface is meaningfully stronger
evidence than either alone, though it still doesn't substitute for the one
real gap described next: an actual browser run.

What that process could **not** do: run a real Chromium instance. The
browser binary download host was outside the network allowlist of the
sandbox this suite was authored in. `npx playwright install` and
`npx playwright test --list` both succeed (dependency install and test
*collection* don't need a browser); actual execution does.

**This suite has not yet had a real run.** Run it (`npm test` after
`npx playwright install --with-deps chromium`, or via the `browser` CI job)
and treat the first execution as a debugging pass. The most likely
remaining defect class is a selector typo or a timing assumption that only
surfaces under real rendering -- not the underlying workflow logic, which
was independently verified against the live API at every step.

## 7. Future work (explicitly not in this iteration)

- A coverage/flake-rate signal for this suite once it has a real run
  history (nothing to measure yet).
- Firefox/WebKit projects, if cross-browser defects ever turn out to
  matter for these two internal-tool pages.
- Retiring the manual response-shape/JSON-shape verification process this
  spec describes, in favor of a shared TS/JSON-schema types file the
  backend and `e2e/` both import from -- would have caught the
  `Expr.literal` mistake and the `review.html` bug at author time instead
  of via manual cross-checking.
