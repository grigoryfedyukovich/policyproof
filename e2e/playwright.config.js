// @ts-check
const { defineConfig, devices } = require("@playwright/test");

const PORT = 8931;
const BASE_URL = `http://127.0.0.1:${PORT}`;
const AUTH_PORT = 8932;

module.exports = defineConfig({
  testDir: "./tests",
  fullyParallel: false, // each test drives shared in-memory server state
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["junit", { outputFile: "results.xml" }]] : "list",
  use: {
    baseURL: BASE_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: [
    {
      command: `${process.env.POLICYPROOF_PYTHON || "python3"} server.py`,
      url: `${BASE_URL}/api/session`,
      reuseExistingServer: !process.env.CI,
      timeout: 30_000,
      stdout: "pipe",
      stderr: "pipe",
    },
    {
      command: `${process.env.POLICYPROOF_PYTHON || "python3"} server.py`,
      url: `http://127.0.0.1:${AUTH_PORT}/review`,
      env: { POLICYPROOF_E2E_AUTH_REQUIRED: "1", POLICYPROOF_E2E_PORT: String(AUTH_PORT) },
      reuseExistingServer: !process.env.CI,
      timeout: 30_000,
      stdout: "pipe",
      stderr: "pipe",
    },
  ],
});
