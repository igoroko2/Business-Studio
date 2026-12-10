import { existsSync, readdirSync } from "node:fs";

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

// Synthetic data only: the Studio process runs on a throwaway data root created by
// playwright.config.ts, and the record below never leaves the isolated preview database.
const PROJECT_NAME = "E2E Mini CRM";
const WORKFLOW_NAME = "E2E aktualizacja klienta";
const CUSTOMER = { name: "Klient Syntetyczny E2E", email: "klient.e2e@example.test" };
const UPDATED_EMAIL = "klient.e2e.zmieniony@example.test";

function previewKey(): string {
  const key = process.env.BS_E2E_PREVIEW_KEY;
  if (!key) throw new Error("BS_E2E_PREVIEW_KEY is set by e2e/playwright.config.ts.");
  return key;
}

async function activePreviews(request: APIRequestContext): Promise<unknown[]> {
  const response = await request.get("/api/previews", { headers: { "X-Studio-Preview-Key": previewKey() } });
  expect(response.ok()).toBe(true);
  const body = await response.json() as unknown;
  if (Array.isArray(body)) return body;
  const previews = (body as { previews?: unknown }).previews;
  if (Array.isArray(previews)) return previews;
  throw new Error(`Unexpected /api/previews payload: ${JSON.stringify(body)}`);
}

// If an assertion fails mid-flow, still stop every worker so no preview process or
// preview database outlives the run.
test.afterEach(async ({ request }) => {
  const leftovers = await activePreviews(request) as { id?: string }[];
  for (const preview of leftovers) {
    if (preview.id) {
      await request.delete(`/api/previews/${encodeURIComponent(preview.id)}`, {
        headers: { "X-Studio-Preview-Key": previewKey() },
      });
    }
  }
});

async function expectSaved(page: Page): Promise<void> {
  await expect(page.getByRole("banner").getByRole("status").first()).toHaveText("Zapisano");
}

