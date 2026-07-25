const fs = require("fs");
const path = require("path");
const { test, expect } = require("@playwright/test");

// server.py seeds one ACTIVE annotation project before startup (annotate.html
// has no UI for creating one) and writes its ID here.
function seededProjectId() {
  const seedPath = path.join(__dirname, "..", ".seed.json");
  const seed = JSON.parse(fs.readFileSync(seedPath, "utf-8"));
  return seed.annotation_project_id;
}

test.describe("annotation workflow", () => {
  let projectId;

  test.beforeAll(() => {
    projectId = seededProjectId();
  });

  test.beforeEach(async ({ page }) => {
    await page.goto("/annotate");
  });

  test("loading a project shows its name and progress metrics", async ({ page }) => {
    await page.fill("#project", projectId);
    await page.click("#load");

    await expect(page.locator("#status")).toContainText("Loaded e2e-annotation-project");
    await expect(page.locator("#projectMeta")).toContainText(projectId);
    await expect(page.locator(".metric")).toHaveCount(6);
  });

  test("refreshing progress updates the metric counts", async ({ page }) => {
    await page.fill("#project", projectId);
    await page.click("#load");
    await page.click("#progress");
    await expect(page.locator("#status")).toContainText("Progress refreshed.");
  });

  test("loading with a blank project ID surfaces a visible error", async ({ page }) => {
    await page.click("#load");
    await expect(page.locator("#status")).toContainText("Enter a project ID.");
  });

  test("claiming, then submitting, an annotation closes the assignment", async ({ page }) => {
    await page.fill("#project", projectId);
    await page.click("#load");

    await expect(page.locator("#submit")).toBeDisabled();
    await expect(page.locator("#release")).toBeDisabled();

    await page.click("#claim");

    await expect(page.locator("#status")).toContainText("Claimed assignment");
    await expect(page.locator("#caseMeta")).not.toHaveText("No assignment loaded.");
    await expect(page.locator("#query")).not.toHaveText("Claim a case to begin.");
    await expect(page.locator("#submit")).toBeEnabled();
    await expect(page.locator("#release")).toBeEnabled();

    await page.selectOption("#disposition", "ACCEPT");
    await page.fill("#findings", "VALID");
    await page.fill("#rationale", "Matches the cited policy text.");
    await page.click("#submit");

    await expect(page.locator("#status")).toContainText(
      "Annotation submitted and assignment closed."
    );
    await expect(page.locator("#submit")).toBeDisabled();
    await expect(page.locator("#release")).toBeDisabled();
  });

  test("releasing a claimed assignment re-disables the action buttons", async ({ page }) => {
    await page.fill("#project", projectId);
    await page.click("#load");
    await page.click("#claim");
    await expect(page.locator("#release")).toBeEnabled();

    await page.click("#release");

    await expect(page.locator("#status")).toContainText("Assignment released.");
    await expect(page.locator("#submit")).toBeDisabled();
    await expect(page.locator("#release")).toBeDisabled();
  });

  test("an unknown project ID surfaces the backend's not-found error", async ({ page }) => {
    await page.fill("#project", "aproject_does_not_exist");
    await page.click("#load");
    await expect(page.locator("#status")).toContainText("not found");
  });
});
