// Shared setup helpers for review.html and annotate.html specs.
//
// review.html keeps all workflow state (`state.document`, `state.build`,
// `state.version`, `state.review`) in an in-page `const state = {...}`, not
// on `window`. Top-level `let`/`const` bindings from a page's own inline
// <script> are still visible to `page.evaluate()`, since it runs in the same
// main-world execution context -- so `page.evaluate(() => state.document)`
// works even though `window.state` does not.

const { expect } = require("@playwright/test");

// A single short sentence normalizes to exactly one span, which keeps the
// build -> submit-span -> compose flow to a single submitSpanButton click.
const SINGLE_SPAN_TEXT = "Entry is allowed.";

async function ingestDocument(
  page,
  { sourceName = "sample-policy.txt", text = SINGLE_SPAN_TEXT, actor = "reviewer@example.com" } = {}
) {
  await page.fill("#sourceName", sourceName);
  await page.fill("#sourceText", text);
  await page.fill("#actor", actor);
  await page.click("#ingestButton");
  await expect(page.locator("#ingestStatus")).toHaveClass(/success/);
  return page.evaluate(() => state.document);
}

// Builds the exact PolicyUnitEnvelope JSON shape the backend expects for a
// single-span, single-rule proposal that is immediately publishable (the
// declaration/rule are marked PUBLISHED, matching what a real proposal
// author -- human or LLM -- would need to supply; review.html's own
// "Generate source-bound template" button intentionally produces a
// blocking-ambiguity template instead, since real proposal content isn't
// something the page can synthesize on its own).
function validProposalJson(document) {
  const span = document.spans[0];
  const provenance = [{ span_id: span.span_id, start: 0, end: span.text.length }];
  const boolExpr = {
    op: "bool",
    symbol_id: null,
    bool_value: true,
    int_value: null,
    real_value: null,
    enum_id: null,
    enum_member: null,
    arg: null,
    args: [],
    left: null,
    right: null,
    antecedent: null,
    consequent: null,
  };
  const refExpr = { ...boolExpr, op: "ref", symbol_id: "is_entry_allowed", bool_value: null };
  return JSON.stringify(
    {
      schema_version: "0.2",
      proposal_id: "proposal_e2e",
      proposer_id: "manual-review",
      document_id: document.document_id,
      span_ids: [span.span_id],
      base_module_id: null,
      base_policy_semantic_hash: null,
      declarations: [
        {
          kind: "symbol",
          symbol_id: "is_entry_allowed",
          name: "is_entry_allowed",
          sort: { kind: "Bool", enum_id: null },
          description: "Whether entry is allowed",
          bounds: null,
          aliases: [],
          provenance,
          status: "PUBLISHED",
        },
      ],
      rules: [
        {
          rule_id: "rule_entry",
          name: "Entry",
          guard: boolExpr,
          exceptions: [],
          assertion: refExpr,
          provenance,
          review_status: "PUBLISHED",
          author: "reviewer@example.com",
        },
      ],
      ambiguities: [],
      unsupported_fragments: [],
    },
    null,
    2
  );
}

// Ingests a single-span document, creates a build, and submits an accepted
// proposal for its one span job -- leaving the build READY_TO_COMPOSE.
async function createAcceptedBuild(page) {
  const document = await ingestDocument(page);
  await page.click("#createBuildButton");
  await expect(page.locator("#buildStatus")).toContainText("PENDING");

  await page.fill("#proposalText", validProposalJson(document));
  await page.click("#submitSpanButton");
  await expect(page.locator("#buildStatus")).toContainText("READY_TO_COMPOSE");

  return page.evaluate(() => state.build);
}

// Carries a build through compose and version creation, returning the new
// version ID as it appears in the #versionId field.
async function createComposedVersion(page) {
  await createAcceptedBuild(page);
  await page.click("#composeButton");
  await expect(page.locator("#buildStatus")).toContainText("COMPOSED");

  await page.click("#createVersionButton");
  await expect(page.locator("#reviewStatus")).toContainText("Draft");
  return page.inputValue("#versionId");
}

module.exports = {
  SINGLE_SPAN_TEXT,
  ingestDocument,
  validProposalJson,
  createAcceptedBuild,
  createComposedVersion,
};
