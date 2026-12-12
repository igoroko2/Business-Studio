import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Synthetic data only: this E2E proves that visual table/chart bindings survive reopening
// and still drive actual Runtime queries in the isolated Live Preview database.
const PROJECT_NAME = "E2E trwałość bindingów danych";
const ENTITY_OPTION = "Zamówienie · zamowienie";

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

test("table and chart bindings survive reopening and return the same Runtime data", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);

  await test.step("model a synthetic order entity", async () => {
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

  await test.step("configure form, table and chart through the visual Inspector", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();

    await page.getByRole("button", { name: "Dodaj Formularz", exact: true }).click();
    await bindEntity(await selectComponent(page, /^Formularz\b/));

    await page.getByRole("button", { name: "Dodaj Tabela", exact: true }).click();
    let inspector = await selectComponent(page, /^Tabela\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Pole filtra", exact: true }).selectOption("kwota");
    await inspector.getByRole("combobox", { name: "Warunek filtra", exact: true }).selectOption("equals");
    await inspector.getByRole("spinbutton", { name: "Wartość filtra · Kwota", exact: true }).fill("100");
    await inspector.getByRole("combobox", { name: "Sortuj według", exact: true }).selectOption("nazwa");

    await page.getByRole("button", { name: "Dodaj Wykres", exact: true }).click();
    inspector = await selectComponent(page, /^Wykres\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Grupuj po", exact: true }).selectOption("nazwa");
    await inspector.getByRole("combobox", { name: "Agregacja", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    await expectSaved(page);
  });

  await test.step("reload the Builder and verify the saved data bindings", async () => {
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);

    let inspector = await selectComponent(page, /^Tabela\b/);
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await expect(inspector.getByLabel("Encja źródłowa")).toHaveValue("zamowienie");
    await expect(inspector.getByRole("combobox", { name: "Pole filtra", exact: true })).toHaveValue("kwota");
    await expect(inspector.getByRole("spinbutton", { name: "Wartość filtra · Kwota", exact: true })).toHaveValue("100");
    await expect(inspector.getByRole("combobox", { name: "Sortuj według", exact: true })).toHaveValue("nazwa");

    inspector = await selectComponent(page, /^Wykres\b/);
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await expect(inspector.getByLabel("Encja źródłowa")).toHaveValue("zamowienie");
    await expect(inspector.getByRole("combobox", { name: "Grupuj po", exact: true })).toHaveValue("nazwa");
    await expect(inspector.getByRole("combobox", { name: "Agregacja", exact: true })).toHaveValue("sum");
    await expect(inspector.getByRole("combobox", { name: "Pole wartości", exact: true })).toHaveValue("kwota");
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();

  const main = runtime.getByRole("main");
  await test.step("populate known records and verify filtered table and grouped chart data", async () => {
    for (const [name, value] of [["Alfa", "100"], ["Beta", "40"]] as const) {
      await main.getByRole("textbox", { name: "Nazwa" }).fill(name);
      await main.getByRole("spinbutton", { name: "Kwota" }).fill(value);
      await main.getByRole("button", { name: "Zapisz", exact: true }).click();
      await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
    }

    await runtime.reload();
    const rows = main.getByRole("row").filter({ hasText: /Alfa|Beta/ });
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText("Alfa");
    await expect(rows.first()).toContainText("100");

    const chart = main.locator('[data-chart-kind="bar"]');
    await expect(chart.locator(".bs-chart-sr-only li")).toHaveText([/^Alfa: 100(,00)?$/, /^Beta: 40(,00)?$/]);
  });

  expect(runtimeErrors).toEqual([]);
});
