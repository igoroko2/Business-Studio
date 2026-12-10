import { expect, test } from "@playwright/test";

import { addCustomerEntity, createBlankProject, deploymentKey, expectSaved, openTool } from "./support";

// Stage 8 acceptance 8, deployment UI on the existing Deployment Manager API. The E2E
// Studio has no license trust store and no Docker, so the real API refuses the deployment
// before starting anything: this checks the confirmation step, that the request really
// reaches the API, and that the refusal is shown without a fake "active" deployment.
// A successful deployment, health check and rollback need the simulated deployment mode
// requested from the backend (see docs/stages/STAGE_08.md).
const PROJECT_NAME = "E2E Wdrożenie testowe";

test("deployments: a published release can be sent to test deployment and a refusal is reported honestly", async ({ page }) => {
  await createBlankProject(page, PROJECT_NAME);
  await addCustomerEntity(page);
  await expectSaved(page);
  await openTool(page, "Wydania");
  const panel = page.getByRole("main").filter({ has: page.getByRole("heading", { name: "Wydania aplikacji" }) });
  const connection = panel.getByRole("region", { name: "Połączenie z Deployment Managerem" });
  await connection.getByLabel("Klucz Deployment Managera").fill(deploymentKey());
  await connection.getByRole("button", { name: "Połącz", exact: true }).click();
  await panel.getByRole("region", { name: "Przygotuj szkic wydania" }).getByRole("button", { name: "Utwórz rejestr i pierwsze wydanie" }).click();
  const deployments = panel.getByRole("region", { name: "Wdrożenia testowe" });

  await test.step("before publishing there is nothing to deploy", async () => {
    await expect(deployments).toContainText("Brak aktywnego wdrożenia.");
    await expect(deployments).toContainText("Opublikuj wydanie, aby można je było wdrożyć testowo.");
    await expect(deployments.getByRole("button", { name: "Wdróż testowo" })).toHaveCount(0);
  });

  await test.step("a published release is offered for deployment, behind a confirmation", async () => {
    await panel.getByRole("region", { name: "Historia wydań" }).getByRole("button", { name: "Opublikuj wydanie" }).click();
    await expect(deployments.getByLabel("Wersja do wdrożenia")).toHaveValue("1");
    await deployments.getByRole("button", { name: "Wdróż testowo" }).click();
    const confirmation = deployments.getByRole("group", { name: "Potwierdzenie operacji" });
    await expect(confirmation).toContainText("przełączy go dopiero po pozytywnej kontroli zdrowia");
    await confirmation.getByRole("button", { name: "Anuluj" }).click();
    await expect(confirmation).toHaveCount(0);
  });

  await test.step("the Deployment Manager refusal is shown and no deployment appears", async () => {
    await deployments.getByRole("button", { name: "Wdróż testowo" }).click();
    const response = page.waitForResponse((candidate) =>
      candidate.request().method() === "POST" && new URL(candidate.url()).pathname.endsWith("/deployments"));
    await deployments.getByRole("button", { name: "Potwierdź wdrożenie" }).click();
    expect((await response).status()).toBeGreaterThanOrEqual(400);
    await expect(deployments.getByRole("alert")).toContainText("magazynu zaufanych kluczy licencji");
    await expect(deployments).toContainText("Brak aktywnego wdrożenia.");
    await expect(deployments.getByRole("list", { name: "Historia wdrożeń" })).toHaveCount(0);
  });
});
