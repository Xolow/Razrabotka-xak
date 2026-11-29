import { defineConfig } from "@playwright/test";

const baseURL = process.env.PRICING_TEST_BASE_URL;
if (!baseURL) {
  throw new Error("Set PRICING_TEST_BASE_URL to an instance with a dedicated test database");
}

export default defineConfig({
  testDir: ".",
  outputDir: "../../test-results",
  timeout: 60_000,
  workers: 1,
  reporter: "list",
  use: {
    baseURL,
    browserName: "chromium",
    timezoneId: "Europe/Moscow",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
  },
});
