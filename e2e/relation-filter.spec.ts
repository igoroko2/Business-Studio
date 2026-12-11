import { readFileSync } from "node:fs";

import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Synthetic data only: clients and orders exist only in the isolated Live Preview
// database. The expected numbers are computed by hand from the three orders below.
const PROJECT_NAME = "E2E filtr relacji";
const ENTITY_OPTION = "Zamówienie · zamowienie";
const FILTER_LABEL = "Filtr klienta";
const KPI_LABEL = "Wartość zamówień";
const REPORT_TITLE = "Zamówienia wg numeru";
const CLIENTS = ["Klient Alfa", "Klient Beta", "Klient Gamma"];
const ORDERS = [
  { name: "Z-1", amount: "100", client: "Klient Alfa" },
  { name: "Z-2", amount: "40", client: "Klient Alfa" },
  { name: "Z-3", amount: "25", client: "Klient Beta" },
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

test("dashboard: a global relation filter narrows the KPI, the grouped report and its CSV export", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);

  await test.step("model clients and orders that point to a client", async () => {
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.getByRole("button", { name: "+ Dodaj encję" }).click();
    await model.getByLabel("Nazwa wyświetlana").fill("Klient");
    await model.getByLabel("Identyfikator SQL").fill("klient");
    await model.getByRole("button", { name: "+ Dodaj encję" }).click();
    await model.getByLabel("Nazwa wyświetlana").fill("Zamówienie");
    await model.getByLabel("Identyfikator SQL").fill("zamowienie");
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const amount = model.getByRole("group", { name: "Pole 2" });
    await amount.getByLabel("Etykieta").fill("Kwota");
    await amount.getByLabel("Identyfikator").fill("kwota");
    await amount.getByLabel("Typ").selectOption({ label: "Liczba dziesiętna" });
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const client = model.getByRole("group", { name: "Pole 3" });
    await client.getByLabel("Etykieta").fill("Klient");
    await client.getByLabel("Identyfikator").fill("klient");
    await client.getByLabel("Typ").selectOption({ label: "Relacja" });
    await client.getByLabel("Encja docelowa").selectOption({ label: "Klient" });
  });

  await test.step("build the dashboard without code in the Builder", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();

    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    let inspector = await selectComponent(page, /^Formularz\b/);
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Klient · klient" });

    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await page.getByRole("list", { name: "Warstwy strony" }).getByRole("button", { name: /^Formularz\b/ }).nth(1).click();
    await bindEntity(inspector);

    await page.getByRole("button", { name: "Dodaj Filtr wyboru" }).click();
    inspector = await selectComponent(page, /^Filtr wyboru\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Pole wyboru", exact: true }).selectOption("klient");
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
  const clientForm = main.locator("form").nth(0);
  const orderForm = main.locator("form").nth(1);
  const saved = main.getByRole("status").filter({ hasText: "Rekord został zapisany." });
  // The success notice persists between submissions, so wait for this submission's own POST
  // before typing the next record or reloading the page.
  const saveRecord = async (form: Locator, entity: string) => {
    const [response] = await Promise.all([
      runtime.waitForResponse((candidate) => candidate.request().method() === "POST"
        && new URL(candidate.url()).pathname.endsWith(`/api/runtime/${entity}`)),
      form.getByRole("button", { name: "Zapisz", exact: true }).click(),
    ]);
    expect(response.ok()).toBe(true);
    await expect(saved).toBeVisible();
  };

  await test.step("enter known synthetic clients and orders through the forms", async () => {
    for (const name of CLIENTS) {
      await clientForm.getByRole("textbox", { name: "Nazwa" }).fill(name);
      await saveRecord(clientForm, "klient");
    }
    await runtime.reload();
    for (const order of ORDERS) {
      await orderForm.getByRole("textbox", { name: "Nazwa" }).fill(order.name);
      await orderForm.getByRole("spinbutton", { name: "Kwota" }).fill(order.amount);
      await orderForm.getByRole("combobox", { name: "Klient", exact: true }).selectOption({ label: order.client });
      await saveRecord(orderForm, "zamowienie");
    }
    await runtime.reload();
  });

  const kpi = main.locator(".bs-node.bs-stat").filter({ hasText: KPI_LABEL });
  const report = main.getByRole("region", { name: REPORT_TITLE });
  const reportRows = report.getByRole("table", { name: REPORT_TITLE, exact: true }).getByRole("row");
  const filter = main.getByRole("combobox", { name: FILTER_LABEL });

  await test.step("without a client selected the KPI and report cover every order", async () => {
    await expect(kpi).toHaveText(`165${KPI_LABEL}`);
    await expect(reportRows).toHaveText(["NazwaSuma", "Z-1100", "Z-240", "Z-325", "Ogółem165"]);
  });

  await test.step("choosing a client narrows the KPI and the report on the server", async () => {
    await filter.selectOption({ label: "Klient Alfa" });
    await expect(kpi).toHaveText(`140${KPI_LABEL}`);
    await expect(reportRows).toHaveText(["NazwaSuma", "Z-1100", "Z-240", "Ogółem140"]);

    await filter.selectOption({ label: "Klient Beta" });
    await expect(kpi).toHaveText(`25${KPI_LABEL}`);
    await expect(reportRows).toHaveText(["NazwaSuma", "Z-325", "Ogółem25"]);
  });

  await test.step("a client without orders gives an empty result, not stale numbers", async () => {
    await filter.selectOption({ label: "Klient Gamma" });
    await expect(kpi).toHaveText(`0${KPI_LABEL}`);
    // Loading, error and empty states all hide the table, so assert the completed empty state.
    await expect(report.getByText("Brak danych dla wybranych filtrów.")).toBeVisible();
    await expect(reportRows).toHaveCount(0);
  });

  await test.step("the CSV export keeps the selected client", async () => {
    await filter.selectOption({ label: "Klient Alfa" });
    await expect(kpi).toHaveText(`140${KPI_LABEL}`);
    const [csv] = await Promise.all([
      runtime.waitForEvent("download"),
      report.getByRole("button", { name: `Pobierz raport ${REPORT_TITLE} jako CSV` }).click(),
    ]);
    const lines = readFileSync(await csv.path(), "utf8").replace(/^\uFEFF/, "").trim().split(/\r?\n/);
    expect(lines).toEqual(['"Nazwa","Suma"', '"Z-1","100.0000"', '"Z-2","40.0000"', '"Ogółem","140.0000"']);
  });

  await test.step("clearing the filter restores all orders", async () => {
    await filter.selectOption({ label: "Wszystkie" });
    await expect(kpi).toHaveText(`165${KPI_LABEL}`);
  });

  expect(runtimeErrors).toEqual([]);
});
