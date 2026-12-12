import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import { createBlankProject, expectSaved, openTool, startLivePreview, stopLeftoverPreviews } from "./support";

// Stage 9 (#255): CRM 1.4.0 settings with a measurable effect on the generated Blueprint:
// the dashboard heading and the currency and number format of the pipeline-value KPI.
// The test upgrades CRM 1.3.0 with a customer field, configures the module, reopens the
// project, checks isolation from a second project and the real effect in Live Preview.
// The saved revision is read through the read-only project API. Synthetic data only.
const PROJECT_A = "E2E konfiguracja CRM A";
const PROJECT_B = "E2E konfiguracja CRM B";
const SERVICE_TITLE = "Pulpit serwisu (syntetyczny)";
const COMPANY = "Serwis Testowy sp. z o.o.";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

interface DashboardState {
  revision: number;
  pin?: { version: string; configuration: Record<string, unknown> };
  title?: unknown;
  pipeline?: Record<string, unknown>;
  companyFields: string[];
}

type Node = { id: string; props?: Record<string, unknown>; children?: Node[] };

function findNode(node: Node, id: string): Node | undefined {
  if (node.id === id) return node;
  for (const child of node.children ?? []) {
    const found = findNode(child, id);
    if (found) return found;
  }
  return undefined;
}

async function savedState(request: APIRequestContext, name: string): Promise<DashboardState> {
  const list = await request.get("/api/projects?limit=500");
  expect(list.ok()).toBe(true);
  const projects = (await list.json() as { projects: { id: string; name: string }[] }).projects
    .filter((project) => project.name === name);
  expect(projects).toHaveLength(1);
  const detail = await request.get(`/api/projects/${encodeURIComponent(projects[0]!.id)}`);
  expect(detail.ok()).toBe(true);
  const body = await detail.json() as {
    project: { revision: number };
    blueprint: {
      modules?: { id: string; version: string; configuration: Record<string, unknown> }[];
      pages: { id: string; root: Node }[];
      entities: { name: string; fields: { name: string }[] }[];
    };
  };
  const dashboard = body.blueprint.pages.find((item) => item.id === "crm_dashboard");
  return {
    revision: body.project.revision,
    pin: body.blueprint.modules?.find((module) => module.id === "business.crm"),
    title: dashboard?.root.props?.title,
    pipeline: dashboard ? findNode(dashboard.root, "crm_stat_pipeline_value")?.props : undefined,
    companyFields: body.blueprint.entities.find((entity) => entity.name === "crm_company")?.fields.map((field) => field.name) ?? [],
  };
}

async function crmCard(page: Page, version: string): Promise<Locator> {
  await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Moduły", exact: true }).click();
  const card = page.locator("article.bs-module-card")
    .filter({ has: page.getByRole("heading", { name: "CRM", exact: true }) })
    .filter({ has: page.locator(".bs-module-version", { hasText: `v${version}` }) });
  await expect(card).toHaveCount(1);
  return card;
}

async function openSettings(card: Locator): Promise<Locator> {
  await card.getByRole("button", { name: "Konfiguruj moduł" }).click();
  return card.locator('[aria-label="Konfiguracja przypiętego modułu"]').getByRole("group", { name: "Konfiguracja · CRM" });
}

