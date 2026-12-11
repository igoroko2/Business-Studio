import { readFileSync } from "node:fs";

import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Stage 11 after #200: a grouped report by quarter with a second grouping (region), sorted by
// value descending, with the Polish quarter labels in the live table, its CSV order, and a
// schedule snapshot made by the real Runtime scheduler (it polls every second, so the test
// schedules the next whole UTC minute). Synthetic data only, in the isolated preview database.
// Expected (sum of Kwota): IV kw. 2025 Południe 200, I kw. 2026 Północ 100,
// I kw. 2026 Południe 50, II kw. 2026 Północ 40; total 390.
const PROJECT_NAME = "E2E raport kwartalny sortowany";
const ENTITY_OPTION = "Sprzedaż · sprzedaz";
const REPORT_TITLE = "Sprzedaż kwartalna wg regionu";
const SALES = [
  { name: "S-1", amount: "100", date: "2026-01-10", region: "Północ" },
  { name: "S-2", amount: "50", date: "2026-02-15", region: "Południe" },
  { name: "S-3", amount: "30", date: "2026-04-20", region: "Północ" },
  { name: "S-4", amount: "10", date: "2026-05-05", region: "Północ" },
  { name: "S-5", amount: "200", date: "2025-11-03", region: "Południe" },
];
const EXPECTED_ROWS = [
  /^Data \(kwartał\)\s*Region\s*Suma$/,
  /^IV kw\. 2025\s*Południe\s*200(,00)?$/,
  /^I kw\. 2026\s*Północ\s*100(,00)?$/,
  /^I kw\. 2026\s*Południe\s*50(,00)?$/,
  /^II kw\. 2026\s*Północ\s*40(,00)?$/,
  /^Ogółem\s*390(,00)?$/,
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

// The next whole UTC minute that is at least 15 s away, as HH:MM for the time input.
async function nextUtcMinute(): Promise<string> {
  let now = new Date();
  if (now.getUTCSeconds() >= 45) {
    await new Promise((resolve) => setTimeout(resolve, (61 - now.getUTCSeconds()) * 1000));
    now = new Date();
  }
  const next = new Date(now.getTime() + 60_000);
  return `${String(next.getUTCHours()).padStart(2, "0")}:${String(next.getUTCMinutes()).padStart(2, "0")}`;
}

test("report: quarters with a second grouping, sorted by value, keep their order in CSV and in a scheduled snapshot", async ({ page, context }) => {
  test.setTimeout(240_000);
  await createBlankProject(page, PROJECT_NAME);

  await test.step("model sales with an amount, a date and a region", async () => {
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.getByRole("button", { name: "+ Dodaj encję" }).click();
    await model.getByLabel("Nazwa wyświetlana").fill("Sprzedaż");
    await model.getByLabel("Identyfikator SQL").fill("sprzedaz");
    const fields = [
      { label: "Kwota", id: "kwota", type: "Liczba dziesiętna" },
      { label: "Data", id: "data", type: "Data" },
      { label: "Region", id: "region", type: "Lista wyboru" },
    ];
    for (const [index, field] of fields.entries()) {
      await model.getByRole("button", { name: "+ Dodaj pole" }).click();
      const group = model.getByRole("group", { name: `Pole ${index + 2}` });
      await group.getByLabel("Etykieta").fill(field.label);
      await group.getByLabel("Identyfikator").fill(field.id);
      await group.getByLabel("Typ").selectOption({ label: field.type });
      if (field.id === "region") await group.getByLabel("Dozwolone wartości (oddziel przecinkami)").fill("Północ, Południe");
    }
  });

  await test.step("build a form and a quarterly report sorted by value, descending", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await bindEntity(await selectComponent(page, /^Formularz\b/));

    await page.getByRole("button", { name: "Dodaj Raport grupowany" }).click();
    const inspector = await selectComponent(page, /^Raport grupowany\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Grupuj po", exact: true }).selectOption("data");
    await inspector.getByRole("combobox", { name: "Przedział dat" }).selectOption({ label: "Kwartał" });
    await inspector.getByRole("combobox", { name: "Dodatkowo grupuj po", exact: true }).selectOption("region");
    await inspector.getByRole("combobox", { name: "Agregacja", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    await inspector.getByRole("combobox", { name: "Sortuj według", exact: true }).selectOption("value");
    await inspector.getByRole("combobox", { name: "Kierunek sortowania", exact: true }).selectOption("desc");
    await inspector.getByRole("checkbox", { name: "Pokaż wiersz podsumowania" }).check();
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByRole("textbox", { name: "Tytuł raportu" }).fill(REPORT_TITLE);
    await expectSaved(page);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");

  await test.step("enter known synthetic sales through the form", async () => {
    for (const sale of SALES) {
      await main.getByRole("textbox", { name: "Nazwa" }).fill(sale.name);
      await main.getByRole("spinbutton", { name: "Kwota" }).fill(sale.amount);
      await main.getByLabel("Data", { exact: true }).fill(sale.date);
      await main.getByRole("combobox", { name: "Region", exact: true }).selectOption(sale.region);
      const [response] = await Promise.all([
        runtime.waitForResponse((candidate) => candidate.request().method() === "POST"
          && new URL(candidate.url()).pathname.endsWith("/api/runtime/sprzedaz")),
        main.getByRole("button", { name: "Zapisz", exact: true }).click(),
      ]);
      expect(response.ok()).toBe(true);
    }
    await runtime.reload();
  });

  const report = main.getByRole("region", { name: REPORT_TITLE });
  const liveRows = report.getByRole("table", { name: REPORT_TITLE, exact: true }).getByRole("row");

  await test.step("the live table is sorted by value with quarter labels and both groupings", async () => {
    await expect(liveRows).toHaveText(EXPECTED_ROWS);
  });

  await test.step("the CSV keeps the same order with sortable quarter keys", async () => {
    const [csv] = await Promise.all([
      runtime.waitForEvent("download"),
      report.getByRole("button", { name: `Pobierz raport ${REPORT_TITLE} jako CSV` }).click(),
    ]);
    const lines = readFileSync(await csv.path(), "utf8").replace(/^﻿/, "").trim().split(/\r?\n/);
    expect(lines).toEqual([
      '"Data (kwartał)","Region","Suma"',
      '"2025-Q4","Południe","200.0000"',
      '"2026-Q1","Północ","100.0000"',
      '"2026-Q1","Południe","50.0000"',
      '"2026-Q2","Północ","40.0000"',
      '"Ogółem","","390.0000"',
    ]);
  });

  const schedules = main.locator(".bs-report-schedule-content");
  const item = schedules.locator(".bs-report-schedule-list > li");
  const runs = item.locator(".bs-report-run-list > li");

  await test.step("a daily schedule stores a snapshot with the same order and labels", async () => {
    await report.getByRole("button", { name: "Zarządzaj harmonogramami" }).click();
    const dailyTime = await nextUtcMinute();
    await schedules.getByLabel("Codziennie o").fill(dailyTime);
    await schedules.getByLabel("Strefa czasowa (IANA)").fill("UTC");
    await schedules.getByRole("button", { name: "Dodaj harmonogram" }).click();
    await expect(schedules.getByText("Harmonogram został dodany.")).toBeVisible();
    // History is fetched on demand, so reopen it until the scheduled minute has passed.
    await expect(async () => {
      const toggle = item.getByRole("button", { name: /^(Historia|Ukryj historię)$/ });
      if ((await toggle.textContent()) === "Ukryj historię") await toggle.click();
      await item.getByRole("button", { name: "Historia", exact: true }).click();
      await expect(runs.first()).toContainText("Ukończone", { timeout: 2_000 });
    }).toPass({ timeout: 150_000, intervals: [5_000] });
    const snapshot = runs.first().getByRole("table", { name: `Zapisana migawka: ${REPORT_TITLE}` });
    await expect(snapshot.getByRole("row")).toHaveText(EXPECTED_ROWS);
  });

  await test.step("the snapshot print view uses the same quarter labels", async () => {
    const [printView] = await Promise.all([
      context.waitForEvent("page"),
      runs.first().getByRole("button", { name: `Drukuj migawkę ${REPORT_TITLE} lub zapisz ją jako PDF` }).click(),
    ]);
    await expect(printView.getByRole("row")).toHaveText([
      /^Data \(kwartał\)\s*Region\s*Suma$/,
      /^IV kw\. 2025\s*Południe\s*200\.0000$/,
      /^I kw\. 2026\s*Północ\s*100\.0000$/,
      /^I kw\. 2026\s*Południe\s*50\.0000$/,
      /^II kw\. 2026\s*Północ\s*40\.0000$/,
      /^Ogółem\s*390\.0000$/,
    ]);
    await printView.close();
  });

  expect(runtimeErrors).toEqual([]);
});
