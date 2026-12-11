import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Synthetic data only: the orders exist only in the isolated Live Preview database. The
// expected numbers below are computed by hand from these four records:
// all: sum 200, count 4, max 100; "Wygrane": sum 80, count 2, max 50; "Przegrane": none.
const PROJECT_NAME = "E2E metryki wyliczane";
const ENTITY_OPTION = "Zamówienie · zamowienie";
const FILTER_LABEL = "Filtr statusu";
const AVERAGE_LABEL = "Średnie zamówienie";
const SHARE_LABEL = "Udział największego";
const ORDERS = [
  { name: "Alfa", amount: "100", status: "Nowe" },
  { name: "Alfa", amount: "50", status: "Wygrane" },
  { name: "Beta", amount: "30", status: "Wygrane" },
  { name: "Beta", amount: "20", status: "Nowe" },
];

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

async function selectComponent(page: Page, name: RegExp, index = 0): Promise<Locator> {
  await page.getByRole("list", { name: "Warstwy strony" }).getByRole("button", { name }).nth(index).click();
  return page.getByRole("complementary", { name: "Inspektor" });
}

async function bindEntity(inspector: Locator): Promise<void> {
  await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
  await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });
}

async function configureFormula(
  page: Page,
  label: string,
  operator: string,
  left: [string, string?],
  right: [string, string?],
  scale: string,
): Promise<void> {
  await page.getByRole("button", { name: "Dodaj Wskaźnik" }).click();
  const inspector = await selectComponent(page, /^Wskaźnik\b/, -1);
  await bindEntity(inspector);
  await inspector.getByRole("combobox", { name: "Źródło wartości", exact: true }).selectOption({ label: "Formuła z dwóch agregatów" });
  await inspector.getByRole("combobox", { name: "Działanie", exact: true }).selectOption({ label: operator });
  await inspector.getByRole("combobox", { name: "Lewy agregat", exact: true }).selectOption(left[0]);
  if (left[1]) await inspector.getByRole("combobox", { name: "Lewe pole wartości", exact: true }).selectOption(left[1]);
  await inspector.getByRole("combobox", { name: "Prawy agregat", exact: true }).selectOption(right[0]);
  if (right[1]) await inspector.getByRole("combobox", { name: "Prawe pole wartości", exact: true }).selectOption(right[1]);
  await inspector.getByRole("spinbutton", { name: "Miejsca po przecinku", exact: true }).fill(scale);
  await inspector.getByRole("combobox", { name: "Globalny filtr wyboru" }).selectOption({ index: 1 });
  await expect(inspector.getByRole("checkbox", { name: "Porównaj z poprzednim okresem" })).toHaveCount(0);
  await expect(inspector.getByRole("combobox", { name: "Agregat", exact: true })).toHaveCount(0);
  await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
  await inspector.getByRole("textbox", { name: "Opis", exact: true }).fill(label);
}

test("computed metrics: a no-code formula KPI is computed on the server and follows the global filter", async ({ page, context }) => {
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
    await status.getByLabel("Dozwolone wartości (oddziel przecinkami)").fill("Nowe, Wygrane, Przegrane");
  });

  await test.step("configure two formula KPIs in the Inspector without code", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();

    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await bindEntity(await selectComponent(page, /^Formularz\b/));

    await page.getByRole("button", { name: "Dodaj Filtr wyboru" }).click();
    const inspector = await selectComponent(page, /^Filtr wyboru\b/);
    await bindEntity(inspector);
    await inspector.getByRole("combobox", { name: "Pole wyboru", exact: true }).selectOption("status");
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByLabel("Etykieta", { exact: true }).fill(FILTER_LABEL);

    await configureFormula(page, AVERAGE_LABEL, "Dzielenie (A ÷ B)", ["sum", "kwota"], ["count"], "2");
    await configureFormula(page, SHARE_LABEL, "Procent (A ÷ B × 100)", ["max", "kwota"], ["sum", "kwota"], "1");
    await expectSaved(page);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  const formulaRequests: URL[] = [];
  runtime.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.endsWith("/api/runtime/analytics/zamowienie/formula")) formulaRequests.push(url);
  });
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");
  const saved = main.getByRole("status").filter({ hasText: "Rekord został zapisany." });

  await test.step("enter known synthetic orders through the form", async () => {
    for (const order of ORDERS) {
      await main.getByRole("textbox", { name: "Nazwa" }).fill(order.name);
      await main.getByRole("spinbutton", { name: "Kwota" }).fill(order.amount);
      await main.getByRole("combobox", { name: "Status", exact: true }).selectOption(order.status);
      const [response] = await Promise.all([
        runtime.waitForResponse((candidate) => candidate.request().method() === "POST"
          && new URL(candidate.url()).pathname.endsWith("/api/runtime/zamowienie")),
        main.getByRole("button", { name: "Zapisz", exact: true }).click(),
      ]);
      expect(response.ok()).toBe(true);
      await expect(saved).toBeVisible();
    }
    await runtime.reload();
  });

  const average = main.locator(".bs-node.bs-stat").filter({ hasText: AVERAGE_LABEL });
  const share = main.locator(".bs-node.bs-stat").filter({ hasText: SHARE_LABEL });
  const filter = main.getByRole("combobox", { name: FILTER_LABEL });

  await test.step("both formulas use server aggregates over all orders", async () => {
    await expect(average.locator(".bs-stat-value")).toHaveText("50,00");
    await expect(share.locator(".bs-stat-value")).toHaveText("50,0%");
    const request = formulaRequests.find((url) => url.searchParams.get("operator") === "divide");
    expect(request?.searchParams.get("left_aggregate")).toBe("sum");
    expect(request?.searchParams.get("left_field")).toBe("kwota");
    expect(request?.searchParams.get("right_aggregate")).toBe("count");
    expect(request?.searchParams.get("scale")).toBe("2");
  });

  await test.step("the global filter applies to both operands", async () => {
    await filter.selectOption({ label: "Wygrane" });
    await expect(average.locator(".bs-stat-value")).toHaveText("40,00");
    await expect(share.locator(".bs-stat-value")).toHaveText("62,5%");
  });

  await test.step("a zero divisor is explained instead of showing a number", async () => {
    await filter.selectOption({ label: "Przegrane" });
    await expect(average.locator(".bs-stat-value")).toHaveText("—");
    await expect(average.getByRole("status")).toHaveText("Nie można obliczyć: dzielnik wynosi zero.");
    await expect(share.locator(".bs-stat-value")).toHaveText("—");
  });

  expect(runtimeErrors).toEqual([]);
});
