import { expect, test, type Page } from "@playwright/test";

import { addCustomerEntity, createBlankProject, expectSaved, openTool } from "./support";

// Stage 8 acceptance 7: verify the Blueprint before publishing through the real Builder
// and the real Studio validator (POST /api/blueprint/validate, no mocks), and check that
// the result is never shown for a Blueprint other than the one that was checked.
const PROJECT_NAME = "E2E Walidacja przed publikacją";
const READY = "Blueprint jest poprawny i gotowy do publikacji.";
const STALE = "Projekt zmienił się od ostatniego sprawdzenia.";
const MISSING_ENTITY = "Komponent 'form' wymaga wskazania encji.";
const MISSING_DISPLAY_FIELD = "Brak display_field — rekordy będą pokazywane jako identyfikator.";

async function checkBlueprint(page: Page): Promise<void> {
  const validated = page.waitForResponse(
    (response) => response.url().endsWith("/api/blueprint/validate") && response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Sprawdź Blueprint" }).click();
  expect((await validated).ok()).toBe(true);
}

test("validation: the Builder checks the Blueprint with the Studio validator and never shows a stale verdict", async ({ page }) => {
  await createBlankProject(page, PROJECT_NAME);
  await addCustomerEntity(page);
  await openTool(page, "Builder");
  await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
  const inspector = page.getByRole("complementary", { name: "Inspektor" });

  await test.step("a warning is reported but does not block publishing", async () => {
    await checkBlueprint(page);
    const report = inspector.getByRole("status").filter({ hasText: "Można publikować (są ostrzeżenia):" });
    await expect(report).toBeVisible();
    await expect(report).toContainText(MISSING_DISPLAY_FIELD);
    await expect(inspector.getByText(READY)).toHaveCount(0);
  });

  await test.step("fixing the warning in the data model withdraws it, and a new check confirms the Blueprint", async () => {
    await openTool(page, "Dane");
    await page.getByRole("region", { name: "Model danych" }).getByLabel("Pole nazwy rekordu").selectOption({ label: "Nazwa" });
    await openTool(page, "Builder");
    await expect(inspector.getByText(STALE)).toBeVisible();
    await expect(inspector.getByText(MISSING_DISPLAY_FIELD)).toHaveCount(0);
    await checkBlueprint(page);
    await expect(inspector.getByText(READY)).toBeVisible();
  });

  await test.step("an edit after the check withdraws the verdict instead of keeping it", async () => {
    await page.getByRole("button", { name: "Dodaj Formularz" }).click();
    await expect(inspector.getByText("form_1")).toBeVisible();
    await expect(inspector.getByText(STALE)).toBeVisible();
    await expect(inspector.getByText(READY)).toHaveCount(0);
  });

  await test.step("checking again reports the unbound form as a blocking error", async () => {
    await checkBlueprint(page);
    const report = inspector.getByRole("status").filter({ hasText: "Błędy do poprawienia:" });
    await expect(report).toBeVisible();
    await expect(report.getByRole("listitem")).toHaveText([/form_1.*wymaga wskazania encji/]);
    await expect(report).toContainText(MISSING_ENTITY);
  });

  await test.step("fixing the error in the inspector marks the old errors stale, and a new check passes", async () => {
    await inspector.getByLabel("Encja źródłowa").selectOption({ label: "Klient · klient" });
    await expect(inspector.getByText(STALE)).toBeVisible();
    await expect(inspector.getByText(MISSING_ENTITY)).toHaveCount(0);
    await checkBlueprint(page);
    await expect(inspector.getByText(READY)).toBeVisible();
    await expectSaved(page);
  });

  await test.step("publishing stays unavailable until a Deployment Manager is connected", async () => {
    await openTool(page, "Wydania");
    const connection = page.getByRole("region", { name: "Połączenie z Deployment Managerem" });
    await expect(connection.getByLabel("Klucz Deployment Managera")).toHaveValue("");
    await expect(connection.getByRole("button", { name: "Połącz", exact: true })).toBeDisabled();
    await expect(page.getByRole("button", { name: /Utwórz (szkic|rejestr)/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Opublikuj wydanie" })).toHaveCount(0);
  });
});
