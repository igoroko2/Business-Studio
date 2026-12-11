import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import { createBlankProject, expectSaved } from "./support";

// Stage 9 (#231): configure a module in the Builder. The module is a synthetic test manifest
// (e2e/fixtures/modules/e2e-configurable.json, served only by the E2E Studio app) with a
// required text, a boolean and a bounded integer setting. The test checks the saved
// Blueprint revision through the read-only project API: typed values after install, the
// same values after reopening, rejected invalid values that leave the revision unchanged,
// and no settings leaking into another project. Synthetic projects only.
const PROJECT_A = "E2E konfiguracja modułu A";
const PROJECT_B = "E2E konfiguracja modułu B";
const MODULE_ID = "e2e.configurable";
const MODULE_NAME = "Moduł testowy E2E z konfiguracją";

interface SavedProject {
  revision: number;
  modules: { id: string; configuration: Record<string, unknown> }[];
}

async function savedProject(request: APIRequestContext, name: string): Promise<SavedProject> {
  const list = await request.get("/api/projects?limit=500");
  expect(list.ok()).toBe(true);
  const projects = (await list.json() as { projects: { id: string; name: string }[] }).projects
    .filter((project) => project.name === name);
  expect(projects).toHaveLength(1);
  const detail = await request.get(`/api/projects/${encodeURIComponent(projects[0]!.id)}`);
  expect(detail.ok()).toBe(true);
  const body = await detail.json() as { project: { revision: number }; blueprint: { modules?: SavedProject["modules"] } };
  return { revision: body.project.revision, modules: body.blueprint.modules ?? [] };
}

async function openModules(page: Page): Promise<Locator> {
  await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Moduły", exact: true }).click();
  const card = page.locator("article.bs-module-card").filter({ has: page.getByRole("heading", { name: MODULE_NAME, exact: true }) });
  await expect(card).toHaveCount(1);
  return card;
}

async function switchProject(page: Page, name: string): Promise<void> {
  await page.getByRole("combobox", { name: "Projekt" }).selectOption({ label: name });
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(name);
}

