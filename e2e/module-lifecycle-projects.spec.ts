import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Stage 9: add the CRM module to a project, switch it off for Runtime and back on, and make
// sure nothing of one project's module state or open plans leaks into another project when
// switching between them. Synthetic projects only; Live Preview uses an isolated database.
const PROJECT_A = "E2E moduły projekt A";
const PROJECT_B = "E2E moduły projekt B";
const CRM_VERSION = "v1.3.0";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

async function openModules(page: Page): Promise<Locator> {
  await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Moduły", exact: true }).click();
  const card = page.locator("article.bs-module-card").filter({ has: page.locator(".bs-module-version", { hasText: CRM_VERSION }) })
    .filter({ has: page.getByRole("heading", { name: "CRM", exact: true }) });
  await expect(card).toHaveCount(1);
  return card;
}

// Creates a project from the open Builder without reloading the page, so in-memory panel
// state from the previous project would still be there if it leaked.
async function createProjectInPlace(page: Page, name: string): Promise<void> {
  await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
  await page.getByRole("dialog", { name: "Nowy projekt" }).getByLabel("Nazwa projektu").fill(name);
  await page.getByRole("dialog", { name: "Nowy projekt" }).getByRole("button", { name: "Utwórz projekt" }).click();
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(name);
}

async function createBlankPlanInB(page: Page): Promise<void> {
  const card = page.locator("article.bs-module-card").filter({ has: page.locator(".bs-module-version", { hasText: CRM_VERSION }) })
    .filter({ has: page.getByRole("heading", { name: "CRM", exact: true }) });
  await card.getByRole("button", { name: "Sprawdź plan" }).click();
  await expect(card.getByText("Zakres instalacji")).toBeVisible();
}

async function switchProject(page: Page, name: string): Promise<void> {
  await page.getByRole("combobox", { name: "Projekt" }).selectOption({ label: name });
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(name);
}

