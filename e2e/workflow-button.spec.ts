import { expect, test } from "@playwright/test";

import {
  activePreviews,
  addCustomerEntity,
  addCustomerFormAndTable,
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

const PROJECT_NAME = "E2E workflow button CRM";
const WORKFLOW_NAME = "E2E utwórz klienta";
const BUTTON_LABEL = "Utwórz klienta workflow";
const CUSTOMER = { name: "Klient z workflow E2E", email: "workflow.e2e@example.test" };

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("Builder button runs its manual workflow in Live Preview and persists the result", async ({ page, context, request }) => {
  await createBlankProject(page, PROJECT_NAME);
  await addCustomerEntity(page);
  await addCustomerFormAndTable(page);

  await test.step("configure a manual workflow that creates a synthetic customer", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" }).getByRole("button", { name: "Workflow", exact: true }).click();
    await page.getByRole("button", { name: "+ Nowy workflow" }).click();

    const workflow = page.locator(".bs-workflow-card").last();
    await workflow.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_NAME);
    await workflow.getByLabel("Typ nowego kroku").selectOption("create_record");
    await workflow.getByRole("button", { name: "+ Dodaj", exact: true }).click();

    const createRecord = workflow.locator('.bs-workflow-step[data-step-type="create_record"]');
    await createRecord.getByRole("textbox", { name: "Nazwa", exact: true }).fill(CUSTOMER.name);
    await createRecord.getByRole("textbox", { name: "Email", exact: true }).fill(CUSTOMER.email);
    await expectSaved(page);
  });

  await test.step("bind a Builder button to the workflow", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Dodaj Przycisk" }).click();

    const layers = page.getByRole("list", { name: "Warstwy strony" });
    await layers.getByRole("button", { name: /Przycisk Zapisz/ }).click();

    const inspector = page.getByRole("complementary", { name: "Inspektor" });
    await inspector.getByLabel("Napis").fill(BUTTON_LABEL);
    await inspector.getByRole("tab", { name: "Akcje" }).click();
    await inspector.getByLabel("Akcja po kliknięciu").selectOption("run_workflow");
    const workflowPicker = inspector.locator("#prop-workflow_id");
    await expect(workflowPicker).toBeVisible();
    await workflowPicker.selectOption({ label: WORKFLOW_NAME });
    await expectSaved(page);
  });

  expect(await activePreviews(request)).toHaveLength(0);
  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));

  await test.step("run the configured action in the isolated Runtime", async () => {
    await runtime.goto(previewUrl);
    await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
    const main = runtime.getByRole("main");
    await main.getByRole("button", { name: BUTTON_LABEL, exact: true }).click();
    await expect(main.getByRole("status").filter({ hasText: "Workflow został uruchomiony." })).toBeVisible();

    const row = main.getByRole("row").filter({ hasText: CUSTOMER.name });
    await expect(row).toHaveCount(1);
    await expect(row.getByRole("cell", { name: CUSTOMER.email })).toBeVisible();
    await runtime.reload();
    await expect(main.getByRole("row").filter({ hasText: CUSTOMER.name })).toHaveCount(1);
    expect(runtimeErrors).toEqual([]);
  });

  await runtime.close();
  await page.getByRole("button", { name: "Zatrzymaj", exact: true }).click();
  await expect(page.getByRole("button", { name: "Uruchom Live Preview" })).toBeVisible();
  await expect.poll(() => activePreviews(request)).toHaveLength(0);
});
