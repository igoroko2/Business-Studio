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

// Synthetic data only: invoices exist only in the isolated Live Preview database.
// Expected monthly sums of Kwota: lis 2025 20, sty 2026 100, lut 2026 50, maj 2026 30; total 200.
const PROJECT_NAME = "E2E raport miesięczny";
const ENTITY_OPTION = "Faktura · faktura";
const REPORT_TITLE = "Sprzedaż miesięczna";
const INVOICES = [
  { name: "FV-1", amount: "100", date: "2026-01-10" },
  { name: "FV-2", amount: "50", date: "2026-02-15" },
  { name: "FV-3", amount: "30", date: "2026-05-20" },
  { name: "FV-4", amount: "20", date: "2025-11-03" },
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

test("report: a date group field can be summarised by month in the table, CSV, XLSX and print view", async ({ page, context }) => {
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

  await test.step("build a form and a monthly grouped report without code", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await bindEntity(await selectComponent(page, /^Formularz\b/));

    await page.getByRole("button", { name: "Dodaj Raport grupowany" }).click();
    const inspector = await selectComponent(page, /^Raport grupowany\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Grupuj po", exact: true }).selectOption("nazwa");
    // The interval is offered only for a date group field.
    await expect(inspector.getByRole("combobox", { name: "Przedział dat" })).toHaveCount(0);
    await inspector.getByRole("combobox", { name: "Grupuj po", exact: true }).selectOption("data");
    await inspector.getByRole("combobox", { name: "Przedział dat" }).selectOption({ label: "Miesiąc" });
    await inspector.getByRole("combobox", { name: "Agregacja", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    await inspector.getByRole("checkbox", { name: "Pokaż wiersz podsumowania" }).check();
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByRole("textbox", { name: "Tytuł raportu" }).fill(REPORT_TITLE);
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
  const main = runtime.getByRole("main");

  await test.step("enter known synthetic invoices through the form", async () => {
    for (const invoice of INVOICES) {
      await main.getByRole("textbox", { name: "Nazwa" }).fill(invoice.name);
      await main.getByRole("spinbutton", { name: "Kwota" }).fill(invoice.amount);
      await main.getByLabel("Data", { exact: true }).fill(invoice.date);
      const [response] = await Promise.all([
        runtime.waitForResponse((candidate) => candidate.request().method() === "POST"
          && new URL(candidate.url()).pathname.endsWith("/api/runtime/faktura")),
        main.getByRole("button", { name: "Zapisz", exact: true }).click(),
      ]);
      expect(response.ok()).toBe(true);
    }
    await runtime.reload();
  });

  const report = main.getByRole("region", { name: REPORT_TITLE });

  await test.step("the live report groups the server result by month with Polish labels", async () => {
    const rows = report.getByRole("table", { name: REPORT_TITLE, exact: true }).getByRole("row");
    await expect(rows).toHaveText([
      /^Data \(miesiąc\)\s*Suma$/,
      /^lis 2025\s*20(,00)?$/,
      /^sty 2026\s*100(,00)?$/,
      /^lut 2026\s*50(,00)?$/,
      /^maj 2026\s*30(,00)?$/,
      /^Ogółem\s*200(,00)?$/,
    ]);
    expect(intervals).toContain("month");
  });

  await test.step("CSV and XLSX keep sortable month keys", async () => {
    const [csv] = await Promise.all([
      runtime.waitForEvent("download"),
      report.getByRole("button", { name: `Pobierz raport ${REPORT_TITLE} jako CSV` }).click(),
    ]);
    const csvLines = readFileSync(await csv.path(), "utf8").replace(/^﻿/, "").trim().split(/\r?\n/);
    expect(csvLines).toEqual([
      '"Data (miesiąc)","Suma"',
      '"2025-11","20.0000"',
      '"2026-01","100.0000"',
      '"2026-02","50.0000"',
      '"2026-05","30.0000"',
      '"Ogółem","200.0000"',
    ]);

    const [xlsx] = await Promise.all([
      runtime.waitForEvent("download"),
      report.getByRole("button", { name: `Pobierz raport ${REPORT_TITLE} jako XLSX` }).click(),
    ]);
    const rows = xlsxRows(await xlsx.path());
    expect(rows.some((row) => row[0] === "Data (miesiąc)")).toBe(true);
    const values = new Map(rows.filter((row) => typeof row[0] === "string").map((row) => [row[0] as string, Number(row.at(-1))]));
    expect(values.get("2025-11")).toBe(20);
    expect(values.get("2026-01")).toBe(100);
    expect(values.get("2026-05")).toBe(30);
    expect(values.get("Ogółem")).toBe(200);
  });

  await test.step("the server-rendered PDF holds the same months and total", async () => {
    const [pdf] = await Promise.all([
      runtime.waitForEvent("download"),
      report.getByRole("button", { name: `Pobierz raport ${REPORT_TITLE} jako PDF` }).click(),
    ]);
    expect(pdf.suggestedFilename()).toBe("Sprzedaz-miesieczna.pdf");
    const file = await pdf.path();
    expect(readFileSync(file).subarray(0, 5).toString("latin1")).toBe("%PDF-");
    const text = pdfText(file);
    for (const expected of ["Data (miesiąc)", "2025-11", "2026-01", "2026-02", "2026-05", "Ogółem", "200"]) {
      expect(text).toContain(expected);
    }
  });

  await test.step("the print view shows the same month labels", async () => {
    const [printView] = await Promise.all([
      context.waitForEvent("page"),
      report.getByRole("button", { name: `Drukuj raport ${REPORT_TITLE} lub zapisz go jako PDF` }).click(),
    ]);
    await expect(printView.getByRole("heading", { level: 1 })).toHaveText(REPORT_TITLE);
    await expect(printView.getByRole("row")).toHaveText([
      /^Data \(miesiąc\)\s*Suma$/,
      /^lis 2025\s*20\.0000$/,
      /^sty 2026\s*100\.0000$/,
      /^lut 2026\s*50\.0000$/,
      /^maj 2026\s*30\.0000$/,
      /^Ogółem\s*200\.0000$/,
    ]);
    await printView.close();
  });

  expect(runtimeErrors).toEqual([]);
});