test("mini CRM: Builder configuration survives reopening and Live Preview runs real CRUD", async ({ page, context, request }) => {
  // The Studio data root is fresh for every run, so the project list starts empty.
  await page.goto("/");
  await page.getByRole("button", { name: "Pusty projekt" }).click();
  await page.getByLabel("Nazwa projektu").fill(PROJECT_NAME);
  await page.getByRole("button", { name: "Utwórz projekt" }).click();
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);

  await test.step("model a customer entity in the data model editor", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Dane", exact: true }).click();
    const model = page.getByRole("region", { name: "Model danych" });
    await model.getByRole("button", { name: "+ Dodaj encję" }).click();
    await model.getByLabel("Nazwa wyświetlana").fill("Klient");
    await model.getByLabel("Identyfikator SQL").fill("klient");
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const emailField = model.getByRole("group", { name: "Pole 2" });
    await emailField.getByLabel("Etykieta").fill("Email");
    await emailField.getByLabel("Identyfikator").fill("email");
    await emailField.getByLabel("Typ").selectOption({ label: "E-mail" });
  });

  await test.step("build a page with a form and a table bound to the entity", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Builder", exact: true }).click();
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    const inspector = page.getByRole("complementary", { name: "Inspektor" });

    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await expect(inspector.getByText("form_1")).toBeVisible();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Klient · klient" });

    await page.getByRole("button", { name: "Dodaj Tabela" }).click();
    await expect(inspector.getByText("table_1")).toBeVisible();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Klient · klient" });
    await expect(inspector.getByRole("status").filter({ hasText: "Wybrane: 2 z 2" })).toBeVisible();

    const canvas = page.getByRole("main", { name: "Canvas" });
    await expect(canvas.getByRole("textbox", { name: "Email" })).toBeVisible();
    await expect(canvas.getByRole("columnheader", { name: "Email" })).toBeVisible();
    await expectSaved(page);
  });

  await test.step("reopen the project and confirm the saved configuration", async () => {
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
    const canvas = page.getByRole("main", { name: "Canvas" });
    await expect(canvas.getByRole("heading", { name: "Pulpit", level: 1 })).toBeVisible();
    await expect(canvas.getByRole("textbox", { name: "Nazwa" })).toBeVisible();
    await expect(canvas.getByRole("textbox", { name: "Email" })).toBeVisible();
    await expect(canvas.getByRole("columnheader", { name: "Email" })).toBeVisible();

    await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Dane", exact: true }).click();
    const model = page.getByRole("region", { name: "Model danych" });
    await expect(model.getByLabel("Identyfikator SQL")).toHaveValue("klient");
    await expect(model.getByRole("group", { name: "Pole 2" }).getByLabel("Typ")).toHaveValue("email");
    await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Builder", exact: true }).click();
  });

  await test.step("configure and persist a manual workflow", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Workflow", exact: true }).click();
    await page.getByRole("button", { name: "+ Nowy workflow" }).click();
    const workflow = page.locator(".bs-workflow-card").last();
    await workflow.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_NAME);
    await expect(workflow.getByRole("button", { name: "Uruchom test w Live Preview" })).toBeVisible();
    await expectSaved(page);

    await page.reload();
    await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Workflow", exact: true }).click();
    const reopenedWorkflow = page.locator(".bs-workflow-card").last();
    await expect(reopenedWorkflow.getByRole("textbox", { name: "Nazwa", exact: true })).toHaveValue(WORKFLOW_NAME);
    await expect(reopenedWorkflow.getByRole("heading", { name: "Przepływ automatyzacji" })).toBeVisible();
  });

  expect(await activePreviews(request)).toHaveLength(0);
  await page.getByLabel("Klucz API Live Preview").fill(previewKey());
  await page.getByRole("button", { name: "Uruchom Live Preview" }).click();
  const openPreview = page.getByRole("link", { name: "Otwórz podgląd" });
  await expect(openPreview).toBeVisible({ timeout: 60_000 });
  const previewUrl = await openPreview.getAttribute("href");
  expect(previewUrl).toMatch(/^http:\/\/127\.0\.0\.1:\d+\/#token=/);
  const previewOrigin = new URL(previewUrl!).origin;
  expect(await activePreviews(request)).toHaveLength(1);

  await test.step("execute the configured workflow in the real Live Preview Runtime", async () => {
    const workflow = page.locator(".bs-workflow-card").last();
    const runButton = workflow.getByRole("button", { name: "Uruchom test w Live Preview" });
    await expect(runButton).toBeEnabled();
    await runButton.click();

    const history = workflow.locator("details.bs-workflow-run-history");
    await expect(history.locator("summary")).toHaveText("Historia (1)");
    await history.locator("summary").click();
    await expect(history.locator(".bs-workflow-run-status")).toHaveAttribute("data-status", "success");
    await expect(history.locator(".bs-workflow-run-metadata")).toContainText("Uruchomienie ręczne");
    const completedStep = history.locator("ol > li ul > li").first();
    await expect(completedStep).toContainText("Ustaw zmienną");
    await expect(completedStep).toContainText("result");
    await expect(completedStep).toContainText("zakończono");
  });

  await test.step("run CRUD on a synthetic record in the Live Preview Runtime", async () => {
    const runtime = await context.newPage();
    const runtimeErrors: string[] = [];
    runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
    await runtime.goto(previewUrl!);
    await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
    const main = runtime.getByRole("main");
    await expect(main.getByRole("cell", { name: "Brak rekordów." })).toBeVisible();
    await expect(main.getByRole("alert")).toHaveCount(0);

    // Create through the bound form.
    await main.getByRole("textbox", { name: "Nazwa" }).fill(CUSTOMER.name);
    await main.getByRole("textbox", { name: "Email" }).fill(CUSTOMER.email);
    await main.getByRole("button", { name: "Zapisz", exact: true }).click();
    await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();

    // Read it back from the server-backed table.
    const row = main.getByRole("row").filter({ hasText: CUSTOMER.name });
    await expect(row).toHaveCount(1);
    await expect(row.getByRole("cell", { name: CUSTOMER.email })).toBeVisible();
    await expect(main.getByRole("status").filter({ hasText: "1–1 z 1 rekordów" })).toBeVisible();

    // Update in the inline row editor.
    await row.getByRole("button", { name: /^Edytuj rekord / }).click();
    const editor = main.locator("form.bs-table-row-editor");
    await editor.getByRole("textbox", { name: "Email" }).fill(UPDATED_EMAIL);
    await editor.getByRole("button", { name: "Zapisz zmiany" }).click();
    await expect(editor).toHaveCount(0);
    await expect(main.getByRole("cell", { name: UPDATED_EMAIL })).toBeVisible();
    await expect(main.getByRole("cell", { name: CUSTOMER.email, exact: true })).toHaveCount(0);

    // A full reload proves the update was persisted by the Runtime API, not only kept in UI state.
    await runtime.reload();
    await expect(main.getByRole("cell", { name: UPDATED_EMAIL })).toBeVisible();

    // Delete with the confirmation step.
    await main.getByRole("row").filter({ hasText: CUSTOMER.name }).getByRole("button", { name: /^Usuń rekord / }).click();
    await main.getByRole("button", { name: "Potwierdź" }).click();
    await expect(main.getByRole("cell", { name: "Brak rekordów." })).toBeVisible();
    await expect(main.getByRole("row").filter({ hasText: CUSTOMER.name })).toHaveCount(0);

    expect(runtimeErrors).toEqual([]);
    await runtime.close();
  });

  await test.step("stop Live Preview and verify the worker and its data are gone", async () => {
    const previewRoot = process.env.BS_E2E_PREVIEW_ROOT!;
    expect(readdirSync(previewRoot)).toHaveLength(1);

    await page.getByRole("button", { name: "Zatrzymaj", exact: true }).click();
    await expect(page.getByRole("button", { name: "Uruchom Live Preview" })).toBeVisible();
    await expect(openPreview).toHaveCount(0);

    expect(await activePreviews(request)).toHaveLength(0);
    await expect.poll(() => existsSync(previewRoot) ? readdirSync(previewRoot).length : 0).toBe(0);
    await expect.poll(async () => {
      try {
        await request.get(`${previewOrigin}/healthz`, { timeout: 2_000 });
        return "listening";
      } catch {
        return "closed";
      }
    }).toBe("closed");
  });
});
