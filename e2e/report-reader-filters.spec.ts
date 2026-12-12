import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Stage 11 (#261): reader text ("zawiera") and number-range (od/do) filters of a grouped
// report, configured in the Builder Inspector and used in Live Preview. The #240 backend
// validates and parameterises the values. Synthetic data only, in the isolated Preview DB.
const PROJECT_NAME = "E2E filtry czytelnika raportu";
const ENTITY_OPTION = "Zamówienie · zamowienie";
const REPORT_TITLE = "Sprzedaż według nazwy";
const ORDERS = [
  { name: "Alfa Serwis", amount: "10" },
  { name: "alfa sklep", amount: "50" },
  { name: "Beta", amount: "100.5" },
  { name: "Gamma 50%", amount: "0" },
];

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

async function selectComponent(page: Page, name: RegExp): Promise<Locator> {
  await page.getByRole("list", { name: "Warstwy strony" }).getByRole("button", { name }).click();
  return page.getByRole("complementary", { name: "Inspektor" });
}

interface SavedReport {
  revision: number;
  props: Record<string, unknown>;
}

async function savedReport(page: Page): Promise<SavedReport> {
  const list = await page.request.get("/api/projects?limit=500");
  expect(list.ok()).toBe(true);
  const matches = (await list.json() as { projects: { id: string; name: string }[] }).projects.filter((item) => item.name === PROJECT_NAME);
  expect(matches).toHaveLength(1);
  const detail = await page.request.get(`/api/projects/${encodeURIComponent(matches[0]!.id)}`);
  expect(detail.ok()).toBe(true);
  type Node = { type: string; props?: Record<string, unknown>; children?: Node[] };
  const body = await detail.json() as { project: { revision: number }; blueprint: { pages: { root: Node }[] } };
  const find = (node: Node): Node | undefined => node.type === "report" ? node : (node.children ?? []).map(find).find(Boolean);
  const report = body.blueprint.pages.map((page) => find(page.root)).find(Boolean);
  expect(report).toBeDefined();
  return { revision: body.project.revision, props: report!.props ?? {} };
}

test("report: reader text and number-range filters from the Inspector work in Live Preview", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);

  await test.step("model orders with a name, an amount and a date", async () => {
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
    const date = model.getByRole("group", { name: "Pole 3" });
    await date.getByLabel("Etykieta").fill("Data");
    await date.getByLabel("Identyfikator").fill("data");
    await date.getByLabel("Typ").selectOption({ label: "Data" });
  });

  await test.step("bind the reader filters in the Inspector, offering only matching field types", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    const formInspector = await selectComponent(page, /^Formularz\b/);
    await formInspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await formInspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });

    await page.getByRole("button", { name: "Dodaj Raport grupowany" }).click();
    const inspector = await selectComponent(page, /^Raport grupowany\b/);
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: ENTITY_OPTION });
    await inspector.getByRole("combobox", { name: "Grupuj po", exact: true }).selectOption("nazwa");
    await inspector.getByRole("combobox", { name: "Agregacja", exact: true }).selectOption("sum");
    await inspector.getByRole("combobox", { name: "Pole wartości", exact: true }).selectOption("kwota");
    await inspector.getByRole("checkbox", { name: "Pokaż wiersz podsumowania" }).check();

    const textField = inspector.getByRole("combobox", { name: "Pole globalnego filtra tekstu", exact: true });
    const numberField = inspector.getByRole("combobox", { name: "Pole globalnego zakresu liczb", exact: true });
    const optionValues = async (select: Locator) => (await select.locator("option").evaluateAll(
      (options) => options.map((option) => (option as HTMLOptionElement).value),
    )).filter(Boolean);
    expect(await optionValues(textField)).toEqual(["nazwa"]);
    expect(await optionValues(numberField)).toEqual(["kwota"]);
    // The Inspector has no free-form query or SQL input for these filters.
    await textField.selectOption("nazwa");
    await numberField.selectOption("kwota");
    await expect(inspector.getByLabel("Podgląd warunku: Pole globalnego filtra tekstu"))
      .toContainText("Nazwa zawiera „tekst czytelnika” (bez rozróżniania wielkości liter)");
    await expect(inspector.getByLabel("Podgląd warunku: Pole globalnego zakresu liczb"))
      .toContainText("Kwota ≥ „od” i ≤ „do” (granice włącznie, jedną można pominąć)");
    await expect(inspector.getByText("dostępny limit filtrów ręcznych wynosi 9")).toBeVisible();

    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByRole("textbox", { name: "Tytuł raportu" }).fill(REPORT_TITLE);
    await expectSaved(page);
    await expect.poll(async () => (await savedReport(page)).props.title).toBe(REPORT_TITLE);
    const saved = await savedReport(page);
    expect(saved.props).toMatchObject({ global_text_field: "nazwa", global_number_field: "kwota" });
  });

  await test.step("a reader field changed to a wrong type is a blocking validation error until fixed", async () => {
    // Builder drafts autosave as they are; the Studio validator ("Sprawdź Blueprint")
    // and publishing are the gate for an invalid Blueprint.
    const inspector = page.getByRole("complementary", { name: "Inspektor" });
    const checkBlueprint = async () => {
      const validated = page.waitForResponse(
        (response) => response.url().endsWith("/api/blueprint/validate") && response.request().method() === "POST",
      );
      await page.getByRole("button", { name: "Sprawdź Blueprint" }).click();
      expect((await validated).ok()).toBe(true);
    };
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.locator(".bs-data-entities").getByRole("button", { name: /^Zamówienie\s*zamowienie$/ }).click();
    const amount = model.getByRole("group", { name: "Pole 2" });
    await amount.getByLabel("Typ").selectOption({ label: "Tekst" });
    await openTool(page, "Builder");
    await checkBlueprint();
    const errors = inspector.getByRole("status").filter({ hasText: "Błędy do poprawienia:" });
    await expect(errors).toContainText("global_number_field");
    await expect(errors).toContainText("Wskaż pole tej encji o zgodnym typie");
    await expect(errors).not.toContainText("global_text_field");

    await openTool(page, "Dane");
    await amount.getByLabel("Typ").selectOption({ label: "Liczba dziesiętna" });
    await openTool(page, "Builder");
    await checkBlueprint();
    await expect(inspector.getByText("global_number_field")).toHaveCount(0);
    await expect(inspector.getByRole("status").filter({ hasText: "Błędy do poprawienia:" })).toHaveCount(0);
    await expectSaved(page);
    await expect.poll(async () => (await savedReport(page)).props).toMatchObject({ global_number_field: "kwota" });
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  const analyticsQueries: string[] = [];
  runtime.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.endsWith("/api/runtime/analytics/zamowienie")) analyticsQueries.push(decodeURIComponent(url.search));
  });
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");

  await test.step("enter known synthetic orders through the form", async () => {
    for (const order of ORDERS) {
      await main.getByRole("textbox", { name: "Nazwa", exact: true }).fill(order.name);
      await main.getByRole("spinbutton", { name: "Kwota", exact: true }).fill(order.amount);
      const [response] = await Promise.all([
        runtime.waitForResponse((candidate) => candidate.request().method() === "POST"
          && new URL(candidate.url()).pathname.endsWith("/api/runtime/zamowienie")),
        main.getByRole("button", { name: "Zapisz", exact: true }).click(),
      ]);
      expect(response.ok()).toBe(true);
    }
    await runtime.reload();
  });

  const report = main.getByRole("region", { name: REPORT_TITLE });
  const filters = report.getByRole("group", { name: `Filtry raportu ${REPORT_TITLE}` });
  const text = filters.getByRole("searchbox", { name: "Nazwa: zawiera" });
  const min = filters.getByRole("spinbutton", { name: "Kwota: od" });
  const max = filters.getByRole("spinbutton", { name: "Kwota: do" });
  const groups = async () => (await report.getByRole("table", { name: REPORT_TITLE, exact: true })
    .locator("tbody th").allInnerTexts()).sort();
  const expectGroups = async (expected: string[]) => {
    await expect.poll(groups).toEqual([...expected].sort());
  };

  await test.step("without values the report shows every order", async () => {
    await expectGroups(["Alfa Serwis", "alfa sklep", "Beta", "Gamma 50%"]);
    await expect(filters.getByRole("button", { name: "Wyczyść filtry" })).toBeDisabled();
  });

  await test.step("text contains is case-insensitive and treats % literally", async () => {
    await text.fill("ALFA");
    await expectGroups(["Alfa Serwis", "alfa sklep"]);
    expect(analyticsQueries.some((query) => query.includes("contains") && query.includes("ALFA"))).toBe(true);
    await text.fill("%");
    await expectGroups(["Gamma 50%"]);
    await text.fill("   ");
    await expectGroups(["Alfa Serwis", "alfa sklep", "Beta", "Gamma 50%"]);
    await text.fill("");
  });

  await test.step("number range bounds are inclusive and either one may be empty", async () => {
    await min.fill("10");
    await max.fill("50");
    await expectGroups(["Alfa Serwis", "alfa sklep"]);
    await expect(report.locator("tfoot")).toContainText(/60/);
    await max.fill("");
    await expectGroups(["alfa sklep", "Beta", "Alfa Serwis"]);
    await min.fill("");
    await max.fill("0");
    await expectGroups(["Gamma 50%"]);
    await min.fill("100.5");
    await max.fill("100.5");
    await expectGroups(["Beta"]);
    expect(analyticsQueries.some((query) => query.includes("gte") && query.includes("lte"))).toBe(true);
  });

  await test.step("a lower bound above the upper bound is refused without filtering", async () => {
    await min.fill("60");
    await max.fill("20");
    await expect(filters.getByRole("alert")).toContainText("Wartość „od” nie może być większa niż „do”. Filtry nie zostały zastosowane.");
    await expectGroups(["Alfa Serwis", "alfa sklep", "Beta", "Gamma 50%"]);
  });

  await test.step("text and range combine, and a new schedule pins the values", async () => {
    await min.fill("20");
    await max.fill("");
    await text.fill("alfa");
    await expectGroups(["alfa sklep"]);
    await main.getByRole("button", { name: "Zarządzaj harmonogramami" }).click();
    const schedules = main.locator(".bs-report-schedule-content");
    await expect(schedules.getByText("Zapiszemy bieżące filtry raportu: Nazwa zawiera „alfa”; Kwota od 20.")).toBeVisible();
    await schedules.getByLabel("Codziennie o").fill("06:00");
    await schedules.getByLabel("Strefa czasowa (IANA)").fill("UTC");
    await schedules.getByRole("button", { name: "Dodaj harmonogram" }).click();
    await expect(schedules.getByText("Harmonogram został dodany.")).toBeVisible();
    const summary = schedules.locator(".bs-report-schedule-list > li .bs-report-schedule-summary");
    await expect(summary).toHaveCount(1);
    await expect(summary).toContainText("Tekst: „alfa”");
    await expect(summary).toContainText("Zakres: od 20");
  });

  await test.step("clearing the filters brings every order back", async () => {
    await filters.getByRole("button", { name: "Wyczyść filtry" }).click();
    await expect(text).toHaveValue("");
    await expect(min).toHaveValue("");
    await expectGroups(["Alfa Serwis", "alfa sklep", "Beta", "Gamma 50%"]);
  });

  expect(runtimeErrors).toEqual([]);
});
