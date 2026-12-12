import { expect, test, type Locator, type Page } from "@playwright/test";

// The E2E server uses a throwaway data root. This scenario creates no customer data,
// starts no preview, and performs Builder actions through keyboard events only.
const PROJECT_NAME = "E2E obsługa Buildera klawiaturą";

async function tabUntilFocused(page: Page, target: Locator, maxTabs = 150): Promise<void> {
  await expect(target).toBeVisible();
  for (let index = 0; index < maxTabs; index += 1) {
    if (await target.evaluate((element) => document.activeElement === element)) return;
    await page.keyboard.press("Tab");
  }
  throw new Error(`Nie udało się przejść klawiszem Tab do kontrolki: ${await target.getAttribute("aria-label")}`);
}

async function activateWithKeyboard(page: Page, target: Locator): Promise<void> {
  await tabUntilFocused(page, target);
  await expectKeyboardFocus(target);
  await page.keyboard.press("Enter");
}

async function replaceTextWithKeyboard(page: Page, target: Locator, value: string): Promise<void> {
  await tabUntilFocused(page, target);
  await expectKeyboardFocus(target);
  await page.keyboard.press("Control+A");
  await page.keyboard.type(value);
}

async function expectKeyboardFocus(locator: Locator): Promise<void> {
  await expect(locator).toBeFocused();
  expect(await locator.evaluate((element) => element.matches(":focus-visible"))).toBe(true);
}

async function createProjectWithKeyboard(page: Page): Promise<void> {
  await page.goto("/");
  const blankProject = page.getByRole("button", { name: "Pusty projekt" });
  const newProject = page.getByRole("button", { name: "Utwórz nowy projekt" });
  await expect(blankProject.or(newProject)).toBeVisible();

  const start = await blankProject.isVisible() ? blankProject : newProject;
  await activateWithKeyboard(page, start);

  const projectName = page.getByLabel("Nazwa projektu");
  await replaceTextWithKeyboard(page, projectName, PROJECT_NAME);

  const create = page.getByRole("button", { name: "Utwórz projekt", exact: true });
  await activateWithKeyboard(page, create);
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
}

async function addComponentWithKeyboard(page: Page, query: string, label: string): Promise<Locator> {
  const search = page.getByRole("searchbox", { name: "Szukaj komponentu" });
  await replaceTextWithKeyboard(page, search, query);
  await expect(search).toHaveValue(query);

  const count = page.getByText(/^1 z \d+ komponentów$/);
  await expect(count).toBeVisible();
  await expect(count).toHaveAttribute("aria-live", "polite");

  const category = page.getByRole("combobox", { name: "Filtruj kategorię komponentów" });
  const component = page.getByRole("button", { name: `Dodaj ${label}`, exact: true });
  await tabUntilFocused(page, category);
  await expectKeyboardFocus(category);
  await tabUntilFocused(page, component);
  await expectKeyboardFocus(component);
  await page.keyboard.press("Enter");
  return component;
}

async function setInspectorTextWithKeyboard(page: Page, value: string): Promise<void> {
  const inspector = page.getByRole("complementary", { name: "Inspektor" });
  const text = inspector.getByRole("textbox", { name: "Napis", exact: true });
  await replaceTextWithKeyboard(page, text, value);
  await expect(text).toHaveValue(value);
}

test("Builder supports the main editing flow without a mouse", async ({ page }) => {
  await createProjectWithKeyboard(page);

  const createPage = page.getByRole("button", { name: "Utwórz stronę „Pulpit”", exact: true });
  await activateWithKeyboard(page, createPage);
  await expect(page.getByRole("button", { name: "Dodaj kontener", exact: true })).toBeVisible();

  const addButton = await addComponentWithKeyboard(page, "Przycisk", "Przycisk");
  await expect(page.getByRole("list", { name: "Warstwy strony" }).getByRole("button", { name: /^Przycisk/ })).toHaveCount(1);

  // The palette control remains available after insertion, so a second keyboard
  // activation creates another instance for the selection and reordering checks.
  await activateWithKeyboard(page, addButton);

  const tree = page.getByRole("list", { name: "Warstwy strony" });
  const layers = tree.getByRole("button", { name: /^Przycisk/ });
  await expect(layers).toHaveCount(2);

  await activateWithKeyboard(page, layers.nth(0));
  await expect(layers.nth(0)).toHaveAttribute("aria-pressed", "true");
  await setInspectorTextWithKeyboard(page, "Pierwszy");

  await activateWithKeyboard(page, layers.nth(1));
  await expect(layers.nth(1)).toHaveAttribute("aria-pressed", "true");
  await setInspectorTextWithKeyboard(page, "Drugi");

  const moveSecondUp = tree.getByRole("button", { name: "Przesuń Drugi w górę", exact: true });
  await activateWithKeyboard(page, moveSecondUp);
  await expect(layers.nth(0)).toContainText("Drugi");
  await expect(layers.nth(1)).toContainText("Pierwszy");

  // Global undo/redo shortcuts remain active when a tree action has focus.
  await page.keyboard.press("Control+z");
  await expect(layers.nth(0)).toContainText("Pierwszy");
  await expect(layers.nth(1)).toContainText("Drugi");
  await page.keyboard.press("Control+Shift+z");
  await expect(layers.nth(0)).toContainText("Drugi");
  await expect(layers.nth(1)).toContainText("Pierwszy");

  await addComponentWithKeyboard(page, "table", "Tabela");
  const validate = page.getByRole("button", { name: "Sprawdź Blueprint", exact: true });
  await activateWithKeyboard(page, validate);

  await expect(
    page.getByRole("status").filter({ hasText: "Błędy do poprawienia:" }),
  ).toContainText(/encj/i);
});
