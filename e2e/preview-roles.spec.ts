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

// Stage 8 acceptance 5–6: configure a role in the Builder, then switch to it in the real
// Live Preview and see the Runtime enforce its data permissions. Preview roles are the
// existing X-Preview-Role test switch of an isolated preview; this does not create user
// accounts and is not an authentication test (SEC-02 is out of scope).
const PROJECT_NAME = "E2E Role w Preview";
const ROLE_LABEL = "Przeglądający";
const ROLE_NAME = "rola_2"; // Identifier the Builder assigns to the second role.
const ADMIN_CUSTOMER = { name: "Klient od Administratora", email: "admin.e2e@example.test" };
const DENIED_CUSTOMER = { name: "Klient Odrzucony", email: "odrzucony.e2e@example.test" };

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

test("roles: a read-only role configured in the Builder is enforced after switching roles in Live Preview", async ({ page, context, request }) => {
  await createBlankProject(page, PROJECT_NAME);
  await addCustomerEntity(page);
  await addCustomerFormAndTable(page);

  await test.step("add a read-only role for customers in the permissions editor", async () => {
    await openTool(page, "Uprawnienia");
    const rolesEditor = page.getByRole("region", { name: "Role i uprawnienia" });
    await rolesEditor.getByRole("button", { name: "+ Dodaj rolę" }).click();
    const roleCard = rolesEditor.locator("article.bs-role-card").nth(1);
    await expect(roleCard.getByLabel("Identyfikator")).toHaveValue(ROLE_NAME);
    await roleCard.getByLabel("Nazwa wyświetlana").fill(ROLE_LABEL);
    const customerAccess = roleCard
      .getByRole("region", { name: `Uprawnienia danych: ${ROLE_LABEL}` })
      .getByRole("group", { name: "Klient" });
    await customerAccess.getByRole("checkbox", { name: "Odczyt" }).check();
    await expect(customerAccess.getByRole("checkbox", { name: "Tworzenie" })).not.toBeChecked();
    await expect(customerAccess.getByRole("checkbox", { name: "Usuwanie" })).not.toBeChecked();
    await expectSaved(page);
  });

  await test.step("reopen the project and confirm the role and its permissions were saved", async () => {
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
    await openTool(page, "Uprawnienia");
    const roleCard = page.getByRole("region", { name: "Role i uprawnienia" }).locator("article.bs-role-card").nth(1);
    await expect(roleCard.getByLabel("Nazwa wyświetlana")).toHaveValue(ROLE_LABEL);
    const customerAccess = roleCard
      .getByRole("region", { name: `Uprawnienia danych: ${ROLE_LABEL}` })
      .getByRole("group", { name: "Klient" });
    await expect(customerAccess.getByRole("checkbox", { name: "Odczyt" })).toBeChecked();
    await expect(customerAccess.getByRole("checkbox", { name: "Tworzenie" })).not.toBeChecked();
    await openTool(page, "Builder");
  });

  expect(await activePreviews(request)).toHaveLength(0);
  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.goto(previewUrl);
  const main = runtime.getByRole("main");
  const roleSwitch = runtime.getByRole("combobox", { name: "Testuj jako" });
  const customerRows = main.getByRole("row").filter({ has: runtime.getByRole("cell") }).filter({ hasNotText: "Brak rekordów." });

  await test.step("as the administrator, create a synthetic customer", async () => {
    await expect(roleSwitch).toHaveValue("admin");
    await main.getByRole("textbox", { name: "Nazwa" }).fill(ADMIN_CUSTOMER.name);
    await main.getByRole("textbox", { name: "Email" }).fill(ADMIN_CUSTOMER.email);
    await main.getByRole("button", { name: "Zapisz", exact: true }).click();
    await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
    await expect(customerRows).toHaveCount(1);
  });

  await test.step("switch to the read-only role: reading works, write controls are gone", async () => {
    // The switch lists roles by their Builder display name; the identifier is the value.
    await expect(roleSwitch.getByRole("option")).toHaveText(["Administrator", ROLE_LABEL]);
    await roleSwitch.selectOption({ label: ROLE_LABEL });
    await expect(roleSwitch).toHaveValue(ROLE_NAME);
    const adminRow = customerRows.filter({ hasText: ADMIN_CUSTOMER.name });
    await expect(adminRow).toHaveCount(1);

    const form = main.locator("form.bs-form");
    await expect(form.getByRole("status")).toHaveText("Bieżąca rola nie może dodawać rekordów: Klient.");
    await expect(form.getByRole("button", { name: "Zapisz", exact: true })).toHaveCount(0);
    await expect(form.getByRole("textbox", { name: "Nazwa" })).toBeDisabled();
    await expect(adminRow.getByRole("button", { name: /^Edytuj rekord / })).toHaveCount(0);
    await expect(adminRow.getByRole("button", { name: /^Usuń rekord / })).toHaveCount(0);
    await expect(adminRow.getByRole("button", { name: /^Historia rekordu / })).toBeVisible();
  });

  await test.step("the Runtime API still rejects writes from the read-only role", async () => {
    // Hiding controls is only a usability hint. Send the same requests the Runtime UI
    // would send for this role (preview token from the URL fragment + X-Preview-Role).
    const url = new URL(previewUrl);
    const headers = {
      "X-Preview-Token": new URLSearchParams(url.hash.slice(1)).get("token") ?? "",
      "X-Preview-Role": ROLE_NAME,
    };
    const created = await request.post(`${url.origin}/api/runtime/klient`, { headers, data: { nazwa: DENIED_CUSTOMER.name, email: DENIED_CUSTOMER.email } });
    expect(created.status()).toBe(403);
    const listed = await request.get(`${url.origin}/api/runtime/klient`, { headers });
    expect(listed.status()).toBe(200);
    const records = await listed.json() as { id: number | string; nazwa?: string }[];
    expect(records.map((record) => record.nazwa)).toEqual([ADMIN_CUSTOMER.name]);
    const deleted = await request.delete(`${url.origin}/api/runtime/klient/${encodeURIComponent(String(records[0]!.id))}`, { headers });
    expect(deleted.status()).toBe(403);

    // A reload re-reads the isolated preview database: nothing was created or deleted.
    await runtime.reload();
    await expect(customerRows).toHaveCount(1);
    await expect(main.getByRole("cell", { name: DENIED_CUSTOMER.name })).toHaveCount(0);
  });

  expect(runtimeErrors).toEqual([]);
  await runtime.close();

  await page.getByRole("button", { name: "Zatrzymaj", exact: true }).click();
  await expect(page.getByRole("button", { name: "Uruchom Live Preview" })).toBeVisible();
  expect(await activePreviews(request)).toHaveLength(0);
});