test("module configuration: typed values are saved, survive reopening, reject invalid input and stay in their project", async ({ page, request }) => {
  test.setTimeout(120_000);
  await createBlankProject(page, PROJECT_A);
  await expectSaved(page);

  await test.step("installing without the required setting is refused and saves nothing", async () => {
    const before = await savedProject(request, PROJECT_A);
    const card = await openModules(page);
    await card.getByRole("button", { name: "Sprawdź plan" }).click();
    const settings = card.getByRole("group", { name: `Konfiguracja · ${MODULE_NAME}` });
    await expect(settings.getByLabel("Dni przed terminem")).toHaveValue("3");
    await card.getByRole("button", { name: "Dodaj moduł do projektu" }).click();
    await expect(card.getByRole("alert")).toContainText("Uzupełnij wymagane ustawienie: Nazwa działu.");
    expect(await savedProject(request, PROJECT_A)).toEqual(before);
  });

  await test.step("install with valid settings: the revision stores typed values", async () => {
    const before = await savedProject(request, PROJECT_A);
    const card = await openModules(page);
    const settings = card.getByRole("group", { name: `Konfiguracja · ${MODULE_NAME}` });
    await settings.getByLabel("Nazwa działu").fill("Dział serwisu (syntetyczny)");
    await settings.getByLabel("Wysyłaj przypomnienia").selectOption("true");
    await settings.getByLabel("Dni przed terminem").fill("7");
    await card.getByRole("button", { name: "Dodaj moduł do projektu" }).click();
    await expect(card.getByRole("status").filter({ hasText: "Runtime: moduł aktywny" })).toBeVisible();
    await expectSaved(page);
    const after = await savedProject(request, PROJECT_A);
    expect(after.revision).toBeGreaterThan(before.revision);
    const pin = after.modules.find((module) => module.id === MODULE_ID);
    expect(pin?.configuration).toEqual({
      company_label: "Dział serwisu (syntetyczny)",
      send_reminders: true,
      reminder_days: 7,
    });
  });

  await test.step("after reopening, the settings form shows the saved values", async () => {
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_A);
    const card = await openModules(page);
    await card.getByRole("button", { name: "Konfiguruj moduł" }).click();
    const settings = card.locator('[aria-label="Konfiguracja przypiętego modułu"]')
      .getByRole("group", { name: `Konfiguracja · ${MODULE_NAME}` });
    await expect(settings.getByLabel("Nazwa działu")).toHaveValue("Dział serwisu (syntetyczny)");
    await expect(settings.getByLabel("Wysyłaj przypomnienia")).toHaveValue("true");
    await expect(settings.getByLabel("Dni przed terminem")).toHaveValue("7");
  });

  await test.step("invalid values are rejected and leave the saved revision unchanged", async () => {
    const before = await savedProject(request, PROJECT_A);
    const card = await openModules(page);
    const settings = card.locator('[aria-label="Konfiguracja przypiętego modułu"]')
      .getByRole("group", { name: `Konfiguracja · ${MODULE_NAME}` });
    const save = card.getByRole("button", { name: "Zapisz konfigurację" });
    const alert = card.getByRole("alert");

    await settings.getByLabel("Dni przed terminem").fill("2.5");
    await save.click();
    await expect(alert).toContainText("musi być liczbą całkowitą");

    // Above the manifest's maximum of 30: only the server knows the bound and refuses it.
    await settings.getByLabel("Dni przed terminem").fill("45");
    await save.click();
    await expect(alert).toBeVisible();
    await expect(alert).not.toContainText("musi być liczbą całkowitą");

    await settings.getByLabel("Dni przed terminem").fill("7");
    await settings.getByLabel("Nazwa działu").fill("");
    await save.click();
    await expect(alert).toContainText("Uzupełnij wymagane ustawienie: Nazwa działu.");

    expect(await savedProject(request, PROJECT_A)).toEqual(before);
  });

  await test.step("a valid change is saved as a new revision", async () => {
    const before = await savedProject(request, PROJECT_A);
    const card = await openModules(page);
    const settings = card.locator('[aria-label="Konfiguracja przypiętego modułu"]')
      .getByRole("group", { name: `Konfiguracja · ${MODULE_NAME}` });
    await settings.getByLabel("Nazwa działu").fill("Dział montażu (syntetyczny)");
    await settings.getByLabel("Dni przed terminem").fill("30");
    await card.getByRole("button", { name: "Zapisz konfigurację" }).click();
    await expect(card.getByRole("status").filter({ hasText: "Konfigurację zapisano jako nową rewizję szkicu." })).toBeVisible();
    const after = await savedProject(request, PROJECT_A);
    expect(after.revision).toBeGreaterThan(before.revision);
    expect(after.modules.find((module) => module.id === MODULE_ID)?.configuration).toEqual({
      company_label: "Dział montażu (syntetyczny)",
      send_reminders: true,
      reminder_days: 30,
    });
  });

  await test.step("another project does not see or receive the settings", async () => {
    await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
    await page.getByRole("dialog", { name: "Nowy projekt" }).getByLabel("Nazwa projektu").fill(PROJECT_B);
    await page.getByRole("dialog", { name: "Nowy projekt" }).getByRole("button", { name: "Utwórz projekt" }).click();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_B);
    const card = await openModules(page);
    await expect(card.getByRole("button", { name: "Konfiguruj moduł" })).toHaveCount(0);
    await card.getByRole("button", { name: "Sprawdź plan" }).click();
    const settings = card.getByRole("group", { name: `Konfiguracja · ${MODULE_NAME}` });
    await expect(settings.getByLabel("Nazwa działu")).toHaveValue("");
    await expect(settings.getByLabel("Wysyłaj przypomnienia")).toHaveValue("false");
    await expect(settings.getByLabel("Dni przed terminem")).toHaveValue("3");
    expect((await savedProject(request, PROJECT_B)).modules).toEqual([]);

    await switchProject(page, PROJECT_A);
    const cardA = await openModules(page);
    await cardA.getByRole("button", { name: "Konfiguruj moduł" }).click();
    const settingsA = cardA.locator('[aria-label="Konfiguracja przypiętego modułu"]')
      .getByRole("group", { name: `Konfiguracja · ${MODULE_NAME}` });
    await expect(settingsA.getByLabel("Nazwa działu")).toHaveValue("Dział montażu (syntetyczny)");
    await expect(settingsA.getByLabel("Dni przed terminem")).toHaveValue("30");
    expect((await savedProject(request, PROJECT_A)).modules.find((module) => module.id === MODULE_ID)?.configuration)
      .toMatchObject({ company_label: "Dział montażu (syntetyczny)", reminder_days: 30 });
  });
});
