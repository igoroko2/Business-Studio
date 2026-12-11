import { expect, test, type Locator, type Page } from "@playwright/test";

import { createBlankProject, expectSaved, openTool, startLivePreview, stopLeftoverPreviews } from "./support";

// Stage 13.1: the pilot of a service-and-trade company built only through the Builder.
// It starts from the CRM template and adds what the template lacks for the pilot:
// products with stock, service orders linked to a company and a product, pages in the
// menu, an event workflow that opens a CRM activity for every new order, and two pilot
// roles (warehouse clerk, service technician). Nothing edits the Blueprint as JSON.
// Synthetic data only; the preview database is isolated and removed when Preview stops.
const PROJECT_NAME = "E2E Pilotaż firmy usługowo-handlowej";
const WORKFLOW_NAME = "Aktywność dla nowego zlecenia";
const ACTIVITY_SUBJECT = "Zaplanować wizytę serwisową";
const COMPANY = "Syntetyczna Firma Pilotaż";
const PRODUCT = "Pompa ciepła PC-8 (syntetyczna)";
const CLERK_PRODUCT = "Filtr wody FW-2 (syntetyczny)";
const ORDER = "Przegląd pompy — zlecenie 1";
const TECH_ORDER = "Naprawa sterownika — zlecenie 2";
const MANAGER = "CRM — kierownik";
const CLERK = "Magazynier";
const TECHNICIAN = "Serwisant";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

function inspectorOf(page: Page): Locator {
  return page.getByRole("complementary", { name: "Inspektor" });
}

async function bindEntity(page: Page, option: string): Promise<void> {
  const inspector = inspectorOf(page);
  await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
  await inspector.getByLabel("Encja źródłowa").selectOption({ label: option });
}

async function addField(model: Locator, position: number, label: string, name: string, type: string): Promise<Locator> {
  await model.getByRole("button", { name: "+ Dodaj pole" }).click();
  const field = model.getByRole("group", { name: `Pole ${position}` });
  await field.getByLabel("Etykieta").fill(label);
  await field.getByLabel("Identyfikator").fill(name);
  await field.getByLabel("Typ").selectOption({ label: type });
  return field;
}

async function addEntity(model: Locator, label: string, name: string): Promise<void> {
  await model.getByRole("button", { name: "+ Dodaj encję" }).click();
  await model.getByLabel("Nazwa wyświetlana").fill(label);
  await model.getByLabel("Identyfikator SQL").fill(name);
}

async function addPage(page: Page, title: string, entityOption: string): Promise<void> {
  await page.getByRole("button", { name: "+ Nowa strona" }).click();
  await page.getByLabel("Nazwa strony").fill(title);
  await page.getByRole("button", { name: "Dodaj stronę" }).click();
  await page.getByRole("button", { name: "Dodaj Formularz" }).click();
  await bindEntity(page, entityOption);
  await page.getByRole("button", { name: "Dodaj Tabela" }).click();
  await bindEntity(page, entityOption);
  await expectSaved(page);
}

async function addRole(page: Page, label: string, grants: Record<string, string[]>): Promise<void> {
  const rolesEditor = page.getByRole("region", { name: "Role i uprawnienia" });
  await rolesEditor.getByRole("button", { name: "+ Dodaj rolę" }).click();
  const roleCard = rolesEditor.locator("article.bs-role-card").last();
  await roleCard.getByLabel("Nazwa wyświetlana").fill(label);
  const data = roleCard.getByRole("region", { name: `Uprawnienia danych: ${label}` });
  for (const [entity, actions] of Object.entries(grants)) {
    for (const action of actions) {
      await data.getByRole("group", { name: entity, exact: true }).getByRole("checkbox", { name: action }).check();
    }
  }
  await expectSaved(page);
}

