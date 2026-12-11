import { readFileSync } from "node:fs";

import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Synthetic data only: orders exist only in the isolated Live Preview database.
// Expected sums of Kwota: all 165, paid ("Tak") 140, unpaid ("Nie") 25.
const PROJECT_NAME = "E2E filtr Tak/Nie";
const ENTITY_OPTION = "Zamówienie · zamowienie";
const FILTER_LABEL = "Filtr opłaconych";
const KPI_LABEL = "Wartość zamówień";
const REPORT_TITLE = "Zamówienia wg numeru";
const ORDERS = [
  { name: "Z-1", amount: "100", paid: true },
  { name: "Z-2", amount: "40", paid: true },
  { name: "Z-3", amount: "25", paid: false },
];

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

async function selectComponent(page: Page, name: RegExp): Promise<Locator> {
  await page.getByRole("list", { name: "Warstwy strony" }).getByRole("button", { name }).click();
  return page.getByRole("complementary", { name: "Inspektor" });
}

async function bindEntity(inspector: Locator): Promise<void> {
  await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
  await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });
}

test("global filter: a yes/no field narrows a KPI, a report and its CSV export", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);

  await test.step("model orders with an amount and a paid flag", async () => {
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.getByRole("button", { name: "+ Dodaj encję" }).click();
    await model.getByLabel("Nazwa wyświetlana").fill("Zamówienie");
    await model.getByLabel("Identyfikator SQL").fill("zamowienie");
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const amount = model.getByRole("group", { name: "Pole 2" });
    await amount.getByLabel("Etykieta").fill("Kwota");
    await amount.getByLabel("Identyfikator").fill("kwota");
    await amount.getByLabel("Typ").selectOption({ label: "Liczba dziesiętna" });
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const paid = model.getByRole("group", { name: "Pole 3" });
    await paid.getByLabel("Etykieta").fill("Opłacone");
    await paid.getByLabel("Identyfikator").fill("oplacone");
    await paid.getByLabel("Typ").selectOption({ label: "Tak/Nie" });
  });

  await test.step("build a form, a yes/no filter, a KPI and a report without code", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();

    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await bindEntity(await selectComponent(page, /^Formularz\b/));

    await page.getByRole("button", { name: "Dodaj Filtr wyboru" }).click();
    let inspector = await selectComponent(page, /^Filtr wyboru\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Pole wyboru", exact: true }).selectOption("oplacone");
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByLabel("Etykieta", { exact: true }).fill(FILTER_LABEL);

    await page.getByRole("button", { name: "Dodaj Wskaźnik" }).click();
    inspector = await selectComponent(page, /^Wskaźnik\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Agregat", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    const kpiFilter = inspector.getByRole("combobox", { name: "Globalny filtr wyboru" });
    await expect(kpiFilter.getByRole("option", { name: `${FILTER_LABEL} · Opłacone (Tak/Nie)` })).toHaveCount(1);
    await kpiFilter.selectOption({ index: 1 });
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByRole("textbox", { name: "Opis", exact: true }).fill(KPI_LABEL);

    await page.getByRole("button", { name: "Dodaj Raport grupowany" }).click();
    inspector = await selectComponent(page, /^Raport grupowany\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Grupuj po", exact: true }).selectOption("nazwa");
    await inspector.getByRole("combobox", { name: "Agregacja", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    await inspector.getByRole("combobox", { name: "Globalny filtr wyboru" }).selectOption({ index: 1 });
    await inspector.getByRole("checkbox", { name: "Pokaż wiersz podsumowania" }).check();
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByRole("textbox", { name: "Tytuł raportu" }).fill(REPORT_TITLE);
    await expectSaved(page);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  const sentFilters: string[] = [];
  runtime.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/runtime/analytics/zamowienie")) sentFilters.push(...url.searchParams.getAll("filter"));
  });
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");

  await test.step("enter known synthetic orders through the form", async () => {
    for (const order of ORDERS) {
      await main.getByRole("textbox", { name: "Nazwa" }).fill(order.name);
      await main.getByRole("spinbutton", { name: "Kwota" }).fill(order.amount);
      await main.getByRole("checkbox", { name: "Opłacone" }).setChecked(order.paid);
      const [response] = await Promise.all([
        runtime.waitForResponse((candidate) => candidate.request().method() === "POST"
          && new URL(candidate.url()).pathname.endsWith("/api/runtime/zamowienie")),
        main.getByRole("button", { name: "Zapisz", exact: true }).click(),
      ]);
      expect(response.ok()).toBe(true);
    }
    await runtime.reload();
  });

  const kpi = main.locator(".bs-node.bs-stat").filter({ hasText: KPI_LABEL });
  const report = main.getByRole("region", { name: REPORT_TITLE });
  const reportRows = report.getByRole("table", { name: REPORT_TITLE, exact: true }).getByRole("row");
  const filter = main.getByRole("combobox", { name: FILTER_LABEL });

  await test.step("the selector offers Tak and Nie, and starts with every order", async () => {
    await expect(filter.getByRole("option")).toHaveText(["Wszystkie", "Tak", "Nie"]);
    await expect(kpi).toHaveText(`165${KPI_LABEL}`);
    await expect(reportRows).toHaveText(["NazwaSuma", "Z-1100", "Z-240", "Z-325", "Ogółem165"]);
  });

  await test.step("choosing Tak or Nie narrows the KPI and the report on the server", async () => {
    await filter.selectOption({ label: "Tak" });
    await expect(kpi).toHaveText(`140${KPI_LABEL}`);
    await expect(reportRows).toHaveText(["NazwaSuma", "Z-1100", "Z-240", "Ogółem140"]);
    expect(sentFilters.map((value) => JSON.parse(value) as unknown)).toContainEqual(
      { field: "oplacone", operator: "equals", value: "true" },
    );

    await filter.selectOption({ label: "Nie" });
    await expect(kpi).toHaveText(`25${KPI_LABEL}`);
    await expect(reportRows).toHaveText(["NazwaSuma", "Z-325", "Ogółem25"]);
  });

  await test.step("the CSV export keeps the selected value", async () => {
    const [csv] = await Promise.all([
      runtime.waitForEvent("download"),
      report.getByRole("button", { name: `Pobierz raport ${REPORT_TITLE} jako CSV` }).click(),
    ]);
    const lines = readFileSync(await csv.path(), "utf8").replace(/^﻿/, "").trim().split(/\r?\n/);
    expect(lines).toEqual(['"Nazwa","Suma"', '"Z-3","25.0000"', '"Ogółem","25.0000"']);
  });

  await test.step("clearing the filter restores all orders", async () => {
    await filter.selectOption({ label: "Wszystkie" });
    await expect(kpi).toHaveText(`165${KPI_LABEL}`);
  });

  expect(runtimeErrors).toEqual([]);
});
