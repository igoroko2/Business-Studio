import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  addCustomerEntity,
  createBlankProject,
  deploymentKey,
  expectSaved,
  openTool,
  setSimulatedHealth,
  simulationLicense,
} from "./support";

// Stage 8 acceptance 8, the error states of test deployment in the Builder, end to end in
// the simulated Deployment Manager (no Docker, no real Runtime; the license is checked for
// real against this run's test key):
// - invalid license JSON is caught before anything is sent;
// - a deployment that fails its health check is listed as failed and nothing becomes active;
// - a rollback that fails keeps the current version, explains both failures, and marks the
//   stored health of the active deployment as unconfirmed until a new check.
// The happy path is e2e/release-deploy-simulated.spec.ts.
const PROJECT_NAME = "E2E Wdrożenie stany błędów";

test.afterEach(() => setSimulatedHealth(true));

async function openReleases(page: Page): Promise<Locator> {
  await openTool(page, "Wydania");
  return page.getByRole("main").filter({ has: page.getByRole("heading", { name: "Wydania aplikacji" }) });
}

async function publishLatest(panel: Locator) {
  const history = panel.getByRole("region", { name: "Historia wydań" });
  await history.getByRole("button", { name: "Opublikuj wydanie" }).click();
  await expect(history.getByRole("button", { name: "Opublikuj wydanie" })).toHaveCount(0);
}

test("deployments: invalid license, a failed health check and a failed rollback are reported honestly", async ({ page }) => {
  await createBlankProject(page, PROJECT_NAME);
  await addCustomerEntity(page);
  await expectSaved(page);
  let panel = await openReleases(page);
  const connection = panel.getByRole("region", { name: "Połączenie z Deployment Managerem" });
  await connection.getByLabel("Klucz Deployment Managera").fill(deploymentKey());
  await connection.getByRole("button", { name: "Połącz", exact: true }).click();
  await panel.getByRole("region", { name: "Przygotuj szkic wydania" }).getByRole("button", { name: "Utwórz rejestr i pierwsze wydanie" }).click();
  await publishLatest(panel);

  const deployments = panel.getByRole("region", { name: "Wdrożenia testowe" });
  const active = deployments.getByLabel("Aktywne wdrożenie");
  const health = active.locator(".bs-deployment-health");
  const history = deployments.getByRole("list", { name: "Historia wdrożeń" });
  const appId = await panel.locator(".bs-release-app-id").getAttribute("title");
  const installationId = (await deployments.locator(".bs-release-project code").textContent())?.trim();
  expect(appId).toBeTruthy();
  expect(installationId).toBeTruthy();
  const license = simulationLicense(appId!, installationId!);
  const deploy = async (version: string, licenseText: string) => {
    await deployments.getByLabel("Wersja do wdrożenia").selectOption(version);
    await deployments.getByLabel("Licencja (JSON)").fill(licenseText);
    await deployments.getByRole("button", { name: "Wdróż testowo" }).click();
    await deployments.getByRole("button", { name: "Potwierdź wdrożenie" }).click();
  };

  await test.step("invalid license JSON is rejected in the Builder; no request is sent", async () => {
    const requests: string[] = [];
    page.on("request", (request) => {
      if (request.method() === "POST" && new URL(request.url()).pathname.endsWith("/deployments")) requests.push(request.url());
    });
    await deploy("1", "{to nie jest json");
    await expect(deployments.getByRole("alert")).toHaveText("Licencja musi być poprawnym dokumentem JSON.");
    await expect(active).toContainText("Brak aktywnego wdrożenia.");
    expect(requests).toEqual([]);
  });

  await test.step("a deployment that fails its health check is listed as failed and does not become active", async () => {
    setSimulatedHealth(false);
    await deploy("1", license);
    await expect(deployments.getByRole("alert")).toHaveText("Nowy Runtime nie przeszedł kontroli zdrowia.");
    await expect(active).toContainText("Brak aktywnego wdrożenia.");
    await expect(history.getByRole("listitem")).toHaveCount(1);
    await expect(history.getByRole("listitem").first()).toContainText("Nieudane");
    await expect(history.getByRole("listitem").first()).toContainText("Kontrola nieudana");
    // A failed attempt is not offered as a rollback target.
    await expect(history.getByRole("button", { name: "Przywróć tę wersję" })).toHaveCount(0);
  });

  await test.step("once healthy, the same release deploys and the old failure does not cast doubt on it", async () => {
    setSimulatedHealth(true);
    await deploy("1", license);
    await expect(deployments.getByRole("status")).toContainText("Wdrożono wersję 1. Kontrola zdrowia: zdrowe.");
    await expect(active).toContainText("v0.1.0");
    await expect(health).toHaveText(/^Zdrowe/);
    await expect(health).toHaveClass(/is-healthy/);
  });

  await test.step("deploy a second release to have a rollback target", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await expectSaved(page);
    panel = await openReleases(page);
    await panel.getByRole("region", { name: "Połączenie z Deployment Managerem" }).getByRole("button", { name: "Połącz", exact: true }).click();
    await panel.getByRole("region", { name: "Przygotuj szkic wydania" }).getByRole("button", { name: "Utwórz szkic z zapisanego Blueprintu" }).click();
    await publishLatest(panel);
    await deploy("2", "");
    await expect(deployments.getByRole("status")).toContainText("Wdrożono wersję 2.");
    await expect(active).toContainText("v0.1.1");
  });

  await test.step("a failed rollback keeps the current version and asks for a new health check", async () => {
    setSimulatedHealth(false);
    await history.getByRole("button", { name: "Przywróć tę wersję" }).click();
    await deployments.getByRole("group", { name: "Potwierdzenie operacji" }).getByRole("button", { name: "Potwierdź przywrócenie" }).click();
    const alert = deployments.getByRole("alert");
    await expect(alert).toContainText("Rollback nie powiódł się (Przywrócona wersja nie przeszła kontroli zdrowia.)");
    await expect(alert).toContainText("nie udało się też przywrócić aktywnego Runtime");
    await expect(active).toContainText("v0.1.1");
    // The stored "Zdrowe" predates the failed rollback: the primary state is "Niepotwierdzone"
    // and the old result is only history until a fresh check succeeds.
    await expect(health).toHaveText(/^Niepotwierdzone/);
    await expect(health).toHaveClass(/is-unconfirmed/);
    await expect(health).not.toHaveClass(/is-healthy/);
    await expect(health).toContainText("ostatnia kontrola przed nieudaną operacją: zdrowe");
    await expect(active.getByRole("note")).toContainText("Kliknij „Sprawdź zdrowie”");
    await expect(history.getByRole("listitem").filter({ hasText: "Nieudane" })).toHaveCount(2);

    await deployments.getByRole("button", { name: "Sprawdź zdrowie" }).click();
    await expect(deployments.getByRole("status")).toHaveText("Kontrola zdrowia: niezdrowe.");
    await expect(health).toHaveText(/^Niezdrowe/);
    await expect(health).toHaveClass(/is-unhealthy/);
  });

  await test.step("after recovery a health check confirms the active version again", async () => {
    setSimulatedHealth(true);
    await deployments.getByRole("button", { name: "Sprawdź zdrowie" }).click();
    await expect(deployments.getByRole("status")).toHaveText("Kontrola zdrowia: zdrowe.");
    await expect(active).toContainText("v0.1.1");
    await expect(health).toHaveText(/^Zdrowe/);
    await expect(health).toHaveClass(/is-healthy/);
    await expect(active.getByRole("note")).toHaveCount(0);
  });
});
