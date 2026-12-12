import { expect, test, type Locator, type Page } from "@playwright/test";

import { createBlankProject, startLivePreview, stopLeftoverPreviews } from "./support";

const PROJECT_NAME = "E2E responsywność formularza i tabeli";
const SEEDED_CONTACT_COUNT = 25;

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

async function expectInsideViewport(locator: Locator, width: number): Promise<void> {
  const box = await locator.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(width + 1);
}

async function expectNoPageHorizontalOverflow(page: Page, width: number): Promise<void> {
  await expect.poll(() => page.evaluate(() => {
    const root = document.documentElement;
    if (root.scrollWidth <= root.clientWidth + 1) return true;
    const offenders = Array.from(document.querySelectorAll<HTMLElement>("body *"))
      .map((element) => {
        const rect = element.getBoundingClientRect();
        const style = getComputedStyle(element);
        return {
          tag: element.tagName,
          className: typeof element.className === "string" ? element.className : "",
          id: element.id,
          left: Math.round(rect.left),
          right: Math.round(rect.right),
          width: Math.round(rect.width),
          scrollWidth: element.scrollWidth,
          clientWidth: element.clientWidth,
          overflowX: style.overflowX,
        };
      })
      .filter((element) => element.right > root.clientWidth + 1 || element.left < -1)
      .slice(0, 12);
    return JSON.stringify({
      viewport: root.clientWidth,
      documentWidth: root.scrollWidth,
      offenders,
    });
  })).toBe(true);
  expect(await page.evaluate(() => document.documentElement.clientWidth)).toBe(width);
}

test("CRM Runtime form and table work on phone and tablet widths", async ({ page, context, request }) => {
  test.setTimeout(120_000);

  await createBlankProject(page, "E2E projekt przed CRM responsywnym");
  await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
  const newProject = page.getByRole("dialog", { name: "Nowy projekt" });
  await newProject.getByRole("button", { name: "Utwórz z szablonu" }).click();
  const templateDialog = page.getByRole("dialog", { name: "Utwórz projekt z szablonu" });
  await templateDialog.locator(".bs-template-list").getByText("CRM dla firmy usługowej").click();
  await templateDialog.getByLabel("Nazwa nowego projektu").fill(PROJECT_NAME);
  await templateDialog.getByRole("button", { name: "Utwórz projekt" }).click();
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);

  const previewUrl = await startLivePreview(page);
  const preview = new URL(previewUrl);
  const token = new URLSearchParams(preview.hash.slice(1)).get("token");
  expect(token).toBeTruthy();

  // Seed the first table page through the isolated Preview Runtime API. The records
  // are synthetic and let this E2E exercise real server pagination without 25 UI saves.
  const contactsApi = new URL("/api/runtime/crm_contact", preview.origin).toString();
  for (let index = 0; index < SEEDED_CONTACT_COUNT; index += 1) {
    const response = await request.post(contactsApi, {
      headers: {
        "X-Preview-Token": token!,
        "X-Preview-Role": "crm_manager",
      },
      data: { full_name: "Kontakt syntetyczny " + String(index).padStart(2, "0") },
    });
    expect(response.status(), await response.text()).toBe(201);
  }

  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  const runtimeUrl = new URL(previewUrl);
  runtimeUrl.searchParams.set("role", "crm_manager");

  let createdContactCount = 0;
  for (const viewport of [
    { name: "telefon", width: 390, height: 844 },
    { name: "tablet", width: 768, height: 1024 },
  ]) {
    await test.step("form and table remain usable at " + viewport.name + " width", async () => {
      await runtime.setViewportSize({ width: viewport.width, height: viewport.height });
      await runtime.goto(runtimeUrl.toString());

      const main = runtime.getByRole("main");
      const navigation = runtime.getByRole("navigation", { name: "Nawigacja aplikacji" });
      await navigation.getByRole("button", { name: "Kontakty", exact: true }).click();
      await expect(main.getByRole("heading", { name: "Kontakty", level: 1 })).toBeVisible();
      await expect(main.getByRole("row").filter({ hasText: "Kontakt syntetyczny 00" })).toHaveCount(1);
      const tableScroll = main.locator(".bs-table-scroll");
      await expect(tableScroll).toBeVisible();
      if (viewport.width === 390) {
        const initialScrollWidth = await tableScroll.evaluate((element) => element.scrollWidth);
        const initialClientWidth = await tableScroll.evaluate((element) => element.clientWidth);
        expect(initialScrollWidth).toBeGreaterThan(initialClientWidth);
        await tableScroll.evaluate((element) => { element.scrollLeft = element.scrollWidth; });
        expect(await tableScroll.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0);
        await tableScroll.evaluate((element) => { element.scrollLeft = 0; });
      }
      await expectNoPageHorizontalOverflow(runtime, viewport.width);

      const form = main.locator("form.bs-form");
      const nameInput = form.getByRole("textbox", { name: "Imię i nazwisko" });
      const companySelect = form.getByRole("combobox", { name: "Firma" });
      const submit = form.getByRole("button", { name: "Dodaj kontakt", exact: true });
      await expect(nameInput).toBeVisible();
      await expect(companySelect).toBeVisible();
      await expect(submit).toBeVisible();
      expect(await nameInput.evaluate((element) => (element as HTMLInputElement).required)).toBe(true);
      await expectInsideViewport(nameInput, viewport.width);
      await expectInsideViewport(companySelect, viewport.width);
      await expectInsideViewport(submit, viewport.width);

      // Empty required fields must block submission without creating a record.
      await submit.click();
      await expect(nameInput).toBeFocused();
      expect(await nameInput.evaluate((element) => (element as HTMLInputElement).validity.valueMissing)).toBe(true);
      await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toHaveCount(0);

      const createdName = "ZZZ responsywny " + viewport.name;
      await nameInput.fill(createdName);
      await submit.click();
      await expect(main.getByRole("status").filter({ hasText: "Rekord został zapisany." })).toBeVisible();
      createdContactCount += 1;
      // The table is sorted by record ID, so the newly created record belongs on page 2.
      await expect(main.getByRole("status").filter({ hasText: `z ${SEEDED_CONTACT_COUNT + createdContactCount} rekordów` })).toBeVisible();
      await expectNoPageHorizontalOverflow(runtime, viewport.width);

      const pagination = main.getByRole("navigation", { name: "Stronicowanie tabeli" });
      await pagination.scrollIntoViewIfNeeded();
      await expect(pagination).toContainText("Strona 1 z 2");
      await expectInsideViewport(pagination.getByRole("button", { name: "Następna" }), viewport.width);
      await pagination.getByRole("button", { name: "Następna" }).click();
      await expect(pagination).toContainText("Strona 2 z 2");

      const row = main.getByRole("row").filter({ hasText: createdName });
      await expect(row).toHaveCount(1);
      await row.getByRole("button", { name: /^Edytuj rekord / }).click();
      const editor = main.locator("form.bs-table-row-editor");
      await expect(editor).toBeVisible();
      const editorName = editor.getByRole("textbox", { name: "Imię i nazwisko" });
      await expect(editorName).toHaveValue(createdName);
      await editorName.scrollIntoViewIfNeeded();
      await expectInsideViewport(editorName, viewport.width);
      await expectNoPageHorizontalOverflow(runtime, viewport.width);
      await editor.getByRole("button", { name: "Anuluj" }).click();
      await expect(editor).toHaveCount(0);
    });
  }

  expect(runtimeErrors).toEqual([]);
  await runtime.close();
});
