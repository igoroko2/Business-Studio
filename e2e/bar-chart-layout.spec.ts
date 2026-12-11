import { expect, test } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Regression: the bar chart wrapper ("bs-chart bs-chart-bar") shared its class with the
// absolutely positioned bar fill, so a default bar chart became a large primary-coloured
// pill that covered neighbouring components (for example the form's "Zapisz" button).
const PROJECT_NAME = "E2E układ wykresu słupkowego";
const ENTITY_OPTION = "Zamówienie · zamowienie";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("bar chart: stays in the page flow in Live Preview and never covers the form", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);
  const inspector = page.getByRole("complementary", { name: "Inspektor" });

  await test.step("model orders and add a form and a bar chart", async () => {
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

    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });
    await page.getByRole("button", { name: "Dodaj Wykres" }).click();
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });
    await inspector.getByRole("combobox", { name: "Grupuj po" }).selectOption("nazwa");
    await inspector.getByRole("combobox", { name: "Agregacja", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    await expectSaved(page);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");
  const chart = main.locator('[data-chart-kind="bar"]');

  await test.step("the form's save button is not covered and records reach the chart", async () => {
    expect(await chart.evaluate((element) => getComputedStyle(element).position)).not.toBe("absolute");
    for (const [name, value] of [["Alfa", "100"], ["Beta", "40"]] as const) {
      await main.getByRole("textbox", { name: "Nazwa" }).fill(name);
      await main.getByRole("spinbutton", { name: "Kwota" }).fill(value);
      const save = main.getByRole("button", { name: "Zapisz", exact: true });
      // A plain click would hit the covering element instead and silently do nothing.
      expect(await save.evaluate((button) => {
        const box = button.getBoundingClientRect();
        return button.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
      })).toBe(true);
      await save.click();
      await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
    }
    await runtime.reload();
    await expect(chart.locator(".bs-chart-sr-only li")).toHaveText([/^Alfa: 100(,00)?$/, /^Beta: 40(,00)?$/]);
    await expect(chart.locator(".bs-chart-bar-fill")).toHaveCount(2);
    const fills = await chart.locator(".bs-chart-bar-fill").evaluateAll((elements) =>
      elements.map((element) => Math.round(element.getBoundingClientRect().width)));
    expect(fills[0]).toBeGreaterThan(fills[1] ?? 0);
  });
});