test("pilot: a service company app is built from the CRM template in the Builder and works per role in Live Preview", async ({ page, context }) => {
  test.setTimeout(240_000);

  await test.step("create the project from the CRM template", async () => {
    await createBlankProject(page, "E2E projekt przed pilotażem");
    await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
    await page.getByRole("dialog", { name: "Nowy projekt" }).getByRole("button", { name: "Utwórz z szablonu" }).click();
    const dialog = page.getByRole("dialog", { name: "Utwórz projekt z szablonu" });
    await dialog.locator(".bs-template-list").getByText("CRM dla firmy usługowej").click();
    await dialog.getByLabel("Nazwa nowego projektu").fill(PROJECT_NAME);
    await dialog.getByRole("button", { name: "Utwórz projekt" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
    await expectSaved(page);
  });

  await test.step("model products with price and stock, and service orders", async () => {
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await addEntity(model, "Produkt", "produkt");
    const price = await addField(model, 2, "Cena netto", "cena", "Liczba dziesiętna");
    await price.getByLabel("Minimum").fill("0");
    const stock = await addField(model, 3, "Stan magazynowy", "stan", "Liczba całkowita");
    await stock.getByLabel("Minimum").fill("0");

    await addEntity(model, "Zlecenie serwisowe", "zlecenie");
    const company = await addField(model, 2, "Firma", "firma", "Relacja");
    await company.getByLabel("Encja docelowa").selectOption({ label: "Firma" });
    const product = await addField(model, 3, "Produkt", "produkt", "Relacja");
    await product.getByLabel("Encja docelowa").selectOption({ label: "Produkt" });
    const status = await addField(model, 4, "Status zlecenia", "status", "Lista wyboru");
    await status.getByLabel("Dozwolone wartości (oddziel przecinkami)").fill("Nowe, W realizacji, Zakończone");
    await expectSaved(page);
  });

  await test.step("an event workflow opens a CRM activity for the order's company", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Workflow", exact: true }).click();
    await page.getByRole("button", { name: "+ Nowy workflow" }).click();
    const workflow = page.locator(".bs-workflow-card").last();
    await workflow.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_NAME);
    await workflow.getByLabel("Wyzwalacz").selectOption("record.created");
    await workflow.getByLabel("Encja zdarzenia").selectOption({ label: "Zlecenie serwisowe" });
    await workflow.getByLabel("Typ nowego kroku").selectOption("create_record");
    await workflow.getByRole("button", { name: "+ Dodaj", exact: true }).click();
    const step = workflow.locator('.bs-workflow-step[data-step-type="create_record"]');
    await step.getByRole("combobox", { name: "Encja", exact: true }).selectOption({ label: "Aktywność" });
    await step.getByRole("textbox", { name: "Temat", exact: true }).fill(ACTIVITY_SUBJECT);
    const companyValue = step.locator(".bs-workflow-value").filter({ has: page.getByRole("spinbutton", { name: "Firma", exact: true }) });
    await companyValue.getByRole("checkbox", { name: "Wartość z danych" }).check();
    await step.getByLabel("Firma — wybierz referencję").selectOption({ label: "Wyzwalacz: pole rekordu „firma”" });
    await expectSaved(page);
  });

  await test.step("add the warehouse and service order pages to the menu", async () => {
    await openTool(page, "Builder");
    await addPage(page, "Magazyn", "Produkt · produkt");
    await addPage(page, "Zlecenia serwisowe", "Zlecenie serwisowe · zlecenie");
  });

  await test.step("the template's manager role gets the pilot pages and data", async () => {
    // The template starts with an Administrator (all pages), then the CRM roles. The CRM
    // roles list their own pages, so pages and entities added later stay hidden from them
    // until granted.
    await openTool(page, "Uprawnienia");
    const roleCards = page.getByRole("region", { name: "Role i uprawnienia" }).locator("article.bs-role-card");
    await expect(roleCards.first().getByLabel("Nazwa wyświetlana")).toHaveValue("Administrator");
    const manager = roleCards.nth(1);
    await expect(manager.getByLabel("Nazwa wyświetlana")).toHaveValue(MANAGER);
    const pages = manager.getByRole("region", { name: `Dostęp do stron: ${MANAGER}` });
    await pages.getByRole("checkbox", { name: "Magazyn", exact: true }).check();
    await pages.getByRole("checkbox", { name: "Zlecenia serwisowe", exact: true }).check();
    const data = manager.getByRole("region", { name: `Uprawnienia danych: ${MANAGER}` });
    for (const entity of ["Produkt", "Zlecenie serwisowe"]) {
      for (const action of ["Odczyt", "Tworzenie", "Zmiana", "Usuwanie"]) {
        await data.getByRole("group", { name: entity, exact: true }).getByRole("checkbox", { name: action }).check();
      }
    }
    await expectSaved(page);
  });

  await test.step("add the warehouse clerk and service technician roles", async () => {
    await addRole(page, CLERK, {
      Produkt: ["Odczyt", "Tworzenie", "Zmiana"],
      "Zlecenie serwisowe": ["Odczyt"],
      Firma: ["Odczyt"],
    });
    await addRole(page, TECHNICIAN, {
      Produkt: ["Odczyt"],
      "Zlecenie serwisowe": ["Odczyt", "Tworzenie", "Zmiana"],
      Firma: ["Odczyt"],
    });
  });

  await test.step("reopen the project: entities, workflow, pages and roles were saved", async () => {
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.locator(".bs-data-entities").getByRole("button", { name: /^Zlecenie serwisowe\s*zlecenie$/ }).click();
    await expect(model.getByRole("group", { name: "Pole 3" }).getByLabel("Encja docelowa")).toHaveValue("produkt");
    await expect(model.getByRole("group", { name: "Pole 4" }).getByLabel("Dozwolone wartości (oddziel przecinkami)"))
      .toHaveValue("Nowe, W realizacji, Zakończone");
    await openTool(page, "Uprawnienia");
    const technician = page.getByRole("region", { name: "Role i uprawnienia" }).locator("article.bs-role-card").last();
    await expect(technician.getByLabel("Nazwa wyświetlana")).toHaveValue(TECHNICIAN);
    await expect(technician.getByRole("region", { name: `Uprawnienia danych: ${TECHNICIAN}` })
      .getByRole("group", { name: "Zlecenie serwisowe", exact: true }).getByRole("checkbox", { name: "Tworzenie" })).toBeChecked();
    await openTool(page, "Builder");
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");
  const nav = runtime.getByRole("navigation", { name: "Nawigacja aplikacji" });
  const roleSwitch = runtime.getByRole("combobox", { name: "Testuj jako" });
  const saved = main.getByRole("status").filter({ hasText: "Rekord został zapisany." });
  const openPage = async (title: string) => {
    await nav.getByRole("button", { name: title, exact: true }).click();
    await expect(main.getByRole("heading", { name: title, level: 1 })).toBeVisible();
  };
  const save = async () => {
    await main.locator("form.bs-form").getByRole("button").last().click();
    await expect(saved).toBeVisible();
  };

  await test.step("the menu holds the template pages and the pilot pages", async () => {
    for (const title of ["Pulpit CRM", "Firmy", "Aktywności i zadania", "Magazyn", "Zlecenia serwisowe"]) {
      await expect(nav.getByRole("button", { name: title, exact: true })).toBeVisible();
    }
  });

  await test.step("as the template's manager: a company, a product and a service order", async () => {
    // Live Preview starts as the template's Administrator; switch to the manager.
    await expect(roleSwitch.locator("option:checked")).toHaveText("Administrator");
    await roleSwitch.selectOption({ label: MANAGER });
    await expect(roleSwitch.locator("option:checked")).toHaveText(MANAGER);
    await openPage("Firmy");
    await main.getByRole("textbox", { name: "Nazwa firmy" }).fill(COMPANY);
    await main.getByRole("button", { name: "Dodaj firmę", exact: true }).click();
    await expect(saved).toBeVisible();

    await openPage("Magazyn");
    await main.getByRole("textbox", { name: "Nazwa" }).fill(PRODUCT);
    await main.getByRole("spinbutton", { name: "Cena netto" }).fill("12499.90");
    await main.getByRole("spinbutton", { name: "Stan magazynowy" }).fill("4");
    await save();
    const productRow = main.getByRole("row").filter({ hasText: PRODUCT });
    await expect(productRow).toHaveCount(1);
    await expect(productRow).toContainText(/12[\s ]?499[.,]9/);

    await openPage("Zlecenia serwisowe");
    await main.getByRole("textbox", { name: "Nazwa" }).fill(ORDER);
    await main.getByRole("combobox", { name: "Firma", exact: true }).selectOption({ label: COMPANY });
    await main.getByRole("combobox", { name: "Produkt", exact: true }).selectOption({ label: PRODUCT });
    await main.getByRole("combobox", { name: "Status zlecenia" }).selectOption("Nowe");
    await save();
    const orderRow = main.getByRole("row").filter({ hasText: ORDER });
    await expect(orderRow.getByRole("cell", { name: COMPANY })).toBeVisible();
    await expect(orderRow.getByRole("cell", { name: PRODUCT })).toBeVisible();
  });

  await test.step("the workflow opened an activity for the order's company", async () => {
    await openPage("Aktywności i zadania");
    await expect.poll(async () => {
      await runtime.reload();
      await nav.getByRole("button", { name: "Aktywności i zadania", exact: true }).click();
      return main.getByRole("row").filter({ hasText: ACTIVITY_SUBJECT }).count();
    }, { timeout: 30_000 }).toBe(1);
    await expect(main.getByRole("row").filter({ hasText: ACTIVITY_SUBJECT }).getByRole("cell", { name: COMPANY })).toBeVisible();
  });

  await test.step("the warehouse clerk adds products and only reads service orders", async () => {
    await roleSwitch.selectOption({ label: CLERK });
    await openPage("Magazyn");
    await main.getByRole("textbox", { name: "Nazwa" }).fill(CLERK_PRODUCT);
    await main.getByRole("spinbutton", { name: "Cena netto" }).fill("89");
    await main.getByRole("spinbutton", { name: "Stan magazynowy" }).fill("40");
    await save();
    await expect(main.getByRole("row").filter({ hasText: CLERK_PRODUCT })).toHaveCount(1);

    await openPage("Zlecenia serwisowe");
    await expect(main.locator("form.bs-form p.bs-form-readonly"))
      .toHaveText("Bieżąca rola nie może dodawać rekordów: Zlecenie serwisowe.");
    const orderRow = main.getByRole("row").filter({ hasText: ORDER });
    await expect(orderRow).toHaveCount(1);
    await expect(orderRow.getByRole("button", { name: /^Edytuj rekord / })).toHaveCount(0);
    await expect(orderRow.getByRole("button", { name: /^Usuń rekord / })).toHaveCount(0);
  });

  await test.step("the service technician adds an order and only reads products", async () => {
    await roleSwitch.selectOption({ label: TECHNICIAN });
    await openPage("Magazyn");
    await expect(main.locator("form.bs-form p.bs-form-readonly"))
      .toHaveText("Bieżąca rola nie może dodawać rekordów: Produkt.");
    await expect(main.getByRole("row").filter({ hasText: CLERK_PRODUCT })).toHaveCount(1);
    await expect(main.getByRole("row").filter({ hasText: PRODUCT }).getByRole("button", { name: /^Edytuj rekord / })).toHaveCount(0);

    await openPage("Zlecenia serwisowe");
    await main.getByRole("textbox", { name: "Nazwa" }).fill(TECH_ORDER);
    await main.getByRole("combobox", { name: "Firma", exact: true }).selectOption({ label: COMPANY });
    await main.getByRole("combobox", { name: "Produkt", exact: true }).selectOption({ label: CLERK_PRODUCT });
    await main.getByRole("combobox", { name: "Status zlecenia" }).selectOption("W realizacji");
    await save();
    await expect(main.getByRole("row").filter({ hasText: TECH_ORDER }).getByRole("cell", { name: CLERK_PRODUCT })).toBeVisible();
  });

  expect(runtimeErrors).toEqual([]);
  await runtime.close();
});
