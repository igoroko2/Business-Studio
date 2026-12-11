import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import { createBlankProject, expectSaved, openTool } from "./support";

// Stage 9 (#243): upgrade a module in the Builder and keep the project's own changes.
// Synthetic manifests served only by the E2E Studio app (e2e/fixtures/modules):
// - e2e.upgradable 1.0.0 -> 1.1.0 adds a field and a page (an additive upgrade);
// - e2e.upgrade-conflict 1.0.0 -> 1.1.0 narrows a setting's range, so a project with a
//   value outside it must be refused without a change.
// The saved revision is read through the read-only project API. Synthetic projects only.
const PROJECT = "E2E aktualizacja modułu";
const UPGRADABLE = "Moduł testowy E2E z aktualizacją";
const CONFLICT = "Moduł testowy E2E z niezgodną aktualizacją";

interface SavedProject {
  revision: number;
  modules: { id: string; version: string; configuration: Record<string, unknown> }[];
  entities: { name: string; fields: { name: string; label: string }[] }[];
  pages: { id: string; title: string }[];
}

async function savedProject(request: APIRequestContext): Promise<SavedProject> {
  const list = await request.get("/api/projects?limit=500");
  expect(list.ok()).toBe(true);
  const matches = (await list.json() as { projects: { id: string; name: string }[] }).projects.filter((item) => item.name === PROJECT);
  expect(matches).toHaveLength(1);
  const detail = await request.get(`/api/projects/${encodeURIComponent(matches[0]!.id)}`);
  expect(detail.ok()).toBe(true);
  const body = await detail.json() as { project: { revision: number }; blueprint: Omit<SavedProject, "revision"> };
  return { revision: body.project.revision, ...body.blueprint, modules: body.blueprint.modules ?? [] };
}

async function moduleCard(page: Page, name: string, version: string): Promise<Locator> {
  await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Moduły", exact: true }).click();
  const card = page.locator("article.bs-module-card")
    .filter({ has: page.getByRole("heading", { name, exact: true }) })
    .filter({ has: page.locator(".bs-module-version", { hasText: `v${version}` }) });
  await expect(card).toHaveCount(1);
  return card;
}

async function install(page: Page, name: string, settings: Record<string, string> = {}): Promise<void> {
  const card = await moduleCard(page, name, "1.0.0");
  await card.getByRole("button", { name: "Sprawdź plan" }).click();
  for (const [label, value] of Object.entries(settings)) await card.getByLabel(label).fill(value);
  await card.getByRole("button", { name: "Dodaj moduł do projektu" }).click();
  await expect(card.getByRole("status").filter({ hasText: "Runtime: moduł aktywny" })).toBeVisible();
  await expectSaved(page);
}

