const { test, expect } = require("@playwright/test");
const { createComposedVersion } = require("./helpers");

// review.html has no UI for creating a mandatory policy test suite -- that
// gate can only be satisfied by calling the API directly, the same way an
// operator would before ever opening the review workspace. This is the one
// prerequisite the page itself cannot produce; everything else in these
// tests goes through the browser.
async function satisfyMandatoryTestSuite(request, versionId) {
  const boolTrue = {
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
  const claim = {
    claim_id: "claim_entry",
    premise: boolTrue,
    conclusion: { ...boolTrue, op: "ref", symbol_id: "is_entry_allowed", bool_value: null },
    source_text: "Entry is allowed.",
    source_spans: [],
    unsupported_fragments: [],
  };
  const suiteResponse = await request.post(
    `/api/policy-models/versions/${versionId}/test-suites`,
    {
      data: {
        name: "Mandatory entry tests",
        cases: [{ test_id: "entry_valid", claim, expected_finding: "VALID" }],
        created_by: "reviewer@example.com",
        mandatory: true,
        activate: true,
      },
    }
  );
  expect(suiteResponse.ok()).toBeTruthy();
  const suite = await suiteResponse.json();
  const runResponse = await request.post(
    `/api/policy-models/test-suites/${suite.suite_id}/runs`,
    { data: { runner: "reviewer@example.com" } }
  );
  expect(runResponse.ok()).toBeTruthy();
}

test.describe("review decisions", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("loading a version renders its review targets as pending", async ({ page }) => {
    const versionId = await createComposedVersion(page);
    await page.click("#loadVersionButton");

    await expect(page.locator("#reviewStatus")).toContainText("rules loaded");
    await expect(page.locator("#reviewStatus")).toContainText("0 approved");
    await expect(page.locator(".review-target")).toHaveCount(2); // one symbol, one rule
    await expect(page.locator(".review-target .badge").first()).toHaveText("PENDING");
  });

  test("approving every target updates the running summary", async ({ page }) => {
    await createComposedVersion(page);
    await page.click("#loadVersionButton");

    const targets = page.locator(".review-target");
    const count = await targets.count();
    for (let index = 0; index < count; index += 1) {
      await targets.nth(index).getByRole("button", { name: "APPROVE" }).click();
    }

    await expect(page.locator("#reviewStatus")).toContainText(`${count} approved · 0 pending`);
    await expect(page.locator(".review-target .badge").first()).toHaveText("APPROVE");
  });

  test("requesting changes on a target is reflected immediately", async ({ page }) => {
    await createComposedVersion(page);
    await page.click("#loadVersionButton");

    await page
      .locator(".review-target")
      .first()
      .getByRole("button", { name: "REQUEST CHANGES" })
      .click();

    await expect(page.locator("#reviewStatus")).toContainText("1 changes requested");
    await expect(page.locator(".review-target .badge").first()).toHaveText("REQUEST_CHANGES");
  });
});

test.describe("publication readiness", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("readiness fails clearly before any review decisions are recorded", async ({ page }) => {
    await createComposedVersion(page);
    await page.click("#loadVersionButton");

    await expect(page.locator("#publishButton")).toBeDisabled();
    await page.click("#readinessButton");

    await expect(page.locator("#reviewStatus")).toHaveClass(/error/);
    await expect(page.locator("#readinessMetrics")).toContainText("NO");
    const blockingCount = await page
      .locator("#readinessMetrics .metric")
      .last()
      .locator("strong")
      .textContent();
    expect(Number(blockingCount)).toBeGreaterThan(0);
    await expect(page.locator("#publishButton")).toBeDisabled();
  });

  test("readiness passes once decisions and the mandatory suite are satisfied", async ({
    page,
    request,
  }) => {
    const versionId = await createComposedVersion(page);
    await satisfyMandatoryTestSuite(request, versionId);
    await page.click("#loadVersionButton");

    const targets = page.locator(".review-target");
    const count = await targets.count();
    for (let index = 0; index < count; index += 1) {
      await targets.nth(index).getByRole("button", { name: "APPROVE" }).click();
    }

    await page.click("#readinessButton");

    await expect(page.locator("#reviewStatus")).toHaveClass(/success/);
    await expect(page.locator("#reviewStatus")).toContainText("All strict publication gates pass");
    await expect(page.locator("#readinessMetrics")).toContainText("YES");
    await expect(page.locator("#publishButton")).toBeEnabled();
  });
});

test.describe("publication", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("publishing a ready version succeeds and locks the publish button", async ({
    page,
    request,
  }) => {
    const versionId = await createComposedVersion(page);
    await satisfyMandatoryTestSuite(request, versionId);
    await page.click("#loadVersionButton");

    const targets = page.locator(".review-target");
    const count = await targets.count();
    for (let index = 0; index < count; index += 1) {
      await targets.nth(index).getByRole("button", { name: "APPROVE" }).click();
    }
    await page.click("#readinessButton");
    await expect(page.locator("#publishButton")).toBeEnabled();

    await page.click("#publishButton");

    await expect(page.locator("#reviewStatus")).toHaveClass(/success/);
    await expect(page.locator("#reviewStatus")).toContainText(`Published immutable version ${versionId}`);
    await expect(page.locator("#publishButton")).toBeDisabled();
  });

  test("publishing before the gates pass is rejected with a visible error", async ({ page }) => {
    await createComposedVersion(page);
    await page.click("#loadVersionButton");
    // publishButton is disabled by the UI, but the route itself must also
    // reject the underlying request -- exercise it directly via the page's
    // own fetch wrapper rather than relying solely on the disabled attribute.
    const result = await page.evaluate(async (id) => {
      const response = await fetch(`/api/policy-models/versions/${id}/publish`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          actor: "reviewer@example.com",
          require_review_decisions: true,
          require_tests: true,
        }),
      });
      return response.status;
    }, await page.inputValue("#versionId"));
    expect(result).toBe(422);
  });
});
