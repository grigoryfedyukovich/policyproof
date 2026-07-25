const { test, expect } = require("@playwright/test");
const { ingestDocument, validProposalJson, createAcceptedBuild } = require("./helpers");

test.describe("build creation", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("creates one span job per source span, starting PENDING", async ({ page }) => {
    await ingestDocument(page, { text: "Entry is allowed." });

    await expect(page.locator("#composeButton")).toBeDisabled();
    await expect(page.locator("#createVersionButton")).toBeDisabled();

    await page.click("#createBuildButton");

    await expect(page.locator("#buildStatus")).toContainText("PENDING");
    await expect(page.locator("#jobs .job")).toHaveCount(1);
    await expect(page.locator("#jobs .job strong")).toHaveText("PENDING");
    // submitSpanButton is enabled once a build with a pending job exists.
    await expect(page.locator("#submitSpanButton")).toBeEnabled();
    // compose/version stay disabled until the build is actually ready.
    await expect(page.locator("#composeButton")).toBeDisabled();
    await expect(page.locator("#createVersionButton")).toBeDisabled();
  });
});

test.describe("span submission", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("submitting a valid proposal accepts the span and unlocks compose", async ({ page }) => {
    const document = await ingestDocument(page, { text: "Entry is allowed." });
    await page.click("#createBuildButton");

    await page.fill("#proposalText", validProposalJson(document));
    await page.click("#submitSpanButton");

    await expect(page.locator("#buildStatus")).toContainText("READY_TO_COMPOSE");
    await expect(page.locator("#jobs .job strong")).toHaveText("ACCEPTED");
    await expect(page.locator("#composeButton")).toBeEnabled();
    // The one job is already accepted, so there's nothing left to submit.
    await expect(page.locator("#submitSpanButton")).toBeDisabled();
  });

  test("submitting unparseable output marks the job for repair, visibly", async ({ page }) => {
    await ingestDocument(page, { text: "Entry is allowed." });
    await page.click("#createBuildButton");

    await page.fill("#proposalText", "not valid json");
    await page.click("#submitSpanButton");

    await expect(page.locator("#buildStatus")).toHaveClass(/error/);
    await expect(page.locator("#buildStatus")).toContainText("REVIEW_REQUIRED");
    await expect(page.locator("#jobs .job strong")).toHaveText("REPAIR_REQUIRED");
    await expect(page.locator("#composeButton")).toBeDisabled();
    // createVersionButton stays disabled: build.status is REVIEW_REQUIRED.
    await expect(page.locator("#createVersionButton")).toBeDisabled();
  });
});

test.describe("composition", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("composing a fully-accepted build produces composition evidence", async ({ page }) => {
    await createAcceptedBuild(page);
    await page.click("#composeButton");

    await expect(page.locator("#buildStatus")).toHaveClass(/success/);
    await expect(page.locator("#buildStatus")).toContainText("COMPOSED");
    await expect(page.locator("#compositionEvidence")).not.toHaveText("No composition yet.");
    const evidence = JSON.parse(await page.locator("#compositionEvidence").textContent());
    expect(evidence).toHaveProperty("applied_merges");
    expect(evidence).toHaveProperty("symbol_candidates");
    expect(evidence).toHaveProperty("conflicts");
    await expect(page.locator("#createVersionButton")).toBeEnabled();
  });
});

test.describe("version creation", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("creating a version from a composed build fills the version ID field", async ({
    page,
  }) => {
    await createAcceptedBuild(page);
    await page.click("#composeButton");
    await page.click("#createVersionButton");

    const versionId = await page.inputValue("#versionId");
    expect(versionId).toMatch(/^pv_/);
    await expect(page.locator("#reviewStatus")).toHaveClass(/success/);
    await expect(page.locator("#reviewStatus")).toContainText(versionId);
    await expect(page.locator("#reviewStatus")).toContainText("Load it to review");
  });
});
