import { expect, test } from "@playwright/test";

import { addCustomerEntity, createBlankProject, deploymentKey, expectSaved, openTool } from "./support";

const PROJECT_NAME = "E2E Status rollbacku";

test("release history distinguishes rollback drafts and published rollbacks", async ({ page, request }) => {
  await createBlankProject(page, PROJECT_NAME);
  await addCustomerEntity(page);
  await expectSaved(page);
  await openTool(page, "Wydania");

  const panel = page.getByRole("main").filter({
    has: page.getByRole("heading", { name: "Wydania aplikacji" }),
  });
  const connection = panel.getByRole("region", { name: "Połączenie z Deployment Managerem" });
  await connection.getByLabel("Klucz Deployment Managera").fill(deploymentKey());
  await connection.getByRole("button", { name: "Połącz", exact: true }).click();
  await expect(connection.getByRole("status")).toHaveText(
    "Projekt nie ma jeszcze rejestru wydań. Utwórz go wraz z pierwszym szkicem.",
  );

  const draft = panel.getByRole("region", { name: "Przygotuj szkic wydania" });
  await draft.getByLabel("Opis zmian").fill("Pierwsze wydanie");
  await draft.getByRole("button", { name: "Utwórz rejestr i pierwsze wydanie" }).click();

  const history = panel.getByRole("region", { name: "Historia wydań" });
  const releases = history.getByRole("listitem");
  await expect(releases).toHaveCount(1);
  const originalDraft = releases.first();
  await expect(originalDraft.locator(".bs-release-status")).toHaveText("Szkic");
  await expect(originalDraft.getByRole("button", { name: "Opublikuj wydanie" })).toBeVisible();

  await originalDraft.getByRole("button", { name: "Opublikuj wydanie" }).click();
  await expect(originalDraft.locator(".bs-release-status")).toHaveText("Opublikowane");
  const originalSha = await originalDraft.locator("code").getAttribute("title");
  expect(originalSha).toMatch(/^[0-9a-f]{64}$/);

  const appId = (await panel.locator(".bs-release-app-id").textContent())?.trim() ?? "";
  expect(appId).not.toBe("");
  const rollbackResponse = await request.post(
    "/api/deployment/apps/" + encodeURIComponent(appId) + "/rollback/1",
    {
      headers: { "X-Deployment-Key": deploymentKey() },
      params: { note: "E2E rollback do opublikowanej wersji" },
    },
  );
  expect(rollbackResponse.status()).toBe(201);

  await connection.getByRole("button", { name: "Połącz", exact: true }).click();
  await expect(releases).toHaveCount(2);
  const rollbackDraft = releases.first();
  await expect(rollbackDraft).toContainText("E2E rollback do opublikowanej wersji");
  await expect(rollbackDraft.locator(".bs-release-status")).toHaveText("Szkic rollbacku");
  await expect(rollbackDraft.getByRole("button", { name: "Opublikuj wydanie" })).toBeVisible();

  await rollbackDraft.getByRole("button", { name: "Opublikuj wydanie" }).click();
  await expect(rollbackDraft.locator(".bs-release-status")).toHaveText("Rollback opublikowany");
  await expect(rollbackDraft.getByRole("button", { name: "Opublikuj wydanie" })).toHaveCount(0);

  const original = releases.last();
  await expect(original.locator(".bs-release-status")).toHaveText("Opublikowane");
  await expect(original.locator("code")).toHaveAttribute("title", originalSha!);
});
