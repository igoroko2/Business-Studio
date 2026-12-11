import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Synthetic data only: the orders exist only in the isolated Live Preview database. The
// expected numbers are computed by hand. The schedule runs on the real Runtime scheduler
// (it polls every second), so the test schedules the next wall-clock minute in UTC and
// waits for that run instead of calling any internal hook.
const PROJECT_NAME = "E2E harmonogram raportu";
const ENTITY_OPTION = "Zamówienie · zamowienie";
const FILTER_LABEL = "Filtr statusu";
const REPORT_TITLE = "Sprzedaż wg klienta";
const ORDERS = [
  { name: "Alfa", amount: "100", status: "Nowe" },
  { name: "Alfa", amount: "50", status: "Wygrane" },
  { name: "Beta", amount: "30", status: "Wygrane" },
  { name: "Beta", amount: "20", status: "Nowe" },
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

function xlsxRows(file: string): unknown[][] {
  const script = [
    "import json, sys",
    "from openpyxl import load_workbook",
    "sheet = load_workbook(open(sys.argv[1], \"rb\"), read_only=True).worksheets[0]",
    "print(json.dumps([list(row) for row in sheet.iter_rows(values_only=True)], default=str))",
  ].join("\n");
  const python = process.env.BS_E2E_PYTHON ?? (process.platform === "win32" ? "python" : "python3");
  return JSON.parse(execFileSync(python, ["-I", "-c", script, file], { encoding: "utf8" })) as unknown[][];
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

function pdfText(file: string): string {
  // The PDF is rendered by Runtime (reportlab); pypdf from requirements-dev reads its text layer.
  const script = [
    "import sys",
    "from pypdf import PdfReader",
    "reader = PdfReader(open(sys.argv[1], \"rb\"))",
    "print(\"\\n\".join(page.extract_text() or \"\" for page in reader.pages))",
  ].join("\n");
  const python = process.env.BS_E2E_PYTHON ?? (process.platform === "win32" ? "python" : "python3");
  return execFileSync(python, ["-I", "-c", script, file], { encoding: "utf8" });
}

test("report schedule: a daily run stores a frozen snapshot with the saved filter, exportable as CSV and XLSX", async ({ page, context }) => {
  test.setTimeout(240_000);
  await createBlankProject(page, PROJECT_NAME);

  await test.step("model orders with an amount and a status list", async () => {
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
    const status = model.getByRole("group", { name: "Pole 3" });
    await status.getByLabel("Etykieta").fill("Status");
    await status.getByLabel("Identyfikator").fill("status");
    await status.getByLabel("Typ").selectOption({ label: "Lista wyboru" });
    await status.getByLabel("Dozwolone wartości (oddziel przecinkami)").fill("Nowe, Wygrane");
  });

  await test.step("build a form, a status filter and a grouped report without code", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();

    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await bindEntity(await selectComponent(page, /^Formularz\b/));

    await page.getByRole("button", { name: "Dodaj Filtr wyboru" }).click();
    let inspector = await selectComponent(page, /^Filtr wyboru\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Pole wyboru", exact: true }).selectOption("status");
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByLabel("Etykieta", { exact: true }).fill(FILTER_LABEL);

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
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");

  const addOrder = async (order: { name: string; amount: string; status: string }) => {
    await main.getByRole("textbox", { name: "Nazwa" }).fill(order.name);
    await main.getByRole("spinbutton", { name: "Kwota" }).fill(order.amount);
    await main.getByRole("combobox", { name: "Status", exact: true }).selectOption(order.status);
    await main.getByRole("button", { name: "Zapisz", exact: true }).click();
    await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
  };

  await test.step("enter known synthetic orders through the form", async () => {
    for (const order of ORDERS) await addOrder(order);
    await runtime.reload();
  });

  const report = main.getByRole("region", { name: REPORT_TITLE });
  // The live table; schedule snapshots render inside the same region with their own caption.
  const liveRows = report.getByRole("table", { name: REPORT_TITLE, exact: true }).getByRole("row");
  const schedules = main.locator(".bs-report-schedule-content");

  await test.step("schedule the report with the current status filter", async () => {
    await main.getByRole("combobox", { name: FILTER_LABEL }).selectOption({ label: "Wygrane" });
    await expect(liveRows).toHaveText(["NazwaSuma", "Alfa50", "Beta30", "Ogółem80"]);
    await main.getByRole("button", { name: "Zarządzaj harmonogramami" }).click();
    await expect(schedules.getByText("Brak harmonogramów dla tego raportu.")).toBeVisible();
    await expect(schedules.getByText("Zapiszemy bieżący filtr „Status”: Wygrane.")).toBeVisible();
    const dailyTime = await nextUtcMinute();
    await schedules.getByLabel("Codziennie o").fill(dailyTime);
    await schedules.getByLabel("Strefa czasowa (IANA)").fill("UTC");
    await schedules.getByRole("button", { name: "Dodaj harmonogram" }).click();
    await expect(schedules.getByText("Harmonogram został dodany.")).toBeVisible();
    const item = schedules.locator(".bs-report-schedule-list > li");
    await expect(item).toHaveCount(1);
    await expect(item.locator(".bs-report-schedule-summary")).toContainText(`Aktywny · codziennie ${dailyTime} (UTC)`);
    await expect(item.locator(".bs-report-schedule-summary")).toContainText("Filtr: Wygrane");
  });

  const item = schedules.locator(".bs-report-schedule-list > li");
  const runs = item.locator(".bs-report-run-list > li");

  await test.step("the Runtime scheduler stores a completed snapshot of the filtered report", async () => {
    // History is fetched on demand, so reopen it until the scheduled minute has passed.
    await expect(async () => {
      const toggle = item.getByRole("button", { name: /^(Historia|Ukryj historię)$/ });
      if ((await toggle.textContent()) === "Ukryj historię") await toggle.click();
      await item.getByRole("button", { name: "Historia", exact: true }).click();
      await expect(runs.first()).toContainText("Ukończone", { timeout: 2_000 });
    }).toPass({ timeout: 150_000, intervals: [5_000] });
    await expect(runs).toHaveCount(1);
    const snapshot = runs.first().getByRole("table", { name: `Zapisana migawka: ${REPORT_TITLE}` });
    await expect(snapshot.getByRole("row")).toHaveText(["NazwaSuma", "Alfa50", "Beta30", "Ogółem80"]);
  });

  await test.step("the snapshot stays frozen after new data while the live report moves on", async () => {
    await addOrder({ name: "Gamma", amount: "5", status: "Wygrane" });
    await expect(liveRows).toHaveText(["NazwaSuma", "Alfa50", "Beta30", "Gamma5", "Ogółem85"]);
    await item.getByRole("button", { name: "Ukryj historię" }).click();
    await item.getByRole("button", { name: "Historia", exact: true }).click();
    const snapshot = runs.first().getByRole("table", { name: `Zapisana migawka: ${REPORT_TITLE}` });
    await expect(snapshot.getByRole("row")).toHaveCount(4);
    await expect(snapshot.getByRole("row").last()).toHaveText("Ogółem80");
  });

  await test.step("the snapshot exports as CSV and XLSX with the stored numbers", async () => {
    const [csv] = await Promise.all([
      runtime.waitForEvent("download"),
      runs.first().getByRole("button", { name: "Pobierz migawkę CSV" }).click(),
    ]);
    const csvLines = readFileSync(await csv.path(), "utf8").replace(/^﻿/, "").trim().split(/\r?\n/);
    expect(csvLines).toEqual(['"Nazwa","Suma"', '"Alfa","50.0000"', '"Beta","30.0000"', '"Ogółem","80.0000"']);

    const [xlsx] = await Promise.all([
      runtime.waitForEvent("download"),
      runs.first().getByRole("button", { name: "Pobierz migawkę XLSX" }).click(),
    ]);
    expect(xlsx.suggestedFilename()).toMatch(/^migawka-raportu-\d+\.xlsx$/);
    const rows = xlsxRows(await xlsx.path());
    const values = new Map(rows.filter((row) => typeof row[0] === "string").map((row) => [row[0] as string, Number(row.at(-1))]));
    expect(values.get("Alfa")).toBe(50);
    expect(values.get("Beta")).toBe(30);
    expect(values.get("Ogółem")).toBe(80);
    expect(values.has("Gamma")).toBe(false);
  });

  await test.step("the snapshot downloads as a server-rendered PDF with the stored numbers", async () => {
    const [pdf] = await Promise.all([
      runtime.waitForEvent("download"),
      runs.first().getByRole("button", { name: "Pobierz migawkę PDF" }).click(),
    ]);
    expect(pdf.suggestedFilename()).toMatch(/^migawka-raportu-\d+\.pdf$/);
    const file = await pdf.path();
    expect(readFileSync(file).subarray(0, 5).toString("latin1")).toBe("%PDF-");
    const text = pdfText(file);
    for (const expected of [REPORT_TITLE, "Alfa", "Beta", "Ogółem", "80"]) expect(text).toContain(expected);
    expect(text).not.toContain("Gamma");
  });

  await test.step("disabling the schedule keeps its run history", async () => {
    await item.getByRole("button", { name: "Wyłącz" }).click();
    await expect(schedules.getByText("Harmonogram został wyłączony. Historia uruchomień została zachowana.")).toBeVisible();
    await expect(item.locator(".bs-report-schedule-summary")).toContainText("Wyłączony");
    await expect(item.getByRole("button", { name: "Wyłącz" })).toHaveCount(0);
    const toggle = item.getByRole("button", { name: /^(Historia|Ukryj historię)$/ });
    if ((await toggle.textContent()) === "Ukryj historię") await toggle.click();
    await item.getByRole("button", { name: "Historia", exact: true }).click();
    await expect(runs).toHaveCount(1);
    await expect(runs.first()).toContainText("Ukończone");
  });

  expect(runtimeErrors).toEqual([]);
});
