import { expect, test } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

const PROJECT_NAME = "E2E datetime workflow defaults";
const WORKFLOW_NAME = "E2E ustaw termin";
const OUTPUT_NAME = "appointment_result";
const OFFSET_VALUE = "2024-02-29T12:15:30+02:00";
const BUTTON_LABEL = "Ustaw termin";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("workflow datetime outputs normalize to UTC form values", async ({ page, browser }) => {
  await createBlankProject(page, PROJECT_NAME);

  await test.step("create a customer datetime field", async () => {
    await openTool(page, "Dane");
    const model = page.getByRole("region", { name: "Model danych" });
    await model.getByRole("button", { name: "+ Dodaj encję" }).click();
    await model.getByLabel("Nazwa wyświetlana").fill("Klient");
    await model.getByLabel("Identyfikator SQL").fill("klient");
    const nameField = model.getByRole("group", { name: "Pole 1" });
    await nameField.getByLabel("Etykieta").fill("Nazwa");
    await nameField.getByLabel("Identyfikator").fill("nazwa");
    await model.getByRole("button", { name: "+ Dodaj pole" }).click();
    const datetimeField = model.getByRole("group", { name: "Pole 2" });
    await datetimeField.getByLabel("Etykieta").fill("Termin");
    await datetimeField.getByLabel("Identyfikator").fill("termin");
    await datetimeField.getByLabel("Typ").selectOption({ label: "Data i godzina" });
    await expectSaved(page);
  });

  await test.step("declare a timezone-aware datetime workflow output", async () => {
    await page.getByRole("navigation", { name: "Narzędzia projektu" })
      .getByRole("button", { name: "Workflow", exact: true }).click();
    await page.getByRole("button", { name: "+ Nowy workflow" }).click();

    const workflow = page.locator(".bs-workflow-card").last();
    await workflow.getByRole("textbox", { name: "Nazwa", exact: true }).fill(WORKFLOW_NAME);
    const step = workflow.locator('.bs-workflow-step[data-step-type="set_variable"]').first();
    await step.getByLabel("Nazwa zmiennej").fill(OUTPUT_NAME);
    await step.getByLabel("Wartość — typ wartości").selectOption("text");
    await step.getByLabel("Wartość", { exact: true }).fill(OFFSET_VALUE);

    const outputs = workflow.locator(".bs-workflow-outputs");
    await outputs.getByRole("button", { name: "+ Dodaj wynik", exact: true }).click();
    await outputs.getByLabel("Etykieta").first().fill("Termin");
    await outputs.getByLabel("Typ wyniku 1").selectOption("datetime");
    await expect(outputs.getByLabel("Zmienna wyniku 1")).toHaveValue(OUTPUT_NAME);
    await expectSaved(page);
  });

  await test.step("bind the datetime output to a form field", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    const inspector = page.getByRole("complementary", { name: "Inspektor" });
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Klient · klient" });
    await inspector.getByRole("tab", { name: "Dane", exact: true }).click();
    await inspector.getByLabel("Workflow dla pola Termin", { exact: true }).selectOption({ label: WORKFLOW_NAME });
    await inspector.getByLabel("Wynik workflow dla pola Termin").selectOption(OUTPUT_NAME);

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
  const runtimeContext = await browser.newContext({ timezoneId: "Europe/Warsaw" });
  const runtime = await runtimeContext.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);

  const main = runtime.getByRole("main");
  const appointment = main.getByLabel("Termin");
  await expect(appointment).toHaveAttribute("type", "datetime-local");
  await expect(appointment).toHaveValue("");
  await main.getByRole("button", { name: BUTTON_LABEL, exact: true }).click();
  await expect(main.getByRole("status").filter({ hasText: "Workflow został uruchomiony." })).toBeVisible();

  const expectedLocalDateTime = await runtime.evaluate((utcValue) => {
    const instant = new Date(utcValue);
    const local = new Date(instant.getTime() - instant.getTimezoneOffset() * 60_000);
    return local.toISOString().slice(0, 19);
  }, "2024-02-29T10:15:30Z");
  expect(expectedLocalDateTime).toBe("2024-02-29T11:15:30");
  await expect(appointment).toHaveValue(expectedLocalDateTime);
  await main.getByRole("textbox", { name: "Nazwa" }).fill("Testowy klient");
  const createRequest = runtime.waitForRequest((request) =>
    request.method() === "POST" && new URL(request.url()).pathname === "/api/runtime/klient");
  await main.getByRole("button", { name: "Zapisz", exact: true }).click();
  await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
  expect((await createRequest).postDataJSON().termin).toBe("2024-02-29T10:15:30.000Z");
  expect(runtimeErrors).toEqual([]);
  await runtimeContext.close();
});
