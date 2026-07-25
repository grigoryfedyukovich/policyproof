const { test, expect } = require("@playwright/test");
const { createComposedVersion } = require("./helpers");

test.describe("page reload and persisted IDs", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("a reload clears all in-page workflow state -- nothing is persisted client-side", async ({
    page,
  }) => {
    await createComposedVersion(page);
    await expect(page.locator("#versionId")).not.toHaveValue("");

    await page.reload();

    await expect(page.locator("#versionId")).toHaveValue("");
    await expect(page.locator("#ingestStatus")).toHaveText("No document loaded.");
    await expect(page.locator(".span")).toHaveCount(0);
    await expect(page.locator("#createBuildButton")).toBeDisabled();
    await expect(page.locator("#publishButton")).toBeDisabled();
  });

  test("re-entering a previously created version ID resumes the workflow from server state", async ({
    page,
  }) => {
    const versionId = await createComposedVersion(page);

    await page.reload();
    await page.fill("#versionId", versionId);
    await page.click("#loadVersionButton");

    await expect(page.locator("#reviewStatus")).toHaveClass(/success/);
    await expect(page.locator("#reviewStatus")).toContainText("rules loaded");
    await expect(page.locator(".review-target")).toHaveCount(2);
  });
});
