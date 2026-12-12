import { expect, test } from "@playwright/test";

import { createBlankProject, expectSaved, startLivePreview, stopLeftoverPreviews } from "./support";

// Stage 9: the reference CRM template, created through the Builder template library,
// runs in the real Live Preview Runtime and links a contact to a company through the
// relation picker. Synthetic data only, in the isolated preview database.
const PROJECT_NAME = "E2E CRM z szablonu";
const COMPANY = "Syntetyczna Firma E2E";
const CONTACT = "Jan Testowy E2E";
const ACTIVITY = "Telefon E2E w sprawie terminu";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("CRM template: a project created from the library runs its pages and relations in Live Preview", async ({ page, context, request }) => {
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
  let contactId = 0;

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
    const createdContact = runtime.waitForResponse((response) =>
      new URL(response.url()).pathname === "/api/runtime/crm_contact"
      && response.request().method() === "POST",
    );
    await main.getByRole("button", { name: "Dodaj kontakt", exact: true }).click();
    const created = await createdContact;
    expect(created.status()).toBe(201);
    contactId = (await created.json()).id;
    await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
    const row = main.getByRole("row").filter({ hasText: CONTACT });
    await expect(row.getByRole("cell", { name: COMPANY })).toBeVisible();
  });

  await test.step("add an activity and edit its contact in Runtime", async () => {
    const preview = new URL(previewUrl);
    const token = new URLSearchParams(preview.hash.slice(1)).get("token");
    const headers = { "X-Preview-Token": token!, "X-Preview-Role": "crm_manager" };
    // Populate history through actual Runtime mutations so it spans more than one page.
    for (let index = 1; index <= 20; index += 1) {
      const response = await request.patch(`${preview.origin}/api/runtime/crm_contact/${contactId}`, {
        headers, data: { job_title: `Stanowisko testowe ${index}` },
      });
      expect(response.status()).toBe(200);
    }

    await nav.getByRole("button", { name: "Aktywności i zadania", exact: true }).click();
    await main.getByRole("textbox", { name: "Temat" }).fill(ACTIVITY);
    await main.getByRole("combobox", { name: "Firma" }).selectOption({ label: COMPANY });
    await main.getByRole("combobox", { name: "Kontakt" }).selectOption({ label: CONTACT });
    await main.getByRole("button", { name: "Dodaj", exact: true }).click();
    await expect(main.getByRole("row").filter({ hasText: ACTIVITY })).toHaveCount(1);

    await nav.getByRole("button", { name: "Kontakty", exact: true }).click();
    const contactRow = main.getByRole("row").filter({ hasText: CONTACT });
    await contactRow.getByRole("button", { name: /^Edytuj rekord / }).click();
    const editor = main.locator("form.bs-table-row-editor");
    await editor.getByRole("textbox", { name: "Stanowisko" }).fill("Kierownik");
    await editor.getByRole("button", { name: "Zapisz zmiany" }).click();
    await expect(contactRow.getByRole("cell", { name: "Kierownik" })).toBeVisible();
  });

  await test.step("page through activities and changes in one timeline", async () => {
    const contactRow = main.getByRole("row").filter({ hasText: CONTACT });
    await contactRow.getByRole("button", { name: /^Oś czasu rekordu / }).click();
    const timeline = main.getByRole("region", { name: `Oś czasu kontaktu ${contactId}` });
    const items = timeline.getByRole("listitem");
    const readEntries = () => items.evaluateAll((elements) => elements.map((item) => ({
      text: item.textContent ?? "",
      time: item.querySelector("time")?.dateTime ?? "",
    })));
    await expect(items).toHaveCount(20);
    await expect(items.nth(0).locator("strong")).toHaveText("Zmieniono rekord");
    await expect(items.nth(1).locator("strong")).toHaveText("Aktywność");
    await expect(items.nth(1).getByText(ACTIVITY, { exact: true })).toBeVisible();
    await expect(timeline.getByText(/Id aktora|Wartości przed i po/)).toHaveCount(0);
    const first = await readEntries();

    const pagination = timeline.getByRole("navigation", { name: "Stronicowanie osi czasu" });
    await pagination.getByRole("button", { name: "Następna" }).click();
    await expect(items).toHaveCount(3);
    await expect(items.last().locator("strong")).toHaveText("Utworzono rekord");
    await expect(pagination.getByRole("button", { name: "Następna" })).toBeDisabled();
    const all = [...first, ...await readEntries()];
    const times = all.map((entry) => entry.time);
    expect(times.every(Boolean)).toBe(true);
    expect(times).toEqual([...times].sort().reverse());
    expect(new Set(all.map(({ text, time }) => `${text}|${time}`)).size).toBe(23);

    await pagination.getByRole("button", { name: "Poprzednia" }).click();
    await expect(items).toHaveCount(20);
    expect(await readEntries()).toEqual(first);
  });

  await test.step("records persist after a reload", async () => {
    await runtime.reload();
    await nav.getByRole("button", { name: "Kontakty", exact: true }).click();
    await expect(main.getByRole("row").filter({ hasText: CONTACT }).getByRole("cell", { name: COMPANY })).toBeVisible();
  });

  expect(runtimeErrors).toEqual([]);
});
