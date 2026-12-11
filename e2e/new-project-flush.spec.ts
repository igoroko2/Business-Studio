// Regression: the debounced autosave was cancelled when another project was created
// within ~0.7 s of an edit, so that edit never reached the server.
import { expect, test } from "@playwright/test";

import { createBlankProject, expectSaved } from "./support";

const FIRST = "E2E projekt z ostatnią zmianą";
const SECOND = "E2E kolejny projekt";

test("creating another project right after an edit keeps that edit in the previous project", async ({ page }) => {
  await createBlankProject(page, FIRST);
  await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
  await expectSaved(page);

  // Edit and immediately create another project, before the debounced autosave fires.
  await page.getByRole("button", { name: "Dodaj Tekst" }).click();
  await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
  const dialog = page.getByRole("dialog", { name: "Nowy projekt" });
  await dialog.getByLabel("Nazwa projektu").fill(SECOND);
  await dialog.getByRole("button", { name: "Utwórz projekt" }).click();
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(SECOND);
  await expectSaved(page);

  await page.getByLabel("Projekt", { exact: true }).selectOption({ label: FIRST });
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(FIRST);
  await expect(page.getByRole("list", { name: "Warstwy strony" }).getByRole("button", { name: /^Tekst\b/ })).toHaveCount(1);
});
