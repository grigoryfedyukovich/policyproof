const { test, expect } = require("@playwright/test");
const { ingestDocument, validProposalJson } = require("./helpers");

test.describe("document ingestion", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("normalizing a document renders its spans and enables downstream buttons", async ({
    page,
  }) => {
    // Buttons start disabled until a document exists.
    await expect(page.locator("#templateButton")).toBeDisabled();
    await expect(page.locator("#diagnoseButton")).toBeDisabled();
    await expect(page.locator("#createBuildButton")).toBeDisabled();

    const document = await ingestDocument(page, { text: "Entry is allowed." });

    await expect(page.locator("#ingestStatus")).toContainText(document.document_id);
    await expect(page.locator("#ingestStatus")).toContainText("1 stable spans");
    await expect(page.locator(".span")).toHaveCount(1);
    await expect(page.locator(".span code").first()).toHaveText(document.spans[0].span_id);

    await expect(page.locator("#templateButton")).toBeEnabled();
    await expect(page.locator("#diagnoseButton")).toBeEnabled();
    await expect(page.locator("#createBuildButton")).toBeEnabled();
  });

  test("a two-paragraph document normalizes into two spans", async ({ page }) => {
    await ingestDocument(page, {
      text: "General admission is $50.\n\nSeniors older than 65 receive a 40% discount.",
    });
    await expect(page.locator(".span")).toHaveCount(2);
  });

  test("ingesting blank source text succeeds with zero spans, not an error", async ({ page }) => {
    // There's no client- or server-side rejection of empty text -- it's a
    // valid document with nothing to normalize. Confirms the page doesn't
    // mistakenly treat this as a failure.
    await page.fill("#sourceText", "");
    await page.click("#ingestButton");
    await expect(page.locator("#ingestStatus")).toHaveClass(/success/);
    await expect(page.locator("#ingestStatus")).toContainText("0 stable spans");
    await expect(page.locator(".span")).toHaveCount(0);
  });
});

test.describe("proposal diagnostics", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
    await ingestDocument(page, { text: "Entry is allowed." });
  });

  test("the generated template is a blocking ambiguity, not yet accepted", async ({ page }) => {
    // ingestDocument's ingest handler already calls makeTemplate() once;
    // re-click to also cover the template button's own click handler.
    await page.click("#templateButton");
    const templateText = await page.inputValue("#proposalText");
    expect(JSON.parse(templateText).ambiguities).toHaveLength(1);

    await page.click("#diagnoseButton");
    await expect(page.locator("#diagnoseStatus")).toHaveClass(/error/);
    await expect(page.locator("#diagnoseStatus")).toContainText("Not accepted");
    await expect(page.locator(".diagnostic")).toHaveCount(1);
  });

  test("a valid, fully-specified proposal is accepted with no diagnostics", async ({ page }) => {
    const document = await page.evaluate(() => state.document);
    await page.fill("#proposalText", validProposalJson(document));
    await page.click("#diagnoseButton");
    await expect(page.locator("#diagnoseStatus")).toHaveClass(/success/);
    await expect(page.locator("#diagnoseStatus")).toContainText("Accepted");
    await expect(page.locator("#diagnostics")).toContainText("No diagnostics.");
  });

  test("malformed JSON in the proposal box surfaces a visible schema error", async ({ page }) => {
    await page.fill("#proposalText", "not valid json at all");
    await page.click("#diagnoseButton");
    await expect(page.locator("#diagnoseStatus")).toHaveClass(/error/);
    await expect(page.locator(".diagnostic")).toHaveCount(1);
    await expect(page.locator(".diagnostic")).toContainText("SCHEMA_VALIDATION");
  });
});
