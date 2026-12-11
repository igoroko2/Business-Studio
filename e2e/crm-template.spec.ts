import { expect, test } from "@playwright/test";

import { createBlankProject, expectSaved, startLivePreview, stopLeftoverPreviews } from "./support";

// Stage 9: the reference CRM template, created through the Builder template library,
// runs in the real Live Preview Runtime and links a contact to a company through the
// relation picker. Synthetic data only, in the isolated preview database.
const PROJECT_NAME = "E2E CRM z szablonu";
const COMPANY = "Syntetyczna Firma E2E";
const CONTACT = "Jan Testowy E2E";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("CRM template: a project created from the library runs its pages and relations in Live Preview", async ({ page, context }) => {
  await test.step("create the project from the CRM template while another project is open", async () => {
    // The start screen offers templates only while no project exists. With a project
    // open (the usual case) the "Nowy projekt" dialog must offer them too.
    await createBlankProject(page, "E2E projekt przed szablonem");
    const newProject = page.getByRole("dialog", { name: "Nowy projekt" });
    await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
    await newProject.getByRole("button", { name: "Importuj plik szablonu" }).click();
    const importDialog = page.getByRole("dialog", { name: "Importuj szablon z pliku" });
    await expect(newProject).toHaveCount(0);
    await importDialog.getByRole("button", { name: "Anuluj" }).click();
    await expect(importDialog).toHaveCount(0);

    await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
    await newProject.getByRole("button", { name: "Utwórz z szablonu" }).click();
    await expect(newProject).toHaveCount(0);

    const dialog = page.getByRole("dialog", { name: "Utwórz projekt z szablonu" });
    await dialog.locator(".bs-template-list").getByText("CRM dla firmy usługowej").click();
    await expect(dialog.getByRole("heading", { name: "CRM dla firmy usługowej" })).toBeVisible();
    await dialog.getByLabel("Nazwa nowego projektu").fill(PROJECT_NAME);
    await dialog.getByRole("button", { name: "Utwórz projekt" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
    await expectSaved(page);
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();
  const nav = runtime.getByRole("navigation", { name: "Nawigacja aplikacji" });
  const main = runtime.getByRole("main");

  await test.step("the template menu lists the CRM pages", async () => {
    for (const title of ["Pulpit CRM", "Firmy", "Kontakty", "Aktywności i zadania", "Szanse sprzedaży"]) {
      await expect(nav.getByRole("button", { name: title, exact: true })).toBeVisible();
    }
  });

  await test.step("add a company with the template's default status", async () => {
    await nav.getByRole("button", { name: "Firmy", exact: true }).click();
    await expect(main.getByRole("heading", { name: "Firmy", level: 1 })).toBeVisible();
    await main.getByRole("textbox", { name: "Nazwa firmy" }).fill(COMPANY);
    await main.getByRole("textbox", { name: "Miasto" }).fill("Poznań");
    await main.getByRole("button", { name: "Dodaj firmę", exact: true }).click();
    await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
    const row = main.getByRole("row").filter({ hasText: COMPANY });
    await expect(row).toHaveCount(1);
    await expect(row.getByRole("cell", { name: "Potencjalny" })).toBeVisible();
  });

  await test.step("add a contact linked to that company through the relation picker", async () => {
    await nav.getByRole("button", { name: "Kontakty", exact: true }).click();
    await expect(main.getByRole("heading", { name: "Kontakty", level: 1 })).toBeVisible();
    await main.getByRole("textbox", { name: "Imię i nazwisko" }).fill(CONTACT);
    await main.getByRole("combobox", { name: "Firma" }).selectOption({ label: COMPANY });
    await main.getByRole("button", { name: "Dodaj kontakt", exact: true }).click();
    await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
    const row = main.getByRole("row").filter({ hasText: CONTACT });
    await expect(row.getByRole("cell", { name: COMPANY })).toBeVisible();
  });

  await test.step("records persist after a reload", async () => {
    await runtime.reload();
    await nav.getByRole("button", { name: "Kontakty", exact: true }).click();
    await expect(main.getByRole("row").filter({ hasText: CONTACT }).getByRole("cell", { name: COMPANY })).toBeVisible();
  });

  expect(runtimeErrors).toEqual([]);
});