test("module upgrade: an additive upgrade keeps project changes, and an incompatible one changes nothing", async ({ page, request }) => {
  test.setTimeout(150_000);
  await createBlankProject(page, PROJECT);
  await expectSaved(page);

  await test.step("install version 1.0.0 of both test modules", async () => {
    await install(page, UPGRADABLE);
    await install(page, CONFLICT, { "Limit notatek": "80" });
    const saved = await savedProject(request);
    expect(saved.modules.map((module) => `${module.id}@${module.version}`).sort())
      .toEqual(["e2e.upgradable@1.0.0", "e2e.upgrade-conflict@1.0.0"]);
    expect(saved.modules.find((module) => module.id === "e2e.upgrade-conflict")?.configuration).toEqual({ max_notes: 80 });
  });

  await test.step("customise the module: a field label and the page title", async () => {
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.locator(".bs-data-entities").getByRole("button", { name: /^Zgłoszenie E2E\s*e2e_ticket$/ }).click();
    await model.getByRole("group", { name: "Pole 1" }).getByLabel("Etykieta").fill("Temat zgłoszenia");
    await expectSaved(page);

    await openTool(page, "Builder");
    await page.getByRole("button", { name: /^Zgłoszenia E2E/ }).first().click();
    await page.getByLabel("Nazwa w menu").fill("Moje zgłoszenia");
    await page.getByRole("button", { name: "Zapisz ustawienia" }).click();
    await expect.poll(async () => (await savedProject(request)).pages.find((item) => item.id === "e2e_tickets")?.title)
      .toBe("Moje zgłoszenia");
    await expect.poll(async () => (await savedProject(request)).entities
      .find((entity) => entity.name === "e2e_ticket")?.fields.find((field) => field.name === "title")?.label)
      .toBe("Temat zgłoszenia");
    await expectSaved(page);
  });

  await test.step("the incompatible upgrade is refused and the revision stays the same", async () => {
    const before = await savedProject(request);
    const card = await moduleCard(page, CONFLICT, "1.1.0");
    await card.getByRole("button", { name: "Aktualizuj z 1.0.0" }).click();
    await expect(card.getByRole("alert")).toContainText("Konfiguracja przypiętego modułu nie jest zgodna z wersją docelową");
    await expect(card.locator('[aria-label="Plan aktualizacji modułu"]')).toHaveCount(0);
    expect(await savedProject(request)).toEqual(before);
  });

  await test.step("the upgrade plan lists the additions and the kept customisations", async () => {
    const before = await savedProject(request);
    const card = await moduleCard(page, UPGRADABLE, "1.1.0");
    await card.getByRole("button", { name: "Aktualizuj z 1.0.0" }).click();
    const plan = card.locator('[aria-label="Plan aktualizacji modułu"]');
    await expect(plan).toContainText("Plan aktualizacji · 1.0.0 → 1.1.0");
    await expect(plan).toContainText("e2e_ticket_board");
    await expect(plan).toContainText("priority");
    const kept = plan.getByLabel("Zachowane dostosowania klienta");
    await expect(kept).toContainText("Strona e2e_tickets");
    await expect(kept).toContainText("etykiety pól: title");
    // Nothing is saved until the scope is confirmed explicitly.
    await expect(plan.getByRole("button", { name: "Zastosuj aktualizację" })).toBeDisabled();
    expect(await savedProject(request)).toEqual(before);

    await plan.getByRole("checkbox", { name: "Przejrzałem zakres i zatwierdzam aktualizację szkicu." }).check();
    await plan.getByRole("button", { name: "Zastosuj aktualizację" }).click();
    await expect(card.getByRole("status").last()).toBeVisible();
    await expect.poll(async () => (await savedProject(request)).modules.find((module) => module.id === "e2e.upgradable")?.version)
      .toBe("1.1.0");
    await expectSaved(page);
  });

  const expectUpgradedState = async () => {
    const saved = await savedProject(request);
    expect(saved.modules.map((module) => `${module.id}@${module.version}`).sort())
      .toEqual(["e2e.upgradable@1.1.0", "e2e.upgrade-conflict@1.0.0"]);
    const ticket = saved.entities.find((entity) => entity.name === "e2e_ticket");
    expect(ticket?.fields.map((field) => field.name)).toEqual(["title", "status", "priority"]);
    expect(ticket?.fields.find((field) => field.name === "title")?.label).toBe("Temat zgłoszenia");
    expect(saved.pages.find((item) => item.id === "e2e_tickets")?.title).toBe("Moje zgłoszenia");
    expect(saved.pages.map((item) => item.id)).toContain("e2e_ticket_board");
    expect(saved.modules.find((module) => module.id === "e2e.upgrade-conflict")?.configuration).toEqual({ max_notes: 80 });
  };

  await test.step("the saved revision has the new field and page, and keeps the customisations", expectUpgradedState);

  await test.step("after reopening the project the upgrade and the customisations are still there", async () => {
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT);
    await expectUpgradedState();
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.locator(".bs-data-entities").getByRole("button", { name: /^Zgłoszenie E2E\s*e2e_ticket$/ }).click();
    await expect(model.getByRole("group", { name: "Pole 1" }).getByLabel("Etykieta")).toHaveValue("Temat zgłoszenia");
    await expect(model.getByRole("group", { name: "Pole 3" }).getByLabel("Identyfikator")).toHaveValue("priority");
    const card = await moduleCard(page, UPGRADABLE, "1.1.0");
    await expect(card.getByRole("button", { name: /^Aktualizuj z / })).toHaveCount(0);
  });
});
