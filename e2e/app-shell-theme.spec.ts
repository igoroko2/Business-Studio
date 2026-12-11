import { expect, test, type Page } from "@playwright/test";

import {
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Stage 8 criteria 2 and 5: menu with pages, a layout arranged on the Canvas, the
// application theme and a phone-specific layout, all configured without JSON and checked
// in the real Live Preview Runtime. Synthetic project only.
const PROJECT_NAME = "E2E wygląd i menu";
const BRAND = "ACME Test";
const PRIMARY = "#0F766E";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

async function gridColumnCount(page: Page, selector: string): Promise<number> {
  return page.locator(selector).first().evaluate((element) => (
    getComputedStyle(element).gridTemplateColumns.split(" ").filter(Boolean).length
  ));
}

test("app shell: menu pages, theme and a phone layout configured in the Builder are applied by Live Preview", async ({ page, context }) => {
  await createBlankProject(page, PROJECT_NAME);
  await openTool(page, "Builder");
  await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
  const inspector = page.getByRole("complementary", { name: "Inspektor" });
  const layers = page.getByRole("list", { name: "Warstwy strony" });

  await test.step("arrange three cards in a three-column grid, one column on phones", async () => {
    await page.getByRole("button", { name: "Dodaj Kontener", exact: true }).click();
    await layers.getByRole("button", { name: /^Kontener\b/ }).click();
    await inspector.getByRole("tab", { name: "Układ", exact: true }).click();
    await inspector.getByRole("combobox", { name: "Układ", exact: true }).selectOption("grid");
    await inspector.getByRole("spinbutton", { name: "Kolumny siatki", exact: true }).fill("3");
    for (let index = 0; index < 3; index += 1) {
      await layers.getByRole("button", { name: /^Kontener\b/ }).click();
      await page.getByRole("button", { name: "Dodaj Karta", exact: true }).click();
    }
    await expect(layers.getByRole("button", { name: /^Karta\b/ })).toHaveCount(3);

    await page.getByRole("group", { name: "Rozmiar podglądu aplikacji" }).getByRole("button", { name: "Telefon" }).click();
    await layers.getByRole("button", { name: /^Kontener\b/ }).click();
    await inspector.getByRole("tab", { name: "Responsywność", exact: true }).click();
    await inspector.getByRole("spinbutton", { name: "Kolumny siatki" }).fill("1");
    await page.getByRole("group", { name: "Rozmiar podglądu aplikacji" }).getByRole("button", { name: "Desktop" }).click();
    await expectSaved(page);
  });

  await test.step("add a second page nested under the dashboard in the menu", async () => {
    await page.getByRole("button", { name: "+ Nowa strona" }).click();
    await page.getByLabel("Nazwa strony").fill("Raporty");
    await page.getByRole("button", { name: "Dodaj stronę" }).click();
    await page.getByLabel("Pozycja menu").selectOption({ label: "Pulpit" });
    await expectSaved(page);
  });

  await test.step("set the brand, colour, dark appearance and top navigation", async () => {
    await openTool(page, "Motyw");
    const theme = page.getByRole("region", { name: "Wygląd aplikacji" });
    await theme.getByLabel("Kolor główny aplikacji").fill(PRIMARY.toLowerCase());
    await theme.getByLabel("Motyw aplikacji").selectOption("dark");
    await theme.getByLabel("Nawigacja").selectOption("top");
    await theme.getByLabel("Nazwa marki w nagłówku").fill(BRAND);
    await expect(theme.getByText(PRIMARY, { exact: true })).toBeVisible();
    await expectSaved(page);
  });

  await test.step("the configuration survives reopening the project", async () => {
    await page.reload();
    await openTool(page, "Motyw");
    const theme = page.getByRole("region", { name: "Wygląd aplikacji" });
    await expect(theme.getByLabel("Motyw aplikacji")).toHaveValue("dark");
    await expect(theme.getByLabel("Nawigacja")).toHaveValue("top");
    await expect(theme.getByLabel("Nazwa marki w nagłówku")).toHaveValue(BRAND);
    await openTool(page, "Builder");
  });

  const previewUrl = await startLivePreview(page);
  const runtime = await context.newPage();
  const runtimeErrors: string[] = [];
  runtime.on("pageerror", (error) => runtimeErrors.push(error.message));
  await runtime.setViewportSize({ width: 1280, height: 800 });
  await runtime.goto(previewUrl);
  await expect(runtime.getByText("Podgląd używa odizolowanych danych testowych.")).toBeVisible();

  await test.step("Runtime applies the theme to the application shell", async () => {
    const app = runtime.locator(".runtime-app");
    await expect(runtime.getByRole("banner")).toContainText(BRAND);
    await expect(app).toHaveAttribute("data-appearance", "dark");
    await expect(runtime.locator(".runtime-layout")).toHaveAttribute("data-navigation", "top");
    expect(await app.evaluate((element) => getComputedStyle(element).getPropertyValue("--app-primary").trim().toUpperCase())).toBe(PRIMARY);
    expect(await app.evaluate((element) => getComputedStyle(element).backgroundColor)).toBe("rgb(17, 24, 39)");
  });

  await test.step("the menu shows the nested page and navigates to it", async () => {
    const nav = runtime.getByRole("navigation", { name: "Nawigacja aplikacji" });
    await expect(nav.getByRole("button", { name: "Pulpit" })).toHaveAttribute("aria-current", "page");
    const nested = nav.locator("li", { has: runtime.getByRole("button", { name: "Pulpit" }) }).locator("ul").getByRole("button", { name: "Raporty" });
    // Top navigation keeps submenus closed until the parent is hovered or focused.
    await expect(nested).toBeHidden();
    await nav.getByRole("button", { name: "Pulpit" }).hover();
    await expect(nested).toBeVisible();
    await nested.click();
    await expect(runtime.getByRole("main").getByRole("heading", { name: "Raporty", level: 1 })).toBeVisible();
    await nav.getByRole("button", { name: "Pulpit" }).click();
    await expect(runtime.getByRole("main").getByRole("heading", { name: "Pulpit", level: 1 })).toBeVisible();
  });

  await test.step("the grid has three columns on desktop and one on a phone", async () => {
    const grid = ".runtime-content .bs-node-children:has(> .bs-card)";
    await expect.poll(() => gridColumnCount(runtime, grid)).toBe(3);
    await runtime.setViewportSize({ width: 390, height: 844 });
    await expect.poll(() => gridColumnCount(runtime, grid)).toBe(1);
  });

  expect(runtimeErrors).toEqual([]);
});