test("CRM configuration: settings change the dashboard, survive reopening and upgrades, and stay in their project", async ({ page, context, request }) => {
  test.setTimeout(180_000);
  await createBlankProject(page, PROJECT_A);
  await expectSaved(page);

  await test.step("install CRM 1.3.0 and add a customer field to companies", async () => {
    const card = await crmCard(page, "1.3.0");
    await card.getByRole("button", { name: "Sprawdź plan" }).click();
    await card.getByRole("button", { name: "Dodaj moduł do projektu" }).click();
    await expect(card.getByRole("status").filter({ hasText: "Runtime: moduł aktywny" })).toBeVisible();
    await expectSaved(page);

    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.locator(".bs-data-entities").getByRole("button", { name: /^Firma\s*crm_company$/ }).click();
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const field = model.getByRole("group", { name: /^Pole \d+$/ }).last();
    await field.getByLabel("Etykieta").fill("Segment klienta");
    await field.getByLabel("Identyfikator").fill("customer_segment");
    await expect.poll(async () => (await savedState(request, PROJECT_A)).companyFields).toContain("customer_segment");
    await expectSaved(page);
  });

  await test.step("upgrade to 1.4.0: settings get their defaults and the customer field stays", async () => {
    const card = await crmCard(page, "1.4.0");
    await card.getByRole("button", { name: "Aktualizuj z 1.3.0" }).click();
    const plan = card.locator('[aria-label="Plan aktualizacji modułu"]');
    await expect(plan).toContainText("Plan aktualizacji · 1.3.0 → 1.4.0");
    await plan.getByRole("checkbox", { name: "Przejrzałem zakres i zatwierdzam aktualizację szkicu." }).check();
    await plan.getByRole("button", { name: "Zastosuj aktualizację" }).click();
    await expect.poll(async () => (await savedState(request, PROJECT_A)).pin?.version).toBe("1.4.0");
    await expectSaved(page);
    const state = await savedState(request, PROJECT_A);
    expect(state.companyFields).toContain("customer_segment");
    expect(state.title).toBe("Pulpit CRM");
    expect(state.pipeline).toMatchObject({ number_format: "currency", currency_code: "PLN", number_locale: "pl-PL" });
  });

  await test.step("an empty required heading is refused and creates no revision", async () => {
    const before = await savedState(request, PROJECT_A);
    const card = await crmCard(page, "1.4.0");
    const settings = await openSettings(card);
    await expect(settings.getByLabel("Nagłówek pulpitu CRM")).toHaveValue("Pulpit CRM");
    await settings.getByLabel("Nagłówek pulpitu CRM").fill("");
    await card.getByRole("button", { name: "Zapisz konfigurację" }).click();
    await expect(card.getByRole("alert")).toContainText("Uzupełnij wymagane ustawienie: Nagłówek pulpitu CRM.");
    expect(await savedState(request, PROJECT_A)).toEqual(before);
  });

  await test.step("valid settings materialise on the dashboard as a new revision", async () => {
    const before = await savedState(request, PROJECT_A);
    const card = await crmCard(page, "1.4.0");
    const settings = card.locator('[aria-label="Konfiguracja przypiętego modułu"]').getByRole("group", { name: "Konfiguracja · CRM" });
    await settings.getByLabel("Nagłówek pulpitu CRM").fill(SERVICE_TITLE);
    await settings.getByLabel("Waluta wartości szans").selectOption("EUR");
    await settings.getByLabel("Format liczb na pulpicie").selectOption("en-GB");
    await card.getByRole("button", { name: "Zapisz konfigurację" }).click();
    await expect(card.getByRole("status").filter({ hasText: "Konfigurację zapisano jako nową rewizję szkicu." })).toBeVisible();
    const after = await savedState(request, PROJECT_A);
    expect(after.revision).toBeGreaterThan(before.revision);
    expect(after.pin?.configuration).toEqual({ dashboard_title: SERVICE_TITLE, pipeline_currency: "EUR", number_locale: "en-GB" });
    expect(after.title).toBe(SERVICE_TITLE);
    expect(after.pipeline).toMatchObject({ number_format: "currency", currency_code: "EUR", number_locale: "en-GB" });
    expect(after.companyFields).toContain("customer_segment");
  });

  await test.step("reopening the project shows the saved settings", async () => {
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_A);
    const settings = await openSettings(await crmCard(page, "1.4.0"));
    await expect(settings.getByLabel("Nagłówek pulpitu CRM")).toHaveValue(SERVICE_TITLE);
    await expect(settings.getByLabel("Waluta wartości szans")).toHaveValue("EUR");
    await expect(settings.getByLabel("Format liczb na pulpicie")).toHaveValue("en-GB");
  });

  await test.step("a second project gets its own CRM with the defaults", async () => {
    await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
    const dialog = page.getByRole("dialog", { name: "Nowy projekt" });
    await dialog.getByLabel("Nazwa projektu").fill(PROJECT_B);
    await dialog.getByRole("button", { name: "Utwórz projekt" }).click();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_B);
    const card = await crmCard(page, "1.4.0");
    await expect(card.getByRole("button", { name: "Konfiguruj moduł" })).toHaveCount(0);
    await card.getByRole("button", { name: "Sprawdź plan" }).click();
    const settings = card.getByRole("group", { name: "Konfiguracja · CRM" });
    await expect(settings.getByLabel("Nagłówek pulpitu CRM")).toHaveValue("Pulpit CRM");
    await expect(settings.getByLabel("Waluta wartości szans")).toHaveValue("PLN");
    await card.getByRole("button", { name: "Dodaj moduł do projektu" }).click();
    await expect(card.getByRole("status").filter({ hasText: "Runtime: moduł aktywny" })).toBeVisible();
    await expectSaved(page);
    const b = await savedState(request, PROJECT_B);
    expect(b.title).toBe("Pulpit CRM");
    expect(b.pipeline).toMatchObject({ currency_code: "PLN", number_locale: "pl-PL" });
    expect(b.companyFields).not.toContain("customer_segment");

    await page.getByRole("combobox", { name: "Projekt" }).selectOption({ label: PROJECT_A });
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_A);
    expect((await savedState(request, PROJECT_A)).pin?.configuration).toMatchObject({ pipeline_currency: "EUR" });
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const nav = runtime.getByRole("navigation", { name: "Nawigacja aplikacji" });
  const main = runtime.getByRole("main");

  await test.step("Live Preview shows the configured heading and the pipeline value in EUR (en-GB)", async () => {
    await nav.getByRole("button", { name: "Firmy", exact: true }).click();
    await main.getByRole("textbox", { name: "Nazwa firmy" }).fill(COMPANY);
    await main.getByRole("button", { name: "Dodaj firmę", exact: true }).click();
    await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();

    await nav.getByRole("button", { name: "Szanse sprzedaży", exact: true }).click();
    await main.getByRole("textbox", { name: "Nazwa szansy" }).fill("Przegląd instalacji");
    await main.getByRole("combobox", { name: "Firma" }).selectOption({ label: COMPANY });
    await main.getByRole("spinbutton", { name: "Wartość" }).fill("1234.5");
    await main.getByRole("spinbutton", { name: "Prawdopodobieństwo (%)" }).fill("50");
    await main.getByRole("button", { name: "Dodaj szansę", exact: true }).click();
    await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();

    await nav.getByRole("button", { name: "Pulpit CRM", exact: true }).click();
    await expect(main.getByRole("heading", { name: SERVICE_TITLE, level: 1 })).toBeVisible();
    const pipeline = main.locator(".bs-node.bs-stat").filter({ hasText: "Łączna wartość szans" });
    await expect(pipeline.locator(".bs-stat-value")).toHaveText("1,234.50 EUR");
  });

  expect(runtimeErrors).toEqual([]);
});
