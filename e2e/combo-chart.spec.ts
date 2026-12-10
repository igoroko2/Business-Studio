import { expect, test } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Synthetic data only: the orders below exist only in the isolated Live Preview database.
const PROJECT_NAME = "E2E wykres kombinowany";
const ORDERS = [
  { name: "Alfa", amount: "100" },
  { name: "Alfa", amount: "50" },
  { name: "Beta", amount: "30" },
];

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("combo chart configured in the Inspector draws both server aggregates in Live Preview", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);

  await test.step("model an order entity with a decimal amount", async () => {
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
  });

  const inspector = page.getByRole("complementary", { name: "Inspektor" });
  await test.step("add a form and a combo chart in the Builder", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Zamówienie · zamowienie" });

    await page.getByRole("button", { name: "Dodaj Wykres" }).click();
    await expect(inspector.getByText("chart_1")).toBeVisible();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Zamówienie · zamowienie" });
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByLabel("Rodzaj").selectOption({ label: "Kombinowany (słupki + linia)" });
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByRole("combobox", { name: "Grupuj po" }).selectOption("nazwa");
    await inspector.getByRole("combobox", { name: "Agregacja", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    await expect(inspector.getByRole("combobox", { name: "Agregacja linii" })).toHaveValue("count");
    await expect(inspector.getByRole("combobox", { name: "Pole wartości linii" })).toHaveCount(0);
    await expectSaved(page);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");
  const chart = main.locator('[data-chart-kind="combo"]');
  await expect(chart.getByText("Brak danych do wyświetlenia.")).toBeVisible();

  await test.step("create synthetic orders through the bound form", async () => {
    for (const order of ORDERS) {
      await main.getByRole("textbox", { name: "Nazwa" }).fill(order.name);
      await main.getByRole("spinbutton", { name: "Kwota" }).fill(order.amount);
      await main.getByRole("button", { name: "Zapisz", exact: true }).click();
      await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
    }
  });

  await test.step("both metrics come from the Runtime aggregate API", async () => {
    await runtime.reload();
    const data = chart.getByRole("list", { name: "Dane wykresu kombinowany" });
    await expect(data.getByRole("listitem")).toHaveText([
      /^Alfa: Suma: Kwota 150(,00)?; Liczba rekordów 2$/,
      /^Beta: Suma: Kwota 30(,00)?; Liczba rekordów 1$/,
    ]);
    await expect(chart.locator(".bs-chart-combo-bar")).toHaveCount(2);
    await expect(chart.locator(".bs-chart-combo-point")).toHaveCount(2);
    await expect(chart.getByText("Suma: Kwota (oś lewa)")).toBeVisible();
    await expect(chart.getByText("Liczba rekordów (oś prawa)")).toBeVisible();
  });

  expect(runtimeErrors).toEqual([]);
});
