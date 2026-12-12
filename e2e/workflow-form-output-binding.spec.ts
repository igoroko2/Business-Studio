import { expect, test } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

const PROJECT_NAME = "E2E workflow form defaults";
const OTHER_PROJECT_NAME = "E2E unrelated workflow project";
const WORKFLOW_NAME = "E2E uzupełnij formularz";
const NAME_OUTPUT = "name_result";
const EMAIL_OUTPUT = "email_result";
const COMPANY_ID_OUTPUT = "company_id_result";
const NAME_PARAMETER = "customer_name";
const EMAIL_PARAMETER = "customer_email";
const MANUAL_NAME = "Wpisane ręcznie";
const FIRST_WORKFLOW_NAME = "Pierwsza wartość z workflow";
const FIRST_WORKFLOW_EMAIL = "first@example.test";
const SECOND_WORKFLOW_NAME = "Druga wartość z workflow";
const SECOND_WORKFLOW_EMAIL = "second@example.test";
const COMPANY_NAME = "Firma dostępna dla roli";
const BUTTON_LABEL = "Uzupełnij z workflow";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("workflow outputs update untouched form fields and preserve manual edits", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);

  await test.step("create a synthetic customer entity", async () => {
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.getByRole("button", { name: "+ Dodaj encję" }).click();
    await model.getByLabel("Nazwa wyświetlana").fill("Klient");
    await model.getByLabel("Identyfikator SQL").fill("klient");

    const nameField = model.getByRole("group", { name: "Pole 1" });
    await nameField.getByLabel("Etykieta").fill("Nazwa");
    await nameField.getByLabel("Identyfikator").fill("nazwa");
    await nameField.getByLabel("Wymagane").check();
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const emailField = model.getByRole("group", { name: "Pole 2" });
    await emailField.getByLabel("Etykieta").fill("Email");
    await emailField.getByLabel("Identyfikator").fill("email");
    await emailField.getByLabel("Typ").selectOption({ label: "E-mail" });

    await model.getByRole("button", { name: "+ Dodaj encję" }).click();
    await model.getByLabel("Nazwa wyświetlana").fill("Firma");
    await model.getByLabel("Identyfikator SQL").fill("firma");
    const companyNameField = model.getByRole("group", { name: "Pole 1" });
    await companyNameField.getByLabel("Etykieta").fill("Nazwa firmy");
    await companyNameField.getByLabel("Identyfikator").fill("nazwa_firmy");
    await model.getByLabel("Pole nazwy rekordu").selectOption("nazwa_firmy");

    await model.locator("#bs-model-entity-0").click();
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const companyRelationField = model.getByRole("group", { name: "Pole 3" });
    await companyRelationField.getByLabel("Etykieta").fill("Firma");
    await companyRelationField.getByLabel("Identyfikator").fill("firma_id");
    await companyRelationField.getByLabel("Typ").selectOption({ label: "Relacja" });
    await companyRelationField.getByLabel("Encja docelowa").selectOption("firma");
    await expectSaved(page);
  });

  await test.step("configure a workflow with two text outputs", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" })
      .getByRole("button", { name: "Workflow", exact: true }).click();
    await page.getByRole("button", { name: "+ Nowy workflow" }).click();

    const workflow = page.locator(".bs-workflow-card").last();
    await workflow.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_NAME);

    const parameters = workflow.locator(".bs-workflow-parameters").first();
    await parameters.getByRole("button", { name: "+ Dodaj parametr" }).click();
    await parameters.getByLabel("Nazwa techniczna").nth(0).fill(NAME_PARAMETER);
    await parameters.getByLabel("Etykieta").nth(0).fill("Nazwa wynikowa");
    await parameters.getByLabel("Nazwa techniczna").nth(1).fill(EMAIL_PARAMETER);
    await parameters.getByLabel("Etykieta").nth(1).fill("Email wynikowy");

    const steps = workflow.locator('.bs-workflow-step[data-step-type="set_variable"]');
    const nameStep = steps.first();
    await nameStep.getByLabel("Nazwa zmiennej").fill(NAME_OUTPUT);
    await nameStep.getByLabel("Wartość — typ wartości").selectOption("reference");
    await nameStep.getByLabel("Wartość — wybierz referencję").selectOption(`trigger.params.${NAME_PARAMETER}`);

    await workflow.getByLabel("Typ nowego kroku").selectOption("set_variable");
    await workflow.getByRole("button", { name: "+ Dodaj", exact: true }).click();
    const emailStep = steps.nth(1);
    await emailStep.getByLabel("Nazwa zmiennej").fill(EMAIL_OUTPUT);
    await emailStep.getByLabel("Wartość — typ wartości").selectOption("reference");
    await emailStep.getByLabel("Wartość — wybierz referencję").selectOption(`trigger.params.${EMAIL_PARAMETER}`);

    await workflow.getByLabel("Typ nowego kroku").selectOption("set_variable");
    await workflow.getByRole("button", { name: "+ Dodaj", exact: true }).click();
    const companyIdStep = steps.nth(2);
    await companyIdStep.getByLabel("Nazwa zmiennej").fill(COMPANY_ID_OUTPUT);
    await companyIdStep.getByLabel("Wartość — typ wartości").selectOption("number");
    await companyIdStep.getByLabel("Wartość", { exact: true }).fill("1");

    const outputs = workflow.locator(".bs-workflow-outputs");
    await outputs.getByRole("button", { name: "+ Dodaj wynik", exact: true }).click();
    await outputs.getByLabel("Etykieta").nth(0).fill("Nazwa z workflow");
    await expect(outputs.getByLabel("Zmienna wyniku 1")).toHaveValue(NAME_OUTPUT);
    await outputs.getByRole("button", { name: "+ Dodaj wynik", exact: true }).click();
    await outputs.getByLabel("Etykieta").nth(1).fill("Email z workflow");
    await expect(outputs.getByLabel("Zmienna wyniku 2")).toHaveValue(EMAIL_OUTPUT);
    await outputs.getByRole("button", { name: "+ Dodaj wynik", exact: true }).click();
    await outputs.getByLabel("Etykieta").nth(2).fill("Firma z workflow");
    await expect(outputs.getByLabel("Zmienna wyniku 3")).toHaveValue(COMPANY_ID_OUTPUT);
    await outputs.getByLabel("Typ wyniku 3").selectOption("number");
    await expectSaved(page);
  });

  await test.step("bind the workflow outputs to the form and add its action button", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();

    const inspector = page.getByRole("complementary", { name: "Inspektor" });
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Firma · firma" });

    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Klient · klient" });
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Workflow dla pola Nazwa", { exact: true }).selectOption({ label: WORKFLOW_NAME });
    await inspector.getByLabel("Wynik workflow dla pola Nazwa").selectOption(NAME_OUTPUT);
    await inspector.getByLabel("Workflow dla pola Email", { exact: true }).selectOption({ label: WORKFLOW_NAME });
    await inspector.getByLabel("Wynik workflow dla pola Email").selectOption(EMAIL_OUTPUT);
    await inspector.getByLabel("Workflow dla pola Firma", { exact: true }).selectOption({ label: WORKFLOW_NAME });
    await inspector.getByLabel("Wynik workflow dla pola Firma").selectOption(COMPANY_ID_OUTPUT);

    await page.getByRole("button", { name: "Dodaj Przycisk" }).click();
    const layers = page.getByRole("list", { name: "Warstwy strony" });
    await layers.getByRole("button", { name: /Przycisk Zapisz/ }).click();
    await inspector.getByLabel("Napis").fill(BUTTON_LABEL);
    await inspector.getByRole("tab", { name: "Akcje" }).click();
    await inspector.getByLabel("Akcja po kliknięciu").selectOption("run_workflow");
    await inspector.locator("#prop-workflow_id").selectOption({ label: WORKFLOW_NAME });
    await expectSaved(page);
  });

  await test.step("reopen the saved project after switching away and verify its form bindings", async () => {
    await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
    const projectDialog = page.getByRole("dialog", { name: "Nowy projekt" });
    await projectDialog.getByLabel("Nazwa projektu").fill(OTHER_PROJECT_NAME);
    await projectDialog.getByRole("button", { name: "Utwórz projekt" }).click();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(OTHER_PROJECT_NAME);

    await page.getByRole("combobox", { name: "Projekt" }).selectOption({ label: PROJECT_NAME });
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
    await openTool(page, "Builder");
    const layers = page.getByRole("list", { name: "Warstwy strony" });
    await layers.getByRole("button", { name: /Formularz.*form_2/ }).click();
    const inspector = page.getByRole("complementary", { name: "Inspektor" });
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await expect(inspector.getByLabel("Workflow dla pola Nazwa", { exact: true })).toHaveValue("workflow_1");
    await expect(inspector.getByLabel("Wynik workflow dla pola Nazwa")).toHaveValue(NAME_OUTPUT);
    await expect(inspector.getByLabel("Workflow dla pola Email", { exact: true })).toHaveValue("workflow_1");
    await expect(inspector.getByLabel("Wynik workflow dla pola Email")).toHaveValue(EMAIL_OUTPUT);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);

  const main = runtime.getByRole("main");
  const companyForm = main.locator("form").nth(0);
  await companyForm.getByRole("textbox", { name: "Nazwa firmy" }).fill(COMPANY_NAME);
  await companyForm.getByRole("button", { name: "Zapisz", exact: true }).click();
  await expect(companyForm.getByRole("textbox", { name: "Nazwa firmy" })).toHaveValue("");

  const customerForm = main.locator("form").nth(1);
  const nameInput = customerForm.getByRole("textbox", { name: "Nazwa" });
  const emailInput = customerForm.getByRole("textbox", { name: "Email" });
  const companyInput = customerForm.getByRole("combobox", { name: "Firma" });
  await expect(nameInput).toHaveValue("");
  await expect(emailInput).toHaveValue("");
  await expect(companyInput).toHaveValue("");
  expect(await nameInput.evaluate((input) => (input as HTMLInputElement).checkValidity())).toBe(false);

  await main.getByRole("button", { name: BUTTON_LABEL, exact: true }).click();
  const firstParameterDialog = runtime.getByRole("form", { name: "Parametry uruchomienia workflow" });
  await firstParameterDialog.getByLabel("Nazwa wynikowa").fill(FIRST_WORKFLOW_NAME);
  await firstParameterDialog.getByLabel("Email wynikowy").fill(FIRST_WORKFLOW_EMAIL);
  await firstParameterDialog.getByRole("button", { name: "Uruchom", exact: true }).click();
  await expect(main.getByRole("status").filter({ hasText: "Workflow został uruchomiony." })).toBeVisible();

  await expect(nameInput).toHaveValue(FIRST_WORKFLOW_NAME);
  await expect(emailInput).toHaveValue(FIRST_WORKFLOW_EMAIL);
  await expect(companyInput).toHaveValue("1");
  await expect(companyInput.locator("option:checked")).toHaveText(COMPANY_NAME);

  await nameInput.fill(MANUAL_NAME);
  await main.getByRole("button", { name: BUTTON_LABEL, exact: true }).click();
  const secondParameterDialog = runtime.getByRole("form", { name: "Parametry uruchomienia workflow" });
  await secondParameterDialog.getByLabel("Nazwa wynikowa").fill(SECOND_WORKFLOW_NAME);
  await secondParameterDialog.getByLabel("Email wynikowy").fill(SECOND_WORKFLOW_EMAIL);
  await secondParameterDialog.getByRole("button", { name: "Uruchom", exact: true }).click();
  await expect(main.getByRole("status").filter({ hasText: "Workflow został uruchomiony." })).toBeVisible();
  await expect(nameInput).toHaveValue(MANUAL_NAME);
  await expect(emailInput).toHaveValue(SECOND_WORKFLOW_EMAIL);

  await customerForm.getByRole("button", { name: "Zapisz", exact: true }).click();
  await expect(nameInput).toHaveValue(SECOND_WORKFLOW_NAME);
  await expect(emailInput).toHaveValue(SECOND_WORKFLOW_EMAIL);
  await expect(companyInput).toHaveValue("1");
  expect(runtimeErrors).toEqual([]);
});

