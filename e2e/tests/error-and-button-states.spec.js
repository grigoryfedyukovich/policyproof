const { test, expect } = require("@playwright/test");
const { ingestDocument } = require("./helpers");

test.describe("visible error states", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("loading an unknown version ID surfaces the backend's not-found error", async ({
    page,
  }) => {
    await page.fill("#versionId", "pv_does_not_exist");
    await page.click("#loadVersionButton");
    await expect(page.locator("#reviewStatus")).toHaveClass(/error/);
    await expect(page.locator("#reviewStatus")).toContainText("not found");
  });

  test("checking readiness with no version loaded surfaces the resulting 404", async ({
    page,
  }) => {
    await page.click("#readinessButton");
    await expect(page.locator("#reviewStatus")).toHaveClass(/error/);
    await expect(page.locator("#reviewStatus")).toContainText("Not Found");
  });

  test("the review section shows no targets before any version is loaded", async ({ page }) => {
    await expect(page.locator("#reviewStatus")).toHaveText("No policy version loaded.");
    await expect(page.locator(".review-target")).toHaveCount(0);
  });
});

test.describe("button state transitions across the full workflow", () => {
  test("every gated button starts disabled on a fresh page load", async ({ page }) => {
    await page.goto("/review");
    for (const id of [
      "templateButton",
      "diagnoseButton",
      "createBuildButton",
      "submitSpanButton",
      "composeButton",
      "createVersionButton",
      "publishButton",
    ]) {
      await expect(page.locator(`#${id}`)).toBeDisabled();
    }
  });

  test("buttons unlock in workflow order and never skip ahead", async ({ page }) => {
    await page.goto("/review");

    await ingestDocument(page, { text: "Entry is allowed." });
    await expect(page.locator("#createBuildButton")).toBeEnabled();
    // Nothing past build creation should be enabled yet.
    await expect(page.locator("#submitSpanButton")).toBeDisabled();
    await expect(page.locator("#composeButton")).toBeDisabled();
    await expect(page.locator("#createVersionButton")).toBeDisabled();

    await page.click("#createBuildButton");
    await expect(page.locator("#submitSpanButton")).toBeEnabled();
    await expect(page.locator("#composeButton")).toBeDisabled();
    await expect(page.locator("#createVersionButton")).toBeDisabled();
  });
});
