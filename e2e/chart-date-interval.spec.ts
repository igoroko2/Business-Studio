import { expect, test, type Page } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Synthetic data only: invoices exist only in the isolated Live Preview database.
// Expected buckets (sum of Kwota): quarters "IV kw. 2025" 20, "I kw. 2026" 150, "II kw. 2026" 30;
// years 2025 20, 2026 180.
const PROJECT_NAME = "E2E wykres wg kwartałów";
const ENTITY_OPTION = "Faktura · faktura";
const INVOICES = [
  { name: "FV-1", amount: "100", date: "2026-01-10" },
  { name: "FV-2", amount: "50", date: "2026-02-15" },
  { name: "FV-3", amount: "30", date: "2026-05-20" },
  { name: "FV-4", amount: "20", date: "2025-11-03" },
];

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

async function addDateChart(page: Page, kindLabel: string, intervalLabel: string): Promise<void> {
  const inspector = page.getByRole("complementary", { name: "Inspektor" });
  await page.getByRole("button", { name: "Dodaj Wykres" }).click();
  await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
  await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });
  await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
  await inspector.getByLabel("Rodzaj").selectOption({ label: kindLabel });
  await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
  await expect(inspector.getByRole("combobox", { name: "Przedział dat" })).toHaveCount(0);
  await inspector.getByRole("combobox", { name: "Grupuj po" }).selectOption("data");
  await inspector.getByRole("combobox", { name: "Agregacja", exact: true }).selectOption("sum");
  await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
  await inspector.getByRole("combobox", { name: "Przedział dat" }).selectOption({ label: intervalLabel });
}

test("chart: a date group field can be bucketed by quarter or year on the server", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);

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

  await test.step("add a form, a quarterly area chart and a yearly line chart", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    const inspector = page.getByRole("complementary", { name: "Inspektor" });
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });
    await addDateChart(page, "Obszarowy", "Kwartał");
    await addDateChart(page, "Liniowy", "Rok");
    await expectSaved(page);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  const intervals: string[] = [];
  runtime.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.endsWith("/api/runtime/analytics/faktura")) intervals.push(url.searchParams.get("group_interval") ?? "");
  });
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  // Charts above the form load their aggregates after the page; wait until they have
  // settled so the layout no longer shifts under the "Zapisz" click.
  await runtime.waitForLoadState("networkidle");
  const main = runtime.getByRole("main");

  await test.step("enter known synthetic invoices through the form", async () => {
    for (const invoice of INVOICES) {
      await main.getByRole("textbox", { name: "Nazwa" }).fill(invoice.name);
      await main.getByRole("spinbutton", { name: "Kwota" }).fill(invoice.amount);
      await main.getByLabel("Data", { exact: true }).fill(invoice.date);
      await expect(main.getByRole("textbox", { name: "Nazwa" })).toHaveValue(invoice.name);
      await expect(main.getByLabel("Data", { exact: true })).toHaveValue(invoice.date);
      const [response] = await Promise.all([
        runtime.waitForResponse((candidate) => candidate.request().method() === "POST"
          && new URL(candidate.url()).pathname.endsWith("/api/runtime/faktura")),
        main.getByRole("button", { name: "Zapisz", exact: true }).click(),
      ]);
      expect(response.ok()).toBe(true);
    }
    await runtime.reload();
  });

  await test.step("the area chart shows quarters and the line chart shows years", async () => {
    await expect(main.locator('[data-chart-kind="area"] .bs-chart-sr-only li')).toHaveText([
      /^IV kw\. 2025: 20(,00)?$/,
      /^I kw\. 2026: 150(,00)?$/,
      /^II kw\. 2026: 30(,00)?$/,
    ]);
    await expect(main.locator('[data-chart-kind="line"] .bs-chart-sr-only li')).toHaveText([
      /^2025: 20(,00)?$/,
      /^2026: 180(,00)?$/,
    ]);
    expect(intervals).toContain("quarter");
    expect(intervals).toContain("year");
  });

  expect(runtimeErrors).toEqual([]);
});
