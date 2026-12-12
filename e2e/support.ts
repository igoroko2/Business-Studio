import { execFileSync } from "node:child_process";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";

import { expect, type APIRequestContext, type Page } from "@playwright/test";

// Shared Builder steps for the headless E2E suite. Every step goes through the real
// Builder UI; nothing here writes to the Studio or Runtime APIs directly. The deployment
// simulation helpers at the end only sign a test license and toggle a test-only marker file.

export function previewKey(): string {
  const key = process.env.BS_E2E_PREVIEW_KEY;
  if (!key) throw new Error("BS_E2E_PREVIEW_KEY is set by e2e/playwright.config.ts.");
  return key;
}

export function deploymentKey(): string {
  const key = process.env.BS_E2E_DEPLOYMENT_KEY;
  if (!key) throw new Error("BS_E2E_DEPLOYMENT_KEY is set by e2e/playwright.config.ts.");
  return key;
}

export async function activePreviews(request: APIRequestContext): Promise<{ id?: string }[]> {
  const response = await request.get("/api/previews", { headers: { "X-Studio-Preview-Key": previewKey() } });
  expect(response.ok()).toBe(true);
  const body = await response.json() as unknown;
  if (Array.isArray(body)) return body as { id?: string }[];
  const previews = (body as { previews?: unknown }).previews;
  if (Array.isArray(previews)) return previews as { id?: string }[];
  throw new Error(`Unexpected /api/previews payload: ${JSON.stringify(body)}`);
}

// Used from test.afterEach: if an assertion fails mid-flow, still stop every worker so no
// preview process or preview database outlives the run.
export async function stopLeftoverPreviews(request: APIRequestContext): Promise<void> {
  for (const preview of await activePreviews(request)) {
    if (preview.id) {
      await request.delete(`/api/previews/${encodeURIComponent(preview.id)}`, {
        headers: { "X-Studio-Preview-Key": previewKey() },
      });
    }
  }
}

export async function expectSaved(page: Page): Promise<void> {
  await expect(page.getByRole("banner").getByRole("status").first()).toHaveText("Zapisano");
}

export async function openTool(page: Page, name: "Builder" | "Dane" | "Workflow" | "Połączenia" | "Uprawnienia" | "Motyw" | "Wydania"): Promise<void> {
  await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name, exact: true }).click();
}

export function connectionsKey(): string {
  const key = process.env.BS_E2E_CONNECTIONS_KEY;
  if (!key) throw new Error("BS_E2E_CONNECTIONS_KEY is set by e2e/playwright.config.ts.");
  return key;
}

// The Studio data root is shared by the run: on an empty root the start screen offers
// "Pusty projekt"; once a project exists the Builder reopens it and offers "+ Projekt".
export async function createBlankProject(page: Page, name: string): Promise<void> {
  await page.goto("/");
  const blank = page.getByRole("button", { name: "Pusty projekt" });
  const another = page.getByRole("button", { name: "Utwórz nowy projekt" });
  await expect(blank.or(another)).toBeVisible();
  await (await blank.isVisible() ? blank : another).click();
  await page.getByLabel("Nazwa projektu").fill(name);
  await page.getByRole("button", { name: "Utwórz projekt" }).click();
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(name);
}

export async function addCustomerEntity(page: Page): Promise<void> {
  await openTool(page, "Dane");
  const model = page.getByRole("region", { name: "Model danych" });
  await model.getByRole("button", { name: "+ Dodaj encję" }).click();
  await model.getByLabel("Nazwa wyświetlana").fill("Klient");
  await model.getByLabel("Identyfikator SQL").fill("klient");
  await model.getByRole("button", { name: "+ Dodaj pole" }).click();
  const emailField = model.getByRole("group", { name: "Pole 2" });
  await emailField.getByLabel("Etykieta").fill("Email");
  await emailField.getByLabel("Identyfikator").fill("email");
  await emailField.getByLabel("Typ").selectOption({ label: "E-mail" });
}

export async function addCustomerFormAndTable(page: Page): Promise<void> {
  await openTool(page, "Builder");
  await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
  const inspector = page.getByRole("complementary", { name: "Inspektor" });

  await page.getByRole("button", { name: "Dodaj Formularz" }).click();
  await expect(inspector.getByText("form_1")).toBeVisible();
  await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Klient · klient" });

  await page.getByRole("button", { name: "Dodaj Tabela" }).click();
  await expect(inspector.getByText("table_1")).toBeVisible();
  await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Klient · klient" });
  await expect(inspector.getByRole("status").filter({ hasText: "Wybrane: 2 z 2" })).toBeVisible();
}

// Starts Live Preview from the Builder toolbar and returns the preview URL (token in the
// fragment, as the Builder hands it to the user).
export async function startLivePreview(page: Page): Promise<string> {
  await page.getByLabel("Klucz API Live Preview").fill(previewKey());
  await page.getByRole("button", { name: "Uruchom Live Preview" }).click();
  const openPreview = page.getByRole("link", { name: "Otwórz podgląd" });
  await expect(openPreview).toBeVisible({ timeout: 60_000 });
  const previewUrl = await openPreview.getAttribute("href");
  expect(previewUrl).toMatch(/^http:\/\/127\.0\.0\.1:\d+\/#token=/);
  return previewUrl!;
}

// Signs a license for the simulated Deployment Manager with this run's test key (see
// e2e/playwright.config.ts). The key exists only in the run's temporary directory.
export function simulationLicense(appId: string, installationId: string): string {
  const keys = process.env.BS_E2E_SIMULATION_KEYS;
  if (!keys) throw new Error("BS_E2E_SIMULATION_KEYS is set by e2e/playwright.config.ts.");
  const repositoryRoot = path.resolve(__dirname, "..");
  const python = process.env.BS_E2E_PYTHON ?? (process.platform === "win32" ? "python" : "python3");
  return execFileSync(
    python,
    ["-m", "tools.deploy_simulation", "license", keys, "--app-id", appId, "--installation-id", installationId],
    { cwd: repositoryRoot, env: { ...process.env, PYTHONPATH: path.join(repositoryRoot, "backend") }, encoding: "utf-8" },
  ).trim();
}

// Toggles the simulated health check failure of the run's Deployment Manager.
export function setSimulatedHealth(healthy: boolean): void {
  const dataRoot = process.env.BS_E2E_DATA_ROOT;
  if (!dataRoot) throw new Error("BS_E2E_DATA_ROOT is set by e2e/playwright.config.ts.");
  const marker = path.join(dataRoot, "simulation", "unhealthy");
  if (healthy) {
    rmSync(marker, { force: true });
  } else {
    mkdirSync(path.dirname(marker), { recursive: true });
    writeFileSync(marker, "e2e\n");
  }
}
