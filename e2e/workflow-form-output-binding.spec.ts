import { expect, test } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

const PROJECT_NAME = "E2E workflow form defaults";
const WORKFLOW_NAME = "E2E uzupełnij formularz";
const NAME_OUTPUT = "name_result";
const EMAIL_OUTPUT = "email_result";
const MANUAL_NAME = "Wpisane ręcznie";
const WORKFLOW_NAME_VALUE = "Wartość z workflow";
const WORKFLOW_EMAIL_VALUE = "workflow@example.test";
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
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const emailField = model.getByRole("group", { name: "Pole 2" });
    await emailField.getByLabel("Etykieta").fill("Email");
    await emailField.getByLabel("Identyfikator").fill("email");
    await emailField.getByLabel("Typ").selectOption({ label: "E-mail" });
    await expectSaved(page);
  });

  await test.step("configure a workflow with two text outputs", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" })
      .getByRole("button", { name: "Workflow", exact: true }).click();
    await page.getByRole("button", { name: "+ Nowy workflow" }).click();

    const workflow = page.locator(".bs-workflow-card").last();
    await workflow.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_NAME);
    const steps = workflow.locator('.bs-workflow-step[data-step-type="set_variable"]');
    const nameStep = steps.first();
    await nameStep.getByLabel("Nazwa zmiennej").fill(NAME_OUTPUT);
    await nameStep.getByLabel("Wartość — typ wartości").selectOption("text");
    await nameStep.getByLabel("Wartość", { exact: true }).fill(WORKFLOW_NAME_VALUE);

    await workflow.getByLabel("Typ nowego kroku").selectOption("set_variable");
    await workflow.getByRole("button", { name: "+ Dodaj", exact: true }).click();
    const emailStep = steps.nth(1);
    await emailStep.getByLabel("Nazwa zmiennej").fill(EMAIL_OUTPUT);
    await emailStep.getByLabel("Wartość — typ wartości").selectOption("text");
    await emailStep.getByLabel("Wartość", { exact: true }).fill(WORKFLOW_EMAIL_VALUE);

    const outputs = workflow.locator(".bs-workflow-outputs");
    await outputs.getByRole("button", { name: "+ Dodaj wynik", exact: true }).click();
    await outputs.getByLabel("Etykieta").nth(0).fill("Nazwa z workflow");
    await expect(outputs.getByLabel("Zmienna wyniku 1")).toHaveValue(NAME_OUTPUT);
    await outputs.getByRole("button", { name: "+ Dodaj wynik", exact: true }).click();
    await outputs.getByLabel("Etykieta").nth(1).fill("Email z workflow");
    await expect(outputs.getByLabel("Zmienna wyniku 2")).toHaveValue(EMAIL_OUTPUT);
    await expectSaved(page);
  });

  await test.step("bind the workflow outputs to the form and add its action button", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();

    const inspector = page.getByRole("complementary", { name: "Inspektor" });
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Klient · klient" });
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Workflow dla pola Nazwa", { exact: true }).selectOption({ label: WORKFLOW_NAME });
    await inspector.getByLabel("Wynik workflow dla pola Nazwa").selectOption(NAME_OUTPUT);
    await inspector.getByLabel("Workflow dla pola Email", { exact: true }).selectOption({ label: WORKFLOW_NAME });
    await inspector.getByLabel("Wynik workflow dla pola Email").selectOption(EMAIL_OUTPUT);

    await page.getByRole("button", { name: "Dodaj Przycisk" }).click();
    const layers = page.getByRole("list", { name: "Warstwy strony" });
    await layers.getByRole("button", { name: /Przycisk Zapisz/ }).click();
    await inspector.getByLabel("Napis").fill(BUTTON_LABEL);
    await inspector.getByRole("tab", { name: "Akcje" }).click();
    await inspector.getByLabel("Akcja po kliknięciu").selectOption("run_workflow");
    await inspector.locator("#prop-workflow_id").selectOption({ label: WORKFLOW_NAME });
    await expectSaved(page);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);

  const main = runtime.getByRole("main");
  const nameInput = main.getByRole("textbox", { name: "Nazwa" });
  const emailInput = main.getByRole("textbox", { name: "Email" });
  await expect(nameInput).toHaveValue("");
  await expect(emailInput).toHaveValue("");
  await nameInput.fill(MANUAL_NAME);

  await main.getByRole("button", { name: BUTTON_LABEL, exact: true }).click();
  await expect(main.getByRole("status").filter({ hasText: "Workflow został uruchomiony." })).toBeVisible();

  await expect(nameInput).toHaveValue(MANUAL_NAME);
  await expect(emailInput).toHaveValue(WORKFLOW_EMAIL_VALUE);
  expect(runtimeErrors).toEqual([]);
});