test("modules: add, switch off and on, and keep module state per project when switching projects", async ({ page, context }) => {
  test.setTimeout(180_000);
  await createBlankProject(page, PROJECT_A);

  await test.step("add the CRM module to project A", async () => {
    const card = await openModules(page);
    await card.getByRole("button", { name: "Sprawdź plan" }).click();
    await expect(card.getByText("Zakres instalacji")).toBeVisible();
    await card.getByRole("button", { name: "Dodaj moduł do projektu" }).click();
    await expect(card.getByRole("status").filter({ hasText: "Runtime: moduł aktywny" })).toBeVisible();
    await expectSaved(page);
    await openTool(page, "Dane");
    await expect(page.getByRole("region", { name: "Model danych" }).locator(".bs-data-entities li")).not.toHaveCount(0);
  });

  await test.step("switch the module off in the draft; its data definitions stay", async () => {
    const card = await openModules(page);
    await card.getByRole("button", { name: "Wyłącz moduł" }).click();
    const plan = card.locator('[aria-label="Plan zmiany stanu modułu"]');
    await expect(plan).toContainText("Plan wyłączenia");
    const confirm = plan.getByRole("checkbox", { name: /zatwierdzam zmianę stanu modułu/ });
    if (await confirm.count()) await confirm.check();
    await plan.getByRole("button", { name: "Zastosuj zmianę w szkicu" }).click();
    await expect(card.getByRole("status").filter({ hasText: "Runtime: moduł wyłączony" })).toBeVisible();
    await expect(card.getByRole("button", { name: "Włącz moduł" })).toBeVisible();
    await expectSaved(page);
  });

  await test.step("Live Preview of project A hides the switched-off CRM pages", async () => {
    await openTool(page, "Builder");
    // A page of the project itself proves the menu has loaded before checking what is missing.
    await page.getByRole("button", { name: "+ Nowa strona" }).click();
    await page.getByLabel("Nazwa strony").fill("Start");
    await page.getByRole("button", { name: "Dodaj stronę" }).click();
    await expectSaved(page);
    const previewUrl = await startLivePreview(page);
    const runtime = await context.newPage();
    await runtime.goto(previewUrl);
    await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
    const nav = runtime.getByRole("navigation", { name: "Nawigacja aplikacji" });
    await expect(nav.getByRole("button", { name: "Start", exact: true })).toBeVisible();
    await expect(nav.getByRole("button", { name: "Firmy", exact: true })).toHaveCount(0);
    await runtime.close();
    await page.getByRole("button", { name: "Zatrzymaj", exact: true }).click();
    await expect(page.getByRole("button", { name: "Uruchom Live Preview" })).toBeVisible();
  });

  await test.step("open a plan in project A, then create project B: B starts without the module or A's plan", async () => {
    const card = await openModules(page);
    await card.getByRole("button", { name: "Włącz moduł" }).click();
    await expect(card.locator('[aria-label="Plan zmiany stanu modułu"]')).toBeVisible();

    await createProjectInPlace(page, PROJECT_B);
    // Still on the Moduły tool: the panel must show project B, not A's open plan.
    const cardB = page.locator("article.bs-module-card").filter({ has: page.locator(".bs-module-version", { hasText: CRM_VERSION }) })
      .filter({ has: page.getByRole("heading", { name: "CRM", exact: true }) });
    await expect(cardB.locator('[aria-label="Plan zmiany stanu modułu"]')).toHaveCount(0);
    await expect(cardB.getByRole("button", { name: "Sprawdź plan" })).toBeVisible();
    await expect(cardB.getByRole("button", { name: /^(Włącz|Wyłącz) moduł$/ })).toHaveCount(0);
    await expect(cardB.getByText(/Runtime: moduł/)).toHaveCount(0);
    await openTool(page, "Dane");
    await expect(page.getByRole("region", { name: "Model danych" }).getByText("Dodaj pierwszą encję, np. Klient lub Zamówienie.")).toBeVisible();
  });

  await test.step("switch back to project A: its module is still off and B's state does not leak", async () => {
    await openModules(page);
    await createBlankPlanInB(page);
    await switchProject(page, PROJECT_A);
    const card = page.locator("article.bs-module-card").filter({ has: page.locator(".bs-module-version", { hasText: CRM_VERSION }) })
      .filter({ has: page.getByRole("heading", { name: "CRM", exact: true }) });
    await expect(card.getByRole("status").filter({ hasText: "Runtime: moduł wyłączony" })).toBeVisible();
    // B's open install plan must not follow us into project A.
    await expect(card.getByText("Zakres instalacji")).toHaveCount(0);
    await expect(card.locator('[aria-label="Plan zmiany stanu modułu"]')).toHaveCount(0);

    await test.step("switch the module back on", async () => {
      await card.getByRole("button", { name: "Włącz moduł" }).click();
      const plan = card.locator('[aria-label="Plan zmiany stanu modułu"]');
      await expect(plan).toContainText("Plan włączenia");
      const confirm = plan.getByRole("checkbox", { name: /zatwierdzam zmianę stanu modułu/ });
      if (await confirm.count()) await confirm.check();
      await plan.getByRole("button", { name: "Zastosuj zmianę w szkicu" }).click();
      await expect(card.getByRole("status").filter({ hasText: "Runtime: moduł aktywny" })).toBeVisible();
      await expectSaved(page);
    });
  });

  await test.step("project B is still untouched after A's change", async () => {
    await switchProject(page, PROJECT_B);
    const cardB = await openModules(page);
    await expect(cardB.getByRole("button", { name: "Sprawdź plan" })).toBeVisible();
    await expect(cardB.getByText(/Runtime: moduł/)).toHaveCount(0);
  });

  await test.step("after a reload project A keeps the module on and its CRM pages run in Live Preview", async () => {
    await switchProject(page, PROJECT_A);
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_A);
    const card = await openModules(page);
    await expect(card.getByRole("status").filter({ hasText: "Runtime: moduł aktywny" })).toBeVisible();
    await openTool(page, "Builder");
    const previewUrl = await startLivePreview(page);
    const runtime = await context.newPage();
    await runtime.goto(previewUrl);
    const nav = runtime.getByRole("navigation", { name: "Nawigacja aplikacji" });
    await expect(nav.getByRole("button", { name: "Start", exact: true })).toBeVisible();
    await expect(nav.getByRole("button", { name: "Firmy", exact: true })).toBeVisible();
    await runtime.close();
  });
});
