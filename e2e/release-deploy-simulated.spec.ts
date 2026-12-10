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

// Stage 8 acceptance 8 end to end in the Deployment Manager simulation: deploy a published
// release, check its health, deploy a newer release, roll back to the previous one and see
// a failed health check. Nothing starts Docker or a real Runtime (the simulation only logs
// the commands); the license is checked for real against this run's test key.
const PROJECT_NAME = "E2E Wdrożenie symulowane";

test.afterEach(() => setSimulatedHealth(true));

async function publishLatest(panel: Locator) {
  const history = panel.getByRole("region", { name: "Historia wydań" });
  await history.getByRole("button", { name: "Opublikuj wydanie" }).click();
  await expect(history.getByRole("button", { name: "Opublikuj wydanie" })).toHaveCount(0);
}

async function deploy(deployments: Locator, version: string, license = "") {
  await deployments.getByLabel("Wersja do wdrożenia").selectOption(version);
  await deployments.getByLabel("Licencja (JSON)").fill(license);
  await deployments.getByRole("button", { name: "Wdróż testowo" }).click();
  await deployments.getByRole("button", { name: "Potwierdź wdrożenie" }).click();
}

function activeVersion(deployments: Locator): Locator {
  return deployments.getByLabel("Aktywne wdrożenie");
}

async function openReleases(page: Page): Promise<Locator> {
  await openTool(page, "Wydania");
  return page.getByRole("main").filter({ has: page.getByRole("heading", { name: "Wydania aplikacji" }) });
}

test("deployments: deploy, health check, rollback and a failed health check in the simulated Deployment Manager", async ({ page }) => {
  await createBlankProject(page, PROJECT_NAME);
  await addCustomerEntity(page);
  await expectSaved(page);
  const panel = await openReleases(page);
  const connection = panel.getByRole("region", { name: "Połączenie z Deployment Managerem" });
  await connection.getByLabel("Klucz Deployment Managera").fill(deploymentKey());
  await connection.getByRole("button", { name: "Połącz", exact: true }).click();
  await panel.getByRole("region", { name: "Przygotuj szkic wydania" }).getByRole("button", { name: "Utwórz rejestr i pierwsze wydanie" }).click();
  await publishLatest(panel);
  const deployments = panel.getByRole("region", { name: "Wdrożenia testowe" });

  await test.step("the first deployment needs a license and becomes active and healthy", async () => {
    await expect(deployments.getByRole("note")).toContainText("Tryb symulacji");
    const appId = await panel.locator(".bs-release-app-id").getAttribute("title");
    const installationId = (await deployments.locator(".bs-release-project code").textContent())?.trim();
    expect(appId).toBeTruthy();
    expect(installationId).toBeTruthy();

    await deploy(deployments, "1");
    await expect(deployments.getByRole("alert")).toBeVisible();
    await expect(activeVersion(deployments)).toContainText("Brak aktywnego wdrożenia.");

    await deploy(deployments, "1", simulationLicense(appId!, installationId!));
    await expect(deployments.getByRole("status")).toContainText("Wdrożono wersję 1. Kontrola zdrowia: zdrowe.");
    await expect(activeVersion(deployments)).toContainText("v0.1.0");
    await expect(activeVersion(deployments)).toContainText("Aktywne");
    await expect(activeVersion(deployments)).toContainText("Zdrowe");
    await expect(page.locator("body")).not.toContainText("runtime_token");
  });

  await test.step("an explicit health check confirms the active deployment", async () => {
    await deployments.getByRole("button", { name: "Sprawdź zdrowie" }).click();
    await expect(deployments.getByRole("status")).toHaveText("Kontrola zdrowia: zdrowe.");
  });

  await test.step("a newer release deploys with the stored license", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await expectSaved(page);
    const releases = await openReleases(page);
    await releases.getByRole("region", { name: "Połączenie z Deployment Managerem" }).getByRole("button", { name: "Połącz", exact: true }).click();
    const draft = releases.getByRole("region", { name: "Przygotuj szkic wydania" });
    await draft.getByLabel("Opis zmian").fill("Strona Pulpit");
    await draft.getByRole("button", { name: "Utwórz szkic z zapisanego Blueprintu" }).click();
    await publishLatest(releases);
    await deploy(deployments, "2");
    await expect(deployments.getByRole("status")).toContainText("Wdrożono wersję 2.");
    await expect(activeVersion(deployments)).toContainText("v0.1.1");
  });

  await test.step("rollback returns to the previous release", async () => {
    const history = deployments.getByRole("list", { name: "Historia wdrożeń" });
    await expect(history.getByRole("listitem").first()).toContainText("Aktywne");
    await history.getByRole("button", { name: "Przywróć tę wersję" }).click();
    const confirmation = deployments.getByRole("group", { name: "Potwierdzenie operacji" });
    await expect(confirmation).toContainText("Przed przełączeniem powstanie kopia zapasowa");
    await confirmation.getByRole("button", { name: "Potwierdź przywrócenie" }).click();
    await expect(deployments.getByRole("status")).toContainText("Przywrócono wdrożenie wersji 1.");
    await expect(activeVersion(deployments)).toContainText("v0.1.0");
  });

  await test.step("a failed health check is reported and a deployment that fails it does not switch", async () => {
    setSimulatedHealth(false);
    await deployments.getByRole("button", { name: "Sprawdź zdrowie" }).click();
    await expect(deployments.getByRole("status")).toHaveText("Kontrola zdrowia: niezdrowe.");
    await expect(activeVersion(deployments)).toContainText("Niezdrowe");

    await deploy(deployments, "2");
    await expect(deployments.getByRole("alert")).toBeVisible();
    await expect(activeVersion(deployments)).toContainText("v0.1.0");
  });
});
