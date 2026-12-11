import { expect, test } from "@playwright/test";

import {
  addCustomerEntity,
  addCustomerFormAndTable,
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

const PROJECT_NAME = "E2E workflow error CRM";
const WORKFLOW_NAME = "E2E niepoprawny klient";
const BUTTON_LABEL = "Utwórz klienta z błędem";
const CUSTOMER_NAME = "Klient który nie powinien się zapisać";
const EMAIL_ERROR = "Pole 'email' nie jest poprawnym adresem e-mail.";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("Builder button reports a failed workflow in Live Preview", async ({ page, context, request }) => {
  await createBlankProject(page, PROJECT_NAME);
  await addCustomerEntity(page);
  await addCustomerFormAndTable(page);

  await test.step("configure a manual workflow that fails record validation", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" })
      .getByRole("button", { name: "Workflow", exact: true }).click();
    await page.getByRole("button", { name: "+ Nowy workflow" }).click();

    const workflow = page.locator(".bs-workflow-card").last();
    await workflow.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_NAME);
    await workflow.getByLabel("Typ nowego kroku").selectOption("create_record");
    await workflow.getByRole("button", { name: "+ Dodaj", exact: true }).click();

    const createRecord = workflow.locator('.bs-workflow-step[data-step-type="create_record"]');
    await createRecord.getByRole("textbox", { name: "Nazwa", exact: true }).fill(CUSTOMER_NAME);
    await createRecord.getByRole("textbox", { name: "Email", exact: true }).fill("to-nie-jest-email");
    await expectSaved(page);
  });

  await test.step("bind a Builder button to the failing workflow", async () => {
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

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));

  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const main = runtime.getByRole("main");
  await main.getByRole("button", { name: BUTTON_LABEL, exact: true }).click();

  await expect(main.getByRole("alert").filter({ hasText: EMAIL_ERROR })).toBeVisible();
  await expect(main.getByRole("status").filter({ hasText: "Workflow został uruchomiony." })).toHaveCount(0);
  await runtime.reload();
  await expect(main.getByRole("row").filter({ hasText: CUSTOMER_NAME })).toHaveCount(0);
  expect(runtimeErrors).toEqual([]);

  await test.step("the Builder run history shows the failed run with its error", async () => {
    await page.bringToFront();
    await page.getByRole("navigation", { name: "Narzędzia projektu" })
      .getByRole("button", { name: "Workflow", exact: true }).click();
    await page.getByRole("button", { name: "Odśwież historię wykonań" }).click();

    const workflow = page.locator(".bs-workflow-card").last();
    const history = workflow.locator("details.bs-workflow-run-history");
    await expect(history.locator("summary")).toHaveText("Historia (1)");
    await history.locator("summary").click();
    const run = history.locator("ol > li").first();
    await expect(run.locator(".bs-workflow-run-status")).toHaveAttribute("data-status", "failed");
    await expect(run.locator(".bs-error")).toContainText(EMAIL_ERROR);
    await expect(run.locator(".bs-workflow-run-metadata")).toContainText("Uruchomienie ręczne");
    // The run lists the steps completed before the failure, then the step that raised,
    // marked so the user can see where the run stopped.
    await expect(run.locator("ul > li").first()).toHaveText("Ustaw zmienną · result: zakończono");
    const failedStep = run.locator('ul > li[data-status="failed"]');
    await expect(failedStep).toHaveText("Krok, który zawiódł: Utwórz rekord · klient: błąd");
  });
});
