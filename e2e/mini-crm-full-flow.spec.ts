import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  activePreviews,
  addCustomerEntity,
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Stage 8 acceptance walk-through in one project, without code: data model with a relation,
// two pages in a nested menu, forms and tables bound to entities, a button bound to a manual
// workflow, a limited role, save and reopen, then Live Preview with CRUD, the relation,
// the workflow action, the role switch and a phone-sized viewport.
// Synthetic data only; the preview database is isolated and removed when Preview stops.
const PROJECT_NAME = "E2E Mini CRM pełny przebieg";
const WORKFLOW_NAME = "Dodaj klienta testowego";
const BUTTON_LABEL = "Dodaj klienta testowego";
const ROLE_LABEL = "Handlowiec";
const ROLE_NAME = "rola_2"; // Identifier the Builder assigns to the second role.
const CUSTOMER = { name: "Klient Syntetyczny", email: "klient@example.test" };
const UPDATED_EMAIL = "klient.zmieniony@example.test";
const WORKFLOW_CUSTOMER = { name: "Klient z workflow", email: "workflow@example.test" };
const TASK = "Zadzwonić do klienta";
const ROLE_TASK = "Wysłać ofertę";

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

test("mini CRM: the full Builder flow is saved, reopened and works in Live Preview, also on a phone", async ({ page, context, request }) => {
  test.setTimeout(180_000);
  await createBlankProject(page, PROJECT_NAME);
  const layers = page.getByRole("list", { name: "Warstwy strony" });

  await test.step("model customers and tasks that point to a customer", async () => {
    await addCustomerEntity(page);
    const model = page.getByRole("region", { name: "Model danych" });
    await model.getByRole("button", { name: "+ Dodaj encję" }).click();
    await model.getByLabel("Nazwa wyświetlana").fill("Zadanie");
    await model.getByLabel("Identyfikator SQL").fill("zadanie");
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const customer = model.getByRole("group", { name: "Pole 2" });
    await customer.getByLabel("Etykieta").fill("Klient");
    await customer.getByLabel("Identyfikator").fill("klient");
    await customer.getByLabel("Typ").selectOption({ label: "Relacja" });
    await customer.getByLabel("Encja docelowa").selectOption({ label: "Klient" });
  });

  await test.step("configure a manual workflow that creates a customer", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Workflow", exact: true }).click();
    await page.getByRole("button", { name: "+ Nowy workflow" }).click();
    const workflow = page.locator(".bs-workflow-card").last();
    await workflow.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_NAME);
    await workflow.getByLabel("Typ nowego kroku").selectOption("create_record");
    await workflow.getByRole("button", { name: "+ Dodaj", exact: true }).click();
    const createRecord = workflow.locator('.bs-workflow-step[data-step-type="create_record"]');
    await createRecord.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_CUSTOMER.name);
    await createRecord.getByRole("textbox", { name: "Email", exact: true }).fill(WORKFLOW_CUSTOMER.email);
    await expectSaved(page);
  });

  await test.step("build the customers page: form, table and a workflow button", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await bindEntity(page, "Klient · klient");
    await page.getByRole("button", { name: "Dodaj Tabela" }).click();
    await bindEntity(page, "Klient · klient");
    await page.getByRole("button", { name: "Dodaj Przycisk" }).click();
    await layers.getByRole("button", { name: /Przycisk Zapisz/ }).click();
    const inspector = inspectorOf(page);
    await inspector.getByLabel("Napis").fill(BUTTON_LABEL);
    await inspector.getByRole("tab", { name: "Akcje" }).click();
    await inspector.getByLabel("Akcja po kliknięciu").selectOption("run_workflow");
    await inspector.locator("#prop-workflow_id").selectOption({ label: WORKFLOW_NAME });
    await expectSaved(page);
  });

  await test.step("add a tasks page under the dashboard in the menu", async () => {
    await page.getByRole("button", { name: "+ Nowa strona" }).click();
    await page.getByLabel("Nazwa strony").fill("Zadania");
    await page.getByRole("button", { name: "Dodaj stronę" }).click();
    await page.getByLabel("Pozycja menu").selectOption({ label: "Pulpit" });
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await bindEntity(page, "Zadanie · zadanie");
    await page.getByRole("button", { name: "Dodaj Tabela" }).click();
    await bindEntity(page, "Zadanie · zadanie");
    await expectSaved(page);
  });

  await test.step("add a role that reads customers and works on tasks", async () => {
    await openTool(page, "Uprawnienia");
    const rolesEditor = page.getByRole("region", { name: "Role i uprawnienia" });
    await rolesEditor.getByRole("button", { name: "+ Dodaj rolę" }).click();
    const roleCard = rolesEditor.locator("article.bs-role-card").nth(1);
    await roleCard.getByLabel("Nazwa wyświetlana").fill(ROLE_LABEL);
    const data = roleCard.getByRole("region", { name: `Uprawnienia danych: ${ROLE_LABEL}` });
    await data.getByRole("group", { name: "Klient" }).getByRole("checkbox", { name: "Odczyt" }).check();
    const tasks = data.getByRole("group", { name: "Zadanie" });
    await tasks.getByRole("checkbox", { name: "Odczyt" }).check();
    await tasks.getByRole("checkbox", { name: "Tworzenie" }).check();
    await expectSaved(page);
  });

  await test.step("reopen the project: model, pages, menu, bindings, workflow and role were saved", async () => {
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);

    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.locator(".bs-data-entities").getByRole("button", { name: /^Zadanie\s*zadanie$/ }).click();
    await expect(model.getByLabel("Identyfikator SQL")).toHaveValue("zadanie");
    const relation = model.getByRole("group", { name: "Pole 2" });
    await expect(relation.getByLabel("Typ")).toHaveValue("relation");
    await expect(relation.getByLabel("Encja docelowa")).toHaveValue("klient");

    await openTool(page, "Builder");
    const canvas = page.getByRole("main", { name: "Canvas" });
    await expect(canvas.getByRole("heading", { name: "Pulpit", level: 1 })).toBeVisible();
    await expect(canvas.getByRole("textbox", { name: "Email" })).toBeVisible();
    await expect(canvas.getByRole("button", { name: BUTTON_LABEL })).toBeVisible();
    await layers.getByRole("button", { name: new RegExp(`Przycisk ${BUTTON_LABEL}`) }).click();
    await inspectorOf(page).getByRole("tab", { name: "Akcje" }).click();
    await expect(inspectorOf(page).locator("#prop-workflow_id").locator("option:checked")).toHaveText(WORKFLOW_NAME);

    await openTool(page, "Uprawnienia");
    const roleCard = page.getByRole("region", { name: "Role i uprawnienia" }).locator("article.bs-role-card").nth(1);
    await expect(roleCard.getByLabel("Nazwa wyświetlana")).toHaveValue(ROLE_LABEL);
    const tasks = roleCard.getByRole("region", { name: `Uprawnienia danych: ${ROLE_LABEL}` }).getByRole("group", { name: "Zadanie" });
    await expect(tasks.getByRole("checkbox", { name: "Tworzenie" })).toBeChecked();
    await openTool(page, "Builder");
  });

  expect(await activePreviews(request)).toHaveLength(0);
  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.setViewportSize({ width: 1280, height: 800 });
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");
  const nav = runtime.getByRole("navigation", { name: "Nawigacja aplikacji" });
  const roleSwitch = runtime.getByRole("combobox", { name: "Testuj jako" });
  const saved = main.getByRole("status").filter({ hasText: "Rekord został zapisany." });
  const openPage = async (title: "Pulpit" | "Zadania") => {
    await nav.getByRole("button", { name: title, exact: true }).click();
    await expect(main.getByRole("heading", { name: title, level: 1 })).toBeVisible();
  };

  await test.step("as the administrator: create, update and re-read a customer", async () => {
    await expect(roleSwitch).toHaveValue("admin");
    await main.getByRole("textbox", { name: "Nazwa" }).fill(CUSTOMER.name);
    await main.getByRole("textbox", { name: "Email" }).fill(CUSTOMER.email);
    await main.getByRole("button", { name: "Zapisz", exact: true }).click();
    await expect(saved).toBeVisible();
    const row = main.getByRole("row").filter({ hasText: CUSTOMER.name });
    await expect(row).toHaveCount(1);

    await row.getByRole("button", { name: /^Edytuj rekord / }).click();
    const editor = main.locator("form.bs-table-row-editor");
    await editor.getByRole("textbox", { name: "Email" }).fill(UPDATED_EMAIL);
    await editor.getByRole("button", { name: "Zapisz zmiany" }).click();
    await expect(editor).toHaveCount(0);
    await runtime.reload();
    await expect(main.getByRole("row").filter({ hasText: CUSTOMER.name }).getByRole("cell", { name: UPDATED_EMAIL })).toBeVisible();
  });

  await test.step("the button runs the workflow, which creates a customer", async () => {
    await main.getByRole("button", { name: BUTTON_LABEL, exact: true }).click();
    await expect(main.getByRole("status").filter({ hasText: "Workflow został uruchomiony." })).toBeVisible();
    await expect(main.getByRole("row").filter({ hasText: WORKFLOW_CUSTOMER.name })).toHaveCount(1);
  });

  await test.step("the nested menu opens the tasks page; a task links to a customer", async () => {
    await openPage("Zadania");
    await main.getByRole("textbox", { name: "Nazwa" }).fill(TASK);
    await main.getByRole("combobox", { name: "Klient", exact: true }).selectOption({ label: CUSTOMER.name });
    await main.getByRole("button", { name: "Zapisz", exact: true }).click();
    await expect(saved).toBeVisible();
    const task = main.getByRole("row").filter({ hasText: TASK });
    await expect(task).toHaveCount(1);
    await expect(task.getByRole("cell", { name: CUSTOMER.name })).toBeVisible();
  });

  await test.step("the limited role reads customers, cannot change them, and can add tasks", async () => {
    await roleSwitch.selectOption({ label: ROLE_LABEL });
    await expect(roleSwitch).toHaveValue(ROLE_NAME);
    await openPage("Pulpit");
    const customerForm = main.locator("form.bs-form");
    await expect(customerForm.getByRole("status")).toHaveText("Bieżąca rola nie może dodawać rekordów: Klient.");
    const customerRow = main.getByRole("row").filter({ hasText: CUSTOMER.name });
    await expect(customerRow).toHaveCount(1);
    await expect(customerRow.getByRole("button", { name: /^Edytuj rekord / })).toHaveCount(0);
    await expect(customerRow.getByRole("button", { name: /^Usuń rekord / })).toHaveCount(0);

    await openPage("Zadania");
    await main.getByRole("textbox", { name: "Nazwa" }).fill(ROLE_TASK);
    await main.getByRole("combobox", { name: "Klient", exact: true }).selectOption({ label: CUSTOMER.name });
    await main.getByRole("button", { name: "Zapisz", exact: true }).click();
    await expect(saved).toBeVisible();
    await expect(main.getByRole("row").filter({ hasText: ROLE_TASK })).toHaveCount(1);
  });

  await test.step("on a phone the menu still navigates and the form fits the screen", async () => {
    await roleSwitch.selectOption("admin");
    await runtime.setViewportSize({ width: 390, height: 844 });
    await openPage("Pulpit");
    await expect(main.getByRole("textbox", { name: "Nazwa" })).toBeVisible();
    await expect(main.getByRole("button", { name: "Zapisz", exact: true })).toBeVisible();
    // The form controls fit inside the 390 px screen, so nothing needs horizontal scrolling.
    for (const control of [
      main.getByRole("textbox", { name: "Nazwa" }),
      main.getByRole("textbox", { name: "Email" }),
      main.getByRole("button", { name: "Zapisz", exact: true }),
      main.getByRole("button", { name: BUTTON_LABEL, exact: true }),
    ]) {
      const box = await control.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.x).toBeGreaterThanOrEqual(0);
      expect(box!.x + box!.width).toBeLessThanOrEqual(390);
    }
    await openPage("Zadania");
    await expect(main.getByRole("row").filter({ hasText: TASK })).toHaveCount(1);
  });

  await test.step("delete the customer as the administrator", async () => {
    await runtime.setViewportSize({ width: 1280, height: 800 });
    await openPage("Pulpit");
    await main.getByRole("row").filter({ hasText: WORKFLOW_CUSTOMER.name }).getByRole("button", { name: /^Usuń rekord / }).click();
    await main.getByRole("button", { name: "Potwierdź" }).click();
    await expect(main.getByRole("row").filter({ hasText: WORKFLOW_CUSTOMER.name })).toHaveCount(0);
    await runtime.reload();
    await expect(main.getByRole("row").filter({ hasText: WORKFLOW_CUSTOMER.name })).toHaveCount(0);
    await expect(main.getByRole("row").filter({ hasText: CUSTOMER.name })).toHaveCount(1);
  });

  expect(runtimeErrors).toEqual([]);
  await runtime.close();
  await page.getByRole("button", { name: "Zatrzymaj", exact: true }).click();
  await expect(page.getByRole("button", { name: "Uruchom Live Preview" })).toBeVisible();
  await expect.poll(() => activePreviews(request)).toHaveLength(0);
});
