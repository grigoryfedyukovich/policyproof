# PolicyProof end-to-end suite

See `SPEC.md` for what this suite covers, why it's built the way it is, and
its current verification status. This file covers how to run it.

Playwright tests for `backend/app/web/review.html` and `backend/app/web/annotate.html`
-- the only two pages served by the backend, and the subject of Phase 5 in
`docs/checkpoint_0.11.5_migration_notes.md`'s coverage plan (there was
previously no automated browser coverage at all).

## Running locally

```bash
cd e2e
npm install
npx playwright install --with-deps chromium   # downloads browser binaries
npm test
```

`playwright.config.js` starts two backend instances automatically (via
`webServer`) before the suite runs and tears them down after:

- **port 8931** -- `auth_required=False`, in-memory SQLite, seeded with one
  `ACTIVE` annotation project (`annotate.html` has no UI for creating a
  project, so `server.py` creates one via the real API before serving).
  Almost every test runs against this instance.
- **port 8932** -- `auth_required=True`, used only by the token-rejection
  tests in `session-and-tokens.spec.js`. Auth-disabled mode accepts any (or
  no) bearer token, so that path can only be exercised for real against an
  instance with auth actually turned on.

If a server is already running on the relevant port, set `CI=1` or edit
`reuseExistingServer` in `playwright.config.js`.

`POLICYPROOF_PYTHON` can point at a specific interpreter (e.g. a venv) if
`python3` on `PATH` isn't the right one.

## Structure

- `server.py` -- launches the app for both instances above; see its
  module docstring.
- `tests/helpers.js` -- shared setup (ingest a document, accept its one
  span, compose, create a version). Reused by the build/compose/version,
  review/readiness/publish, and reload-persistence specs.
- `tests/*.spec.js` -- one file per workflow area.

## A note on how these were built

Every payload shape and status-text assertion here was checked against the
actual running server (not guessed) -- constructing `PolicyUnitEnvelope`s,
`Claim`s, and reading real response bodies via direct HTTP calls, then
cross-referencing every assertion against the literal page source. That
process caught several real issues along the way:

- **A genuine bug in `review.html`**: the ingest handler treated
  `POST /api/documents/structured`'s response as flat
  (`body.document_id`, `body.spans`), but the response is wrapped
  (`body.document.document_id`, `body.document.spans`). In a browser this
  threw inside `renderSpans()` on the very first step, and because it's all
  one `try` block, none of the downstream buttons (`templateButton`,
  `diagnoseButton`, `createBuildButton`) ever got enabled -- the whole
  workspace was unusable from a fresh session. Fixed in `review.html`
  alongside adding this suite.
- Span jobs and annotation projects only become visible through the *real*
  API route (not a raw repository call), because `_repo(request)` wraps
  storage in a `TenantScopedRepository` that binds resources on
  lease/creation -- `server.py`'s seeding goes through `TestClient` for
  exactly this reason, and `helpers.js`'s span-submission flow always goes
  through the actual build lifecycle rather than writing state directly.
- `review.html` cannot reach a successful publish through its own UI alone
  -- there's no UI for creating a mandatory policy test suite, and a
  proposal's declarations/rules need `status: "PUBLISHED"` set explicitly
  (not something the page's own template generator does). The
  publish-path tests in `review-readiness-publish.spec.js` set both up via
  direct API calls in an explicit "arrange" step, then exercise the actual
  readiness/publish buttons through the browser.

## Known limitation

Playwright's browser binaries could not be downloaded in the environment
these tests were authored in (the download host is outside that sandbox's
network allowlist), so **the suite has been verified for structure and API
correctness (via `playwright test --list` and direct HTTP calls matching
every assertion) but has never actually been run against a real browser.**
Treat the first real run as a debugging pass: selector typos or timing
assumptions that only surface under real rendering are the most likely
remaining issues, not the underlying workflow logic.
