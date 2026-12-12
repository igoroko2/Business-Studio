import { expect, test } from "@playwright/test";

import {
  addCustomerEntity,
  connectionsKey,
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

const PROJECT_NAME = "E2E workflow zakończenia raportu";
const CONNECTION_NAME = "e2e-network-free-mail-sink";
const WORKFLOW_NAME = "Wyślij zakończony raport";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("report.completed workflow selects a project report and persists a preview-only email action", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);
  await addCustomerEntity(page);

  await test.step("create a report component as the event source", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await page.getByRole("button", { name: "Dodaj Raport grupowany" }).click();

    const layers = page.getByRole("list", { name: "Warstwy strony" });
    await layers.getByRole("button", { name: /^Raport grupowany\b/ }).click();
    const inspector = page.getByRole("complementary", { name: "Inspektor" });
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Klient · klient" });
    await inspector.getByRole("combobox", { name: "Grupuj po", exact: true }).selectOption("nazwa");
    await inspector.getByRole("combobox", { name: "Agregacja", exact: true }).selectOption("count");
    await inspector.getByRole("tab", { name: "Ogólne", exact: true }).click();
    await inspector.getByRole("textbox", { name: "Tytuł raportu" }).fill("Klienci według nazwy");
    await expectSaved(page);
  });

  await test.step("create a project-scoped connection for the network-free Preview sink", async () => {
    await openTool(page, "Połączenia");
    const connections = page.getByRole("main", { name: "Połączenia" });
    await connections.getByLabel("Klucz dostępu do menedżera").fill(connectionsKey());
    await connections.getByRole("button", { name: "Połącz", exact: true }).click();
    await expect(connections.getByRole("heading", { name: "Dodaj połączenie" })).toBeVisible();
    await connections.getByLabel("Integracja").selectOption("business-studio.email-preview@1.0.0");
    await connections.getByLabel("Nazwa połączenia").fill(CONNECTION_NAME);
    await connections.getByRole("button", { name: "Zapisz połączenie" }).click();
    await expect(connections.getByRole("heading", { name: CONNECTION_NAME })).toBeVisible();
  });

  let reportSource = "";
  await test.step("configure report.completed and bind the allowlisted recipient plus stored snapshot fields", async () => {
    await openTool(page, "Workflow");
    await page.getByRole("button", { name: "+ Nowy workflow" }).click();
    const workflow = page.locator(".bs-workflow-card").last();
    await workflow.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_NAME);

    // Switching from a scheduled trigger also exercises removal of its interval and role.
    await workflow.getByLabel("Wyzwalacz").selectOption("scheduled");
    await workflow.getByLabel("Wyzwalacz").selectOption("report.completed");
    const reportPicker = workflow.getByLabel("Raport źródłowy wyzwalacza");
    await expect(reportPicker.locator("option")).toHaveCount(2);
    const reportSourceValue = await reportPicker.locator("option").nth(1).getAttribute("value");
    if (reportSourceValue === null) {
      throw new Error("The project report option must have a value.");
    }
    reportSource = reportSourceValue;
    await reportPicker.selectOption(reportSourceValue);

    await workflow.getByLabel("Typ nowego kroku").selectOption("integration_call");
    await workflow.getByRole("button", { name: "+ Dodaj", exact: true }).click();
    const email = workflow.locator('.bs-workflow-step[data-step-type="integration_call"]');
    await email.getByLabel("Integracja").selectOption("business-studio.email-preview@1.0.0");
    await email.getByLabel("Połączenie testowe integracji").selectOption(CONNECTION_NAME);
    await email.getByLabel("Akcja integracji").selectOption("send_test_message");

    for (const [label, reference] of [
      ["Odbiorca *", "trigger.params.recipient"],
      ["Temat *", "trigger.params.report_title"],
      ["Treść tekstowa *", "trigger.params.report_text"],
    ] as const) {
      await email.getByLabel(`${label} — typ wartości`).selectOption("reference");
      await email.getByLabel(`${label} — wybierz referencję`).selectOption(reference);
    }
    await workflow.getByRole("button", { name: "Usuń krok 1" }).click();
    await expect(workflow.locator('.bs-workflow-step[data-step-type="integration_call"]')).toHaveCount(1);
    await expectSaved(page);
    await expect(workflow.getByLabel("Uruchom jako rola")).toHaveCount(0);
    await expect(workflow.getByLabel("Interwał (sekundy, min. 60)")).toHaveCount(0);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  await expect(runtime.getByRole("main").getByRole("heading", { name: "Pulpit" })).toBeVisible();
  expect(runtimeErrors).toEqual([]);

  await test.step("reopen the project and verify the event, page/report pair and email bindings", async () => {
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
    await openTool(page, "Workflow");
    const workflow = page.locator(".bs-workflow-card").last();
    await expect(workflow.getByLabel("Wyzwalacz", { exact: true })).toHaveValue("report.completed");
    await expect(workflow.getByLabel("Raport źródłowy wyzwalacza")).toHaveValue(reportSource);
    await expect(workflow.getByLabel("Akcja integracji")).toHaveValue("send_test_message");
    await expect(workflow.getByLabel("Odbiorca * — wybierz referencję")).toHaveValue("trigger.params.recipient");
    await expect(workflow.getByLabel("Temat * — wybierz referencję")).toHaveValue("trigger.params.report_title");
    await expect(workflow.getByLabel("Treść tekstowa * — wybierz referencję")).toHaveValue("trigger.params.report_text");
  });

  await runtime.close();
});

