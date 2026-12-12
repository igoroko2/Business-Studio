import { expect, test, type Locator, type Page } from "@playwright/test";

// The E2E server uses a throwaway data root. This scenario creates no customer data,
// starts no preview, and performs Builder actions through keyboard events only.
const PROJECT_NAME = "E2E obsługa Buildera klawiaturą";

async function tabUntilFocused(page: Page, target: Locator, maxTabs = 12): Promise<void> {
  for (let index = 0; index < maxTabs; index += 1) {
    await page.keyboard.press("Tab");
    if (await target.evaluate((element) => document.activeElement === element)) return;
  }
  throw new Error(`Nie udało się przejść klawiszem Tab do kontrolki: ${await target.getAttribute("aria-label")}`);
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
  await start.focus();
  await page.keyboard.press("Enter");

  const projectName = page.getByLabel("Nazwa projektu");
  await expect(projectName).toBeVisible();
  await projectName.focus();
  await page.keyboard.press("Control+A");
  await page.keyboard.type(PROJECT_NAME);

  const create = page.getByRole("button", { name: "Utwórz projekt", exact: true });
  await create.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
}

async function addComponentWithKeyboard(page: Page, query: string, label: string): Promise<Locator> {
  const search = page.getByRole("searchbox", { name: "Szukaj komponentu" });
  await search.focus();
  await page.keyboard.press("Control+A");
  await page.keyboard.type(query);
  await expect(search).toHaveValue(query);

  const count = page.getByText(/^1 z \d+ komponentów$/);
  await expect(count).toBeVisible();
  await expect(count).toHaveAttribute("aria-live", "polite");

  const category = page.getByRole("combobox", { name: "Filtruj kategorię komponentów" });
  const component = page.getByRole("button", { name: `Dodaj ${label}`, exact: true });
  await tabUntilFocused(page, category);
  await tabUntilFocused(page, component);
  await expectKeyboardFocus(component);
  await page.keyboard.press("Enter");
  return component;
}

async function setInspectorTextWithKeyboard(page: Page, value: string): Promise<void> {
  const inspector = page.getByRole("complementary", { name: "Inspektor" });
  const text = inspector.getByRole("textbox", { name: "Napis", exact: true });
  await text.focus();
  await page.keyboard.press("Control+A");
  await page.keyboard.type(value);
  await expect(text).toHaveValue(value);
}

test("Builder supports the main editing flow without a mouse", async ({ page }) => {
  await createProjectWithKeyboard(page);

  const canvas = page.getByRole("main", { name: "Canvas" });
  await canvas.focus();
  await page.keyboard.press("Tab");
  const createPage = page.getByRole("button", { name: "Utwórz stronę „Pulpit”", exact: true });
  await expectKeyboardFocus(createPage);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Dodaj kontener", exact: true })).toBeVisible();

  const addButton = await addComponentWithKeyboard(page, "Przycisk", "Przycisk");
  await expect(page.getByRole("list", { name: "Warstwy strony" }).getByRole("button", { name: /^Przycisk/ })).toHaveCount(1);

  // The palette control remains available after insertion, so a second keyboard
  // activation creates another instance for the selection and reordering checks.
  await addButton.focus();
  await page.keyboard.press("Enter");

  const tree = page.getByRole("list", { name: "Warstwy strony" });
  const layers = tree.getByRole("button", { name: /^Przycisk/ });
  await expect(layers).toHaveCount(2);

  await layers.nth(0).focus();
  await page.keyboard.press("Enter");
  await expect(layers.nth(0)).toHaveAttribute("aria-pressed", "true");
  await setInspectorTextWithKeyboard(page, "Pierwszy");

  await layers.nth(1).focus();
  await page.keyboard.press("Enter");
  await expect(layers.nth(1)).toHaveAttribute("aria-pressed", "true");
  await setInspectorTextWithKeyboard(page, "Drugi");

  const moveSecondUp = tree.getByRole("button", { name: "Przesuń Drugi w górę", exact: true });
  await moveSecondUp.focus();
  await page.keyboard.press("Enter");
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
  await validate.focus();
  await page.keyboard.press("Enter");

  await expect(
    page.getByRole("status").filter({ hasText: "Błędy do poprawienia:" }),
  ).toContainText(/encj/i);
});
