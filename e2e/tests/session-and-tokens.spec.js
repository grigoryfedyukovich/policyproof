const { test, expect } = require("@playwright/test");

test.describe("session check", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/review");
  });

  test("starts unchecked", async ({ page }) => {
    await expect(page.locator("#sessionStatus")).toHaveText("Session not checked.");
  });

  test("local (auth-disabled) session check succeeds without a token", async ({ page }) => {
    await page.click("#sessionButton");
    await expect(page.locator("#sessionStatus")).toHaveClass(/success/);
    await expect(page.locator("#sessionStatus")).toContainText("development-user");
    await expect(page.locator("#sessionStatus")).toContainText("tenant default");
    await expect(page.locator("#sessionStatus")).toContainText("ADMIN");
  });
});

test.describe("token rejection (auth-required instance)", () => {
  const AUTH_BASE_URL = "http://127.0.0.1:8932";

  test("an invalid bearer token is rejected with a visible error", async ({ page }) => {
    await page.goto(`${AUTH_BASE_URL}/review`);
    await page.fill("#accessToken", "garbage-not-a-real-token");
    await page.click("#sessionButton");
    await expect(page.locator("#sessionStatus")).toHaveClass(/error/);
    await expect(page.locator("#sessionStatus")).not.toContainText("development-user");
  });

  test("no token at all is also rejected once auth is required", async ({ page }) => {
    await page.goto(`${AUTH_BASE_URL}/review`);
    await page.click("#sessionButton");
    await expect(page.locator("#sessionStatus")).toHaveClass(/error/);
  });
});
