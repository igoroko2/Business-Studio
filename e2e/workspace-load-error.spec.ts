import { expect, test, type Page } from "@playwright/test";

import { createBlankProject } from "./support";

// Stage 8 error states: the Builder start screen when the Studio project API is briefly
// unavailable. The Studio process is real; only the failing responses are injected with
// Playwright routing (the API has no switch for an outage), and routing is removed before
// the retry so the recovery reads the real saved project.
const PROJECT_NAME = "E2E Ponowne wczytanie";
const OUTAGE = { status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Studio API jest chwilowo niedostępne (test E2E)." }) };

async function failGet(page: Page, matches: (path: string) => boolean): Promise<() => Promise<void>> {
  const pattern = "**/api/projects**";
  const handler = async (route: Parameters<Parameters<Page["route"]>[1]>[0]) => {
    const request = route.request();
    if (request.method() === "GET" && matches(new URL(request.url()).pathname)) {
      await route.fulfill(OUTAGE);
    } else {
      await route.continue();
    }
  };
  await page.route(pattern, handler);
  return () => page.unroute(pattern, handler);
}

test("start screen: a failed project list offers a retry and no duplicate project, then recovers", async ({ page }) => {
  await createBlankProject(page, PROJECT_NAME);
  const startError = page.getByRole("alert");

  await test.step("the project list cannot be read", async () => {
    const restore = await failGet(page, (path) => path === "/api/projects");
    await page.reload();
    await expect(startError).toContainText("Nie udało się wczytać listy projektów. Zapisane projekty nie zostały usunięte.");
    await expect(startError).toContainText("Studio API jest chwilowo niedostępne (test E2E).");
    await expect(page.getByRole("button", { name: "Pusty projekt" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Utwórz z szablonu" })).toHaveCount(0);
    await expect(page.getByText("Tworzenie projektów będzie dostępne po wczytaniu listy.")).toBeVisible();
    await restore();
  });

  await test.step("retry reads the real list and reopens the saved project", async () => {
    await startError.getByRole("button", { name: "Spróbuj ponownie" }).click();
    await expect(page.getByLabel("Nazwa aplikacji")).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
  });

  await test.step("the list loads but the last project cannot be opened", async () => {
    const restore = await failGet(page, (path) => path.startsWith("/api/projects/"));
    await page.reload();
    await expect(startError).toContainText("Nie udało się otworzyć ostatniego projektu. Wybierz projekt z listy albo spróbuj ponownie.");
    const list = page.getByRole("region", { name: "Ostatnio otwierane" });
    await expect(list.getByRole("button", { name: new RegExp(PROJECT_NAME) })).toBeVisible();
    await expect(page.getByRole("button", { name: "Pusty projekt" })).toBeVisible();
    await restore();
    await list.getByRole("button", { name: new RegExp(PROJECT_NAME) }).click();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
  });
});
