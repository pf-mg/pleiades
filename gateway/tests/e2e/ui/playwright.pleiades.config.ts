import { defineConfig, devices } from "@playwright/test";
import * as path from "path";

export default defineConfig({
  testDir: "./pleiades",
  testMatch: "*.spec.ts",
  retries: 0,
  workers: 1,
  timeout: 90 * 1000,
  outputDir: path.join(process.env.E2E_UI_ARTIFACT_DIR || ".", "pleiades", "test-results"),
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.PLEIADES_E2E_PANEL_URL,
    ignoreHTTPSErrors: true,
    trace: "off",
    screenshot: "off",
    video: "off",
  },
});
