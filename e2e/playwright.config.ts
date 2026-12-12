import { execFileSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { defineConfig, devices } from "@playwright/test";

// The runner loads this file first; workers inherit the variables set here, so every
// process shares one throwaway Studio data root for the whole run.
if (!process.env.BS_E2E_ROOT) {
  process.env.BS_E2E_ROOT = mkdtempSync(path.join(tmpdir(), "bs-e2e-"));
}
const root = process.env.BS_E2E_ROOT;
const port = Number(process.env.BS_E2E_PORT ?? 8765);
const repositoryRoot = path.resolve(__dirname, "..");
const python = process.env.BS_E2E_PYTHON ?? (process.platform === "win32" ? "python" : "python3");
// Synthetic, per-run key for the local Studio process only; never a real credential.
process.env.BS_E2E_PREVIEW_KEY ??= `e2e-${Date.now()}-${Math.random().toString(36).slice(2)}-preview-key`;
// Same for the Deployment Manager (releases only: the E2E never deploys). The manager
// requires at least 32 characters.
process.env.BS_E2E_DEPLOYMENT_KEY ??= `e2e-${Date.now()}-${Math.random().toString(36).slice(2)}-deployment-key`;
process.env.BS_E2E_CONNECTIONS_KEY ??= `e2e-${Date.now()}-${Math.random().toString(36).slice(2)}-connections-key`;
process.env.BS_E2E_CONNECTIONS_FERNET_KEY ??= `${randomBytes(32).toString("base64url").padEnd(44, "=")}`;
process.env.BS_E2E_PREVIEW_ROOT = path.join(root, "previews");
process.env.BS_E2E_DATA_ROOT = path.join(root, "data");
// Deployments run in the Deployment Manager simulation (no Docker, loopback only). The
// license check stays real: a per-run Ed25519 test key signs licenses, and only this
// run's Studio trusts it.
process.env.BS_E2E_SIMULATION_KEYS = path.join(root, "sim-keys");
if (!existsSync(process.env.BS_E2E_SIMULATION_KEYS)) {
  execFileSync(python, ["-m", "tools.deploy_simulation", "init", process.env.BS_E2E_SIMULATION_KEYS], {
    cwd: repositoryRoot,
    env: { ...process.env, PYTHONPATH: path.join(repositoryRoot, "backend") },
    stdio: "ignore",
  });
}
process.env.BS_E2E_BASE_URL = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: Boolean(process.env.CI),
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never", outputFolder: path.join(repositoryRoot, "playwright-report") }]] : "list",
  outputDir: path.join(repositoryRoot, "test-results", "e2e"),
  globalTeardown: "./global-teardown.ts",
  use: {
    baseURL: process.env.BS_E2E_BASE_URL,
    headless: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1600, height: 1000 },
        launchOptions: process.env.BS_E2E_CHROMIUM_EXECUTABLE
          ? { executablePath: process.env.BS_E2E_CHROMIUM_EXECUTABLE }
          : {},
      },
    },
  ],
  webServer: {
    // studio_app = studio.app.create_app() plus one synthetic module manifest for E2E only.
    command: `${python} -m uvicorn studio_app:app --app-dir "${path.join(repositoryRoot, "e2e", "fixtures")}" --host 127.0.0.1 --port ${port}`,
    cwd: path.join(repositoryRoot, "backend"),
    url: `${process.env.BS_E2E_BASE_URL}/healthz`,
    reuseExistingServer: false,
    timeout: 60_000,
    stdout: "ignore",
    stderr: "pipe",
    env: {
      BUSINESS_STUDIO_DATA_ROOT: process.env.BS_E2E_DATA_ROOT,
      BUSINESS_STUDIO_PREVIEW_KEY: process.env.BS_E2E_PREVIEW_KEY,
      BUSINESS_STUDIO_PREVIEW_ROOT: process.env.BS_E2E_PREVIEW_ROOT,
      BUSINESS_STUDIO_PREVIEW_BIND_HOST: "127.0.0.1",
      BUSINESS_STUDIO_DEPLOYMENT_KEY: process.env.BS_E2E_DEPLOYMENT_KEY,
      BUSINESS_STUDIO_CONNECTIONS_ACCESS_KEY: process.env.BS_E2E_CONNECTIONS_KEY,
      BUSINESS_STUDIO_CONNECTIONS_FERNET_KEYS: process.env.BS_E2E_CONNECTIONS_FERNET_KEY,
      BUSINESS_STUDIO_DEPLOY_SIMULATION: "1",
      BUSINESS_STUDIO_LICENSE_TRUST_STORE: path.join(process.env.BS_E2E_SIMULATION_KEYS, "trust-store.json"),
    },
  },
});
