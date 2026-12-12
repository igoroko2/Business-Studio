import { expect, test } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Stage 11: the page-wide date range narrows a KPI and a table on the server, and a KPI
// compares the last 30 days with the 30 days before. Synthetic invoices are dated relative
// to today, well away from the window edges, so the expected numbers do not depend on the
// day the test runs.
const PROJECT_NAME = "E2E zakres dat i porównanie";
const ENTITY_OPTION = "Faktura · faktura";
const RANGE_LABEL = "Okres faktur";
const TOTAL_LABEL = "Suma faktur";
const TREND_LABEL = "Sprzedaż 30 dni";

function daysAgo(days: number): string {
  const date = new Date();
  date.setUTCDate(date.getUTCDate() - days);
  return date.toISOString().slice(0, 10);
}

const INVOICES = [
  { name: "FV-1", amount: "100", date: daysAgo(5) },
  { name: "FV-2", amount: "50", date: daysAgo(10) },
  { name: "FV-3", amount: "30", date: daysAgo(40) },
  { name: "FV-4", amount: "20", date: daysAgo(100) },
];

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("date range: a global period narrows KPI and table, and a KPI compares with the previous period", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);
  const inspector = page.getByRole("complementary", { name: "Inspektor" });
  const layers = page.getByRole("list", { name: "Warstwy strony" });

  await test.step("model invoices with an amount and a date", async () => {
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.getByRole("button", { name: "+ Dodaj encję" }).click();
    await model.getByLabel("Nazwa wyświetlana").fill("Faktura");
    await model.getByLabel("Identyfikator SQL").fill("faktura");
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const amount = model.getByRole("group", { name: "Pole 2" });
    await amount.getByLabel("Etykieta").fill("Kwota");
    await amount.getByLabel("Identyfikator").fill("kwota");
    await amount.getByLabel("Typ").selectOption({ label: "Liczba dziesiętna" });
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const date = model.getByRole("group", { name: "Pole 3" });
    await date.getByLabel("Etykieta").fill("Data");
    await date.getByLabel("Identyfikator").fill("data");
    await date.getByLabel("Typ").selectOption({ label: "Data" });
  });

  await test.step("build the page: form, date range, two KPIs and a table", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();

    await page.getByRole("button", { name: "Dodaj Formularz", exact: true }).click();
    await layers.getByRole("button", { name: /^Formularz\b/ }).click();
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });

    await page.getByRole("button", { name: "Dodaj Zakres dat", exact: true }).click();
    await layers.getByRole("button", { name: /^Zakres dat\b/ }).click();
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByRole("textbox", { name: "Tytuł", exact: true }).fill(RANGE_LABEL);

    // KPI 1: total within the page-wide date range.
    await page.getByRole("button", { name: "Dodaj Wskaźnik", exact: true }).click();
    await layers.getByRole("button", { name: /^Wskaźnik\b/ }).last().click();
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });
    await inspector.getByRole("combobox", { name: "Agregat", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    await inspector.getByRole("combobox", { name: "Pole globalnego zakresu dat" }).selectOption("data");
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByRole("textbox", { name: "Opis", exact: true }).fill(TOTAL_LABEL);

    // KPI 2: last 30 days compared with the 30 days before.
    await page.getByRole("button", { name: "Dodaj Wskaźnik", exact: true }).click();
    await layers.getByRole("button", { name: /^Wskaźnik\b/ }).last().click();
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });
    await inspector.getByRole("combobox", { name: "Agregat", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    await inspector.getByRole("checkbox", { name: "Porównaj z poprzednim okresem" }).check();
    await expect(inspector.getByRole("combobox", { name: "Pole daty" })).toHaveValue("data");
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByRole("textbox", { name: "Opis", exact: true }).fill(TREND_LABEL);

    await page.getByRole("button", { name: "Dodaj Tabela", exact: true }).click();
    await layers.getByRole("button", { name: /^Tabela\b/ }).click();
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });
    await inspector.getByRole("combobox", { name: "Pole globalnego zakresu dat" }).selectOption("data");
    await expectSaved(page);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  // The KPI and table above the form load their data after the page; wait until they
  // have settled so the layout no longer shifts under the "Zapisz" click.
  await runtime.waitForLoadState("networkidle");
  const main = runtime.getByRole("main");

  await test.step("enter invoices dated relative to today", async () => {
    for (const invoice of INVOICES) {
      await main.getByRole("textbox", { name: "Nazwa" }).fill(invoice.name);
      await main.getByRole("spinbutton", { name: "Kwota" }).fill(invoice.amount);
      await main.getByLabel("Data", { exact: true }).fill(invoice.date);
      await expect(main.getByRole("textbox", { name: "Nazwa" })).toHaveValue(invoice.name);
      await expect(main.getByLabel("Data", { exact: true })).toHaveValue(invoice.date);
      // Wait for this record's own POST: the status from the previous save is still shown.
      const [response] = await Promise.all([
        runtime.waitForResponse((candidate) => candidate.request().method() === "POST"
          && new URL(candidate.url()).pathname.endsWith("/api/runtime/faktura")),
        main.getByRole("button", { name: "Zapisz", exact: true }).click(),
      ]);
      expect(response.ok()).toBe(true);
      await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
    }
    await runtime.reload();
  });

  const total = main.locator(".bs-node.bs-stat").filter({ hasText: TOTAL_LABEL });
  const trend = main.locator(".bs-node.bs-stat").filter({ hasText: TREND_LABEL });

  await test.step("without a range the KPI and table cover all invoices", async () => {
    await expect(total.locator(".bs-stat-value")).toHaveText("200");
    await expect(main.getByRole("row").filter({ hasText: "FV-" })).toHaveCount(4);
  });

  await test.step("the comparison KPI shows the last 30 days against the 30 before", async () => {
    await expect(trend.locator(".bs-stat-value")).toHaveText("150");
    // Last 30 days: 100 + 50 = 150; days 31–60: 30; the 100-day-old invoice is in neither.
    await expect(trend.locator(".bs-stat-trend")).toHaveClass(/bs-stat-trend-up/);
    await expect(trend.locator(".bs-stat-trend")).toContainText("400,00% vs poprzednie 30 dni");
    await expect(trend.locator(".bs-stat-previous")).toHaveText("Poprzedni okres: 30");
  });

  await test.step("a date range narrows the KPI and table on the server", async () => {
    await main.getByLabel(`${RANGE_LABEL}: od`).fill(daysAgo(45));
    await main.getByLabel(`${RANGE_LABEL}: do`).fill(daysAgo(8));
    await expect(total.locator(".bs-stat-value")).toHaveText("80");
    const rows = main.getByRole("row").filter({ hasText: "FV-" });
    await expect(rows).toHaveCount(2);
    await expect(rows.filter({ hasText: "FV-2" })).toHaveCount(1);
    await expect(rows.filter({ hasText: "FV-3" })).toHaveCount(1);
  });

  await test.step("clearing the range restores all invoices", async () => {
    await main.getByRole("button", { name: "Wyczyść zakres" }).click();
    await expect(total.locator(".bs-stat-value")).toHaveText("200");
    await expect(main.getByRole("row").filter({ hasText: "FV-" })).toHaveCount(4);
  });

  expect(runtimeErrors).toEqual([]);
});
