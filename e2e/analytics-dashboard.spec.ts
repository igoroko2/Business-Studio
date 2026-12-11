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
// expected numbers below are computed by hand from these four records.
const PROJECT_NAME = "E2E pulpit analityczny";
const ENTITY_OPTION = "Zamówienie · zamowienie";
const FILTER_LABEL = "Filtr statusu";
const KPI_LABEL = "Wartość zamówień";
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

// Reads the first worksheet of a downloaded XLSX with openpyxl from the backend's own
// requirements, so the test checks what the server wrote rather than the UI state.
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

test("dashboard: KPI and grouped report follow a global filter, and both exports keep it", async ({ page, context }) => {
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

  await test.step("build the dashboard without code in the Builder", async () => {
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

    await page.getByRole("button", { name: "Dodaj Wskaźnik" }).click();
    inspector = await selectComponent(page, /^Wskaźnik\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Agregat", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    await inspector.getByRole("combobox", { name: "Globalny filtr wyboru" }).selectOption({ index: 1 });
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
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");

  await test.step("enter known synthetic orders through the form", async () => {
    for (const order of ORDERS) {
      await main.getByRole("textbox", { name: "Nazwa" }).fill(order.name);
      await main.getByRole("spinbutton", { name: "Kwota" }).fill(order.amount);
      await main.getByRole("combobox", { name: "Status", exact: true }).selectOption(order.status);
      await main.getByRole("button", { name: "Zapisz", exact: true }).click();
      await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
    }
    await runtime.reload();
  });

  const kpi = main.locator(".bs-node.bs-stat").filter({ hasText: KPI_LABEL });
  const report = main.getByRole("region", { name: REPORT_TITLE });
  const expectReport = async (rows: string[]) => {
    await expect(report.getByRole("row")).toHaveText(["NazwaSuma", ...rows.map((row) => row.replace(" ", ""))]);
  };

  await test.step("without a filter the KPI and report cover all orders", async () => {
    await expect(kpi).toHaveText(`200${KPI_LABEL}`);
    await expectReport(["Alfa 150", "Beta 50", "Ogółem 200"]);
  });

  await test.step("the global filter narrows the KPI and the report on the server", async () => {
    await main.getByRole("combobox", { name: FILTER_LABEL }).selectOption({ label: "Wygrane" });
    await expect(kpi).toHaveText(`80${KPI_LABEL}`);
    await expectReport(["Alfa 50", "Beta 30", "Ogółem 80"]);
  });

  await test.step("CSV and XLSX exports contain the filtered numbers", async () => {
    const [csv] = await Promise.all([
      runtime.waitForEvent("download"),
      report.getByRole("button", { name: `Pobierz raport ${REPORT_TITLE} jako CSV` }).click(),
    ]);
    const csvText = readFileSync(await csv.path(), "utf8");
    expect(csvText.replace(/^\uFEFF/, "").trim().split(/\r?\n/)).toEqual([
      '"Nazwa","Suma"',
      '"Alfa","50.0000"',
      '"Beta","30.0000"',
      '"Ogółem","80.0000"',
    ]);

    const [xlsx] = await Promise.all([
      runtime.waitForEvent("download"),
      report.getByRole("button", { name: `Pobierz raport ${REPORT_TITLE} jako XLSX` }).click(),
    ]);
    expect(csv.suggestedFilename()).toBe("Sprzedaz-wg-klienta.csv");
    expect(xlsx.suggestedFilename()).toBe("Sprzedaz-wg-klienta.xlsx");
    const rows = xlsxRows(await xlsx.path());
    const values = new Map(rows.filter((row) => typeof row[0] === "string").map((row) => [row[0] as string, Number(row.at(-1))]));
    expect(values.get("Alfa")).toBe(50);
    expect(values.get("Beta")).toBe(30);
    expect(values.get("Ogółem")).toBe(80);
  });

  expect(runtimeErrors).toEqual([]);
});
