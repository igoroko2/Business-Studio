import { expect, test } from "@playwright/test";

import { addCustomerEntity, createBlankProject, deploymentKey, expectSaved, openTool } from "./support";

// Stage 8 acceptance 8, the part the Builder exposes today: create the release registry,
// publish an immutable release from the saved Blueprint and keep it unchanged when the
// project moves on. Runs against the real Deployment Manager API of the local Studio
// process with a synthetic key. No deployment, health check or rollback is started:
// the Builder has no UI for them (see docs/stages/STAGE_08.md).
const PROJECT_NAME = "E2E Wydania";

test("releases: a saved Blueprint is published as an immutable release that later drafts do not change", async ({ page }) => {
  await createBlankProject(page, PROJECT_NAME);
  await addCustomerEntity(page);
  await expectSaved(page);
  await openTool(page, "Wydania");
  const panel = page.getByRole("main").filter({ has: page.getByRole("heading", { name: "Wydania aplikacji" }) });
  const connection = panel.getByRole("region", { name: "Połączenie z Deployment Managerem" });
  const keyInput = connection.getByLabel("Klucz Deployment Managera");
  const connect = connection.getByRole("button", { name: "Połącz", exact: true });

  await test.step("a wrong key is rejected by the Deployment Manager and unlocks nothing", async () => {
    await keyInput.fill("zly-klucz-e2e-ktory-nie-pasuje-do-serwera");
    await connect.click();
    await expect(connection.getByRole("alert")).toBeVisible();
    await expect(panel.getByRole("region", { name: "Przygotuj szkic wydania" })).toHaveCount(0);
  });

  const history = panel.getByRole("region", { name: "Historia wydań" });
  const releases = history.getByRole("listitem");

  await test.step("the right key connects; the first draft also creates the registry", async () => {
    await keyInput.fill(deploymentKey());
    await connect.click();
    await expect(connection.getByRole("status")).toHaveText("Projekt nie ma jeszcze rejestru wydań. Utwórz go wraz z pierwszym szkicem.");
    const draft = panel.getByRole("region", { name: "Przygotuj szkic wydania" });
    await draft.getByLabel("Opis zmian").fill("Pierwsze wydanie E2E");
    await draft.getByRole("button", { name: "Utwórz rejestr i pierwsze wydanie" }).click();
    await expect(releases).toHaveCount(1);
    await expect(releases.first()).toContainText("Szkic");
    await expect(releases.first()).toContainText("Pierwsze wydanie E2E");
  });

  let publishedSha = "";
  await test.step("publishing makes the release immutable and does not deploy it", async () => {
    await releases.first().getByRole("button", { name: "Opublikuj wydanie" }).click();
    await expect(connection.getByRole("status")).toHaveText(/Wydanie v1 zostało opublikowane\. Nie uruchomiono wdrożenia\./);
    await expect(releases.first()).toContainText("Opublikowane");
    await expect(releases.first().getByRole("button", { name: "Opublikuj wydanie" })).toHaveCount(0);
    publishedSha = (await releases.first().locator("code").getAttribute("title")) ?? "";
    expect(publishedSha).toMatch(/^[0-9a-f]{64}$/);
  });

  await test.step("a rollback draft is clearly labeled and remains publishable as a new immutable version", async () => {
    const appId = (await panel.locator(".bs-release-app-id").getAttribute("title")) ?? "";
    expect(appId).toBeTruthy();
    const response = await page.request.post(
      `${new URL(page.url()).origin}/api/deployment/apps/${encodeURIComponent(appId)}/rollback/1`,
      { headers: { "X-Deployment-Key": deploymentKey() } },
    );
    expect(response.status()).toBe(201);

    await connect.click();
    await expect(releases).toHaveCount(2);
    const rollbackDraft = releases.filter({ hasText: "Rollback do wersji 1" });
    await expect(rollbackDraft).toContainText("Szkic rollbacku");
    await expect(rollbackDraft.getByRole("button", { name: "Opublikuj wydanie" })).toHaveCount(1);

    await rollbackDraft.getByRole("button", { name: "Opublikuj wydanie" }).click();
    await expect(connection.getByRole("status")).toHaveText(
      "Wydanie v2 zostało opublikowane. Nie uruchomiono wdrożenia.",
    );
    await expect(rollbackDraft).toContainText("Rollback opublikowany");
    await expect(rollbackDraft.getByRole("button", { name: "Opublikuj wydanie" })).toHaveCount(0);
    const original = releases.filter({ hasText: "Pierwsze wydanie E2E" });
    await expect(original.locator(".bs-release-status")).toHaveText("Opublikowane");
    await expect(original.locator("code")).toHaveAttribute("title", publishedSha);
  });

  await test.step("a later change becomes a new draft; the published release keeps its content hash", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "Utwórz stronę „Pulpit”" }).click();
    await expectSaved(page);
    await openTool(page, "Wydania");
    // Switching tools remounts the panel; the key stays only in this Builder session.
    await expect(keyInput).toHaveValue(deploymentKey());
    await connect.click();
    await expect(releases).toHaveCount(2);
    const draftForm = panel.getByRole("region", { name: "Przygotuj szkic wydania" });
    await draftForm.getByLabel("Opis zmian").fill("Dodana strona Pulpit");
    await draftForm.getByRole("button", { name: "Utwórz szkic z zapisanego Blueprintu" }).click();
    await expect(releases).toHaveCount(3);
    const original = releases.filter({ hasText: "Pierwsze wydanie E2E" });
    const rollback = releases.filter({ hasText: "Rollback do wersji 1" });
    const newDraft = releases.filter({ hasText: "Dodana strona Pulpit" });
    await expect(original.locator(".bs-release-status")).toHaveText("Opublikowane");
    await expect(original.locator("code")).toHaveAttribute("title", publishedSha);
    await expect(rollback.locator(".bs-release-status")).toHaveText("Rollback opublikowany");
    await expect(newDraft.locator(".bs-release-status")).toHaveText("Szkic");
    const draftSha = await newDraft.locator("code").getAttribute("title");
    expect(draftSha).toMatch(/^[0-9a-f]{64}$/);
    expect(draftSha).not.toBe(publishedSha);
  });
});
