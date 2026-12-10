import { expect, test } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

const PROJECT_NAME = "E2E workflow output binding";
const WORKFLOW_NAME = "E2E tekst powitalny";
const VARIABLE_NAME = "welcome_text";
const OUTPUT_LABEL = "Komunikat powitalny";
const OUTPUT_VALUE = "Witaj, wynik pochodzi z workflow.";
const BUTTON_LABEL = "Pokaż komunikat";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("Live Preview renders a text component from a manual workflow output", async ({ page, context, request }) => {
  await createBlankProject(page, PROJECT_NAME);
  await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();

  await test.step("configure and declare a workflow text output", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" })
      .getByRole("button", { name: "Workflow", exact: true }).click();
    await page.getByRole("button", { name: "+ Nowy workflow" }).click();

    const workflow = page.locator(".bs-workflow-card").last();
    await workflow.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_NAME);
    await workflow.getByLabel("Typ nowego kroku").selectOption("set_variable");
    await workflow.getByRole("button", { name: "+ Dodaj", exact: true }).click();

    // New workflows already contain a starter set_variable step; configure the
    // step added above rather than matching both copies of the same fields.
    const setVariable = workflow.locator('.bs-workflow-step[data-step-type="set_variable"]').last();
    await setVariable.getByLabel("Nazwa zmiennej").fill(VARIABLE_NAME);
    await setVariable.getByLabel("Wartość", { exact: true }).fill(OUTPUT_VALUE);

    const outputs = workflow.locator(".bs-workflow-outputs");
    await outputs.getByRole("button", { name: "+ Dodaj wynik", exact: true }).click();
    await outputs.getByLabel("Etykieta").fill(OUTPUT_LABEL);
    await outputs.getByLabel("Zmienna wyniku 1").selectOption(VARIABLE_NAME);
    await outputs.getByLabel("Typ wyniku 1").selectOption("text");
    await expectSaved(page);
  });

  await test.step("bind a text component and button to that workflow", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" })
      .getByRole("button", { name: "Builder", exact: true }).click();
    await page.getByRole("button", { name: "Dodaj Tekst" }).click();

    const layers = page.getByRole("list", { name: "Warstwy strony" });
    await layers.getByRole("button", { name: /^Tekst\b/ }).click();
    const inspector = page.getByRole("complementary", { name: "Inspektor" });
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Źródło treści").selectOption("workflow_output");
    await inspector.getByLabel("Workflow ręczny").selectOption({ label: WORKFLOW_NAME });
    await inspector.getByLabel("Wynik workflow").selectOption(VARIABLE_NAME);
    await expectSaved(page);

    await page.getByRole("button", { name: "Dodaj Przycisk" }).click();
    await layers.getByRole("button", { name: /Przycisk Zapisz/ }).click();
    await inspector.getByLabel("Napis").fill(BUTTON_LABEL);
    await inspector.getByRole("tab", { name: "Akcje" }).click();
    await inspector.getByLabel("Akcja po kliknięciu").selectOption("run_workflow");
    const workflowPicker = inspector.locator("#prop-workflow_id");
    await workflowPicker.selectOption({ label: WORKFLOW_NAME });
    await expectSaved(page);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));

  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");
  await expect(main.getByText(OUTPUT_VALUE, { exact: true })).toHaveCount(0);
  await main.getByRole("button", { name: BUTTON_LABEL, exact: true }).click();
  await expect(main.getByText(OUTPUT_VALUE, { exact: true })).toBeVisible();
  await expect(main.getByRole("status").filter({ hasText: "Workflow został uruchomiony." })).toBeVisible();
  expect(runtimeErrors).toEqual([]);
});
