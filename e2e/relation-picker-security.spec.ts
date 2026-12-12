import { expect, test, type Locator } from "@playwright/test";

import { createBlankProject, expectSaved, openTool, startLivePreview, stopLeftoverPreviews } from "./support";

const PROJECT_NAME = "E2E selektor relacji";
const COMPANY_PREFIX = "Relacja Firma ";
const CONTACT_NAME = "Kontakt z relacją E2E";
const VIEWER_LABEL = "CRM — podgląd";
const VIEWER_ROLE = "crm_viewer";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

async function roleCardByLabel(roles: Locator, label: string): Promise<Locator> {
  const cards = roles.locator("article.bs-role-card");
  for (let index = 0; index < await cards.count(); index += 1) {
    const card = cards.nth(index);
    if (await card.getByLabel("Nazwa wyświetlana").inputValue() === label) return card;
  }
  throw new Error(`Nie znaleziono roli ${label}.`);
}

test("relation picker supports CRUD, search, pagination, keyboard use, and enforces scoped reads", async ({ page, context, request }) => {
  test.setTimeout(240_000);

  await createBlankProject(page, "E2E projekt przed selektorem relacji");
  await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
  await page.getByRole("dialog", { name: "Nowy projekt" })
    .getByRole("button", { name: "Utwórz z szablonu" }).click();
  const templateDialog = page.getByRole("dialog", { name: "Utwórz projekt z szablonu" });
  await templateDialog.locator(".bs-template-list").getByText("CRM dla firmy usługowej").click();
  await templateDialog.getByLabel("Nazwa nowego projektu").fill(PROJECT_NAME);
  await templateDialog.getByRole("button", { name: "Utwórz projekt" }).click();
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
  await expectSaved(page);

  await test.step("set the preview role to contact-only access and hide its companies page", async () => {
    await openTool(page, "Uprawnienia");
    const roles = page.getByRole("region", { name: "Role i uprawnienia" });
    const viewer = await roleCardByLabel(roles, VIEWER_LABEL);
    const pages = viewer.getByRole("region", { name: `Dostęp do stron: ${VIEWER_LABEL}` });
    await pages.getByRole("checkbox", { name: "Firmy", exact: true }).uncheck();

    const company = viewer.getByRole("region", { name: `Uprawnienia danych: ${VIEWER_LABEL}` })
      .getByRole("group", { name: "Firma", exact: true });
    await company.getByRole("checkbox", { name: "Odczyt" }).uncheck();
    await expect(company.getByRole("checkbox", { name: "Odczyt" })).not.toBeChecked();
    await expectSaved(page);

    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
    await openTool(page, "Uprawnienia");
    const savedViewer = await roleCardByLabel(page.getByRole("region", { name: "Role i uprawnienia" }), VIEWER_LABEL);
    await expect(savedViewer.getByRole("region", { name: `Uprawnienia danych: ${VIEWER_LABEL}` })
      .getByRole("group", { name: "Firma", exact: true }).getByRole("checkbox", { name: "Odczyt" })).not.toBeChecked();
    await openTool(page, "Builder");
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);
  const main = runtime.getByRole("main");
  const navigation = runtime.getByRole("navigation", { name: "Nawigacja aplikacji" });
  const roleSwitch = runtime.getByRole("combobox", { name: "Testuj jako" });
  const token = new URLSearchParams(new URL(previewUrl).hash.slice(1)).get("token");
  expect(token).toBeTruthy();
  const runtimeOrigin = new URL(previewUrl).origin;
  const adminHeaders = { "X-Preview-Token": token!, "X-Preview-Role": "admin" };

  const companies = Array.from({ length: 27 }, (_, index) => COMPANY_PREFIX + String(index).padStart(3, "0"));
  await test.step("seed synthetic target rows and reject an invalid relation ID", async () => {
    for (const name of companies) {
      const response = await request.post(runtimeOrigin + "/api/runtime/crm_company", {
        headers: adminHeaders,
        data: { name },
      });
      expect(response.status(), `creating ${name}`).toBe(201);
    }
    const invalid = await request.post(runtimeOrigin + "/api/runtime/crm_contact", {
      headers: adminHeaders,
      data: { full_name: "Nieprawidłowa relacja E2E", company_id: 999_999_999 },
    });
    expect(invalid.status()).toBe(422);
  });

  await test.step("create a related contact through the accessible, paginated picker", async () => {
    await expect(roleSwitch).toHaveValue("admin");
    await navigation.getByRole("button", { name: "Kontakty", exact: true }).click();
    await expect(main.getByRole("heading", { name: "Kontakty", level: 1 })).toBeVisible();

    const picker = main.locator(".bs-relation-picker").first();
    const search = picker.getByRole("searchbox", { name: "Szukaj w polu Firma" });
    const companySelect = picker.getByRole("combobox", { name: "Firma" });
    await expect(search).toBeVisible();
    await expect(companySelect).toHaveAttribute("aria-label", "Firma");
    const pagination = picker.getByRole("navigation", { name: "Stronicowanie pola Firma" });
    await expect(pagination.getByText("1–25 z 27")).toBeVisible();
    await pagination.getByRole("button", { name: "Następna" }).click();
    await expect(pagination.getByText("26–27 z 27")).toBeVisible();
    await expect(companySelect.getByRole("option", { name: companies[26]!, exact: true })).toHaveCount(1);

    await search.fill("brak-takiej-firmy");
    await expect(picker.getByRole("status").filter({ hasText: "Brak rekordów encji" })).toBeVisible();
    await expect(companySelect.locator("option")).toHaveCount(1);

    await search.fill(companies[26]!);
    await expect(companySelect.getByRole("option", { name: companies[26]!, exact: true })).toHaveCount(1);
    await companySelect.focus();
    await companySelect.press("ArrowDown");
    await companySelect.press("ArrowDown");
    await companySelect.press("Enter");
    await expect(companySelect).toHaveValue(String(27));

    await main.getByRole("textbox", { name: "Imię i nazwisko" }).fill(CONTACT_NAME);
    await main.getByRole("button", { name: "Dodaj kontakt", exact: true }).click();
    await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
    const contactRow = main.getByRole("row").filter({ hasText: CONTACT_NAME });
    await expect(contactRow.getByRole("cell", { name: companies[26]!, exact: true })).toBeVisible();
  });

  await test.step("update the relation through the row editor and retain the canonical target ID", async () => {
    const contactRow = main.getByRole("row").filter({ hasText: CONTACT_NAME });
    await contactRow.getByRole("button", { name: /^Edytuj rekord / }).click();
    const editor = main.locator("form.bs-table-row-editor");
    const companySelect = editor.getByRole("combobox", { name: "Firma" });
    const search = editor.getByRole("searchbox", { name: "Szukaj w polu Firma" });
    await search.fill(companies[0]!);
    await expect(companySelect.getByRole("option", { name: companies[0]!, exact: true })).toHaveCount(1);
    await companySelect.selectOption({ label: companies[0]! });
    await editor.getByRole("button", { name: "Zapisz zmiany" }).click();
    await expect(editor).toHaveCount(0);
    await expect(contactRow.getByRole("cell", { name: companies[0]!, exact: true })).toBeVisible();
  });

  await test.step("the role without company READ permission cannot enumerate or select company records", async () => {
    // Preview roles share one synthetic user_id. The backend suite separately checks
    // own-scope isolation with distinct principals; this E2E verifies denied READ.
    const deniedHeaders = { ...adminHeaders, "X-Preview-Role": VIEWER_ROLE };
    const deniedList = await request.get(runtimeOrigin + "/api/runtime/crm_company?limit=25&offset=0", { headers: deniedHeaders });
    expect(deniedList.status()).toBe(403);
    expect(await deniedList.text()).not.toContain(COMPANY_PREFIX);

    await roleSwitch.selectOption(VIEWER_ROLE);
    await expect(roleSwitch).toHaveValue(VIEWER_ROLE);
    await expect(navigation.getByRole("button", { name: "Firmy", exact: true })).toHaveCount(0);
    await navigation.getByRole("button", { name: "Kontakty", exact: true }).click();
    const picker = main.locator(".bs-relation-picker").first();
    const companySelect = picker.getByRole("combobox", { name: "Firma" });
    await expect(picker.getByRole("alert")).toBeVisible();
    await expect(companySelect.getByRole("option", { name: /Relacja Firma/ })).toHaveCount(0);
    await expect(main.getByText(companies[0]!, { exact: true })).toHaveCount(0);
    await expect(main.getByText(companies[26]!, { exact: true })).toHaveCount(0);
  });

  expect(runtimeErrors).toEqual([]);
  await runtime.close();
  await page.getByRole("button", { name: "Zatrzymaj", exact: true }).click();
  await expect(page.getByRole("button", { name: "Uruchom Live Preview" })).toBeVisible();
});
