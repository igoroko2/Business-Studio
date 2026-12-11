import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import { createBlankProject, deploymentKey, expectSaved, openTool, setSimulatedHealth, simulationLicense } from "./support";

// Stage 9 (#244): a project created from the CRM template goes through the release and the
// test deployment process, in the Deployment Manager simulation. The simulation checks the
// release, the license and the deployment registry, but it starts no container: this test is
// no proof that a real Runtime container runs (see the PR description for that gap).
// Synthetic projects only.
const PROJECT_NAME = "E2E Wdrożenie projektu z szablonu CRM";

test.afterEach(() => setSimulatedHealth(true));

interface ProjectBlueprint {
  roles: { name: string; label: string; admin?: boolean; pages?: string[] | null }[];
  modules?: { id: string; version: string }[];
  pages: { id: string; title: string }[];
}

async function savedBlueprint(request: APIRequestContext, name: string): Promise<ProjectBlueprint> {
  const list = await request.get("/api/projects?limit=500");
  expect(list.ok()).toBe(true);
  const matches = (await list.json() as { projects: { id: string; name: string }[] }).projects.filter((item) => item.name === name);
  expect(matches).toHaveLength(1);
  const detail = await request.get(`/api/projects/${encodeURIComponent(matches[0]!.id)}`);
  expect(detail.ok()).toBe(true);
  return (await detail.json() as { blueprint: ProjectBlueprint }).blueprint;
}

async function openReleases(page: Page): Promise<Locator> {
  await openTool(page, "Wydania");
  return page.getByRole("main").filter({ has: page.getByRole("heading", { name: "Wydania aplikacji" }) });
}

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

test("CRM template project: Administrator role, published release, simulated deployment, health and rollback", async ({ page, request }) => {
  test.setTimeout(150_000);

  await test.step("create the project from the CRM template", async () => {
    await createBlankProject(page, "E2E projekt przed wdrożeniem szablonu");
    await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
    await page.getByRole("dialog", { name: "Nowy projekt" }).getByRole("button", { name: "Utwórz z szablonu" }).click();
    const dialog = page.getByRole("dialog", { name: "Utwórz projekt z szablonu" });
    await dialog.locator(".bs-template-list").getByText("CRM dla firmy usługowej").click();
    await dialog.getByLabel("Nazwa nowego projektu").fill(PROJECT_NAME);
    await dialog.getByRole("button", { name: "Utwórz projekt" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(PROJECT_NAME);
    await expectSaved(page);
  });

  await test.step("the saved Blueprint starts with the Administrator role and pins the CRM module", async () => {
    const blueprint = await savedBlueprint(request, PROJECT_NAME);
    expect(blueprint.roles[0]).toMatchObject({ name: "admin", label: "Administrator", admin: true });
    expect(blueprint.roles.slice(1).map((role) => role.name)).toEqual(["crm_manager", "crm_sales", "crm_viewer"]);
    expect(blueprint.modules?.map((module) => `${module.id}@${module.version}`)).toEqual(["business.crm@1.0.0"]);
    await openTool(page, "Uprawnienia");
    const firstRole = page.getByRole("region", { name: "Role i uprawnienia" }).locator("article.bs-role-card").first();
    await expect(firstRole.getByLabel("Nazwa wyświetlana")).toHaveValue("Administrator");
  });

  const panel = await openReleases(page);
  const deployments = panel.getByRole("region", { name: "Wdrożenia testowe" });
  const active = deployments.getByLabel("Aktywne wdrożenie");

  await test.step("publish the first immutable release and deploy it with a license", async () => {
    const connection = panel.getByRole("region", { name: "Połączenie z Deployment Managerem" });
    await connection.getByLabel("Klucz Deployment Managera").fill(deploymentKey());
    await connection.getByRole("button", { name: "Połącz", exact: true }).click();
    await panel.getByRole("region", { name: "Przygotuj szkic wydania" }).getByRole("button", { name: "Utwórz rejestr i pierwsze wydanie" }).click();
    await publishLatest(panel);
    await expect(deployments.getByRole("note")).toContainText("Tryb symulacji");

    const appId = await panel.locator(".bs-release-app-id").getAttribute("title");
    const installationId = (await deployments.locator(".bs-release-project code").textContent())?.trim();
    expect(appId).toBeTruthy();
    expect(installationId).toBeTruthy();
    await deploy(deployments, "1", simulationLicense(appId!, installationId!));
    await expect(deployments.getByRole("status")).toContainText("Wdrożono wersję 1. Kontrola zdrowia: zdrowe.");
    await expect(active).toContainText("v0.1.0");
    await expect(active).toContainText("Aktywne");
    await expect(active).toContainText("Zdrowe");
    await expect(page.locator("body")).not.toContainText("runtime_token");

    await deployments.getByRole("button", { name: "Sprawdź zdrowie" }).click();
    await expect(deployments.getByRole("status")).toHaveText("Kontrola zdrowia: zdrowe.");
  });

  await test.step("a second release with a new page deploys over the first", async () => {
    await openTool(page, "Builder");
    await page.getByRole("button", { name: "+ Nowa strona" }).click();
    await page.getByLabel("Nazwa strony").fill("Raport serwisowy");
    await page.getByRole("button", { name: "Dodaj stronę" }).click();
    // The banner may still read "Zapisano" from before the edit, so wait for the saved revision.
    await expect.poll(async () => (await savedBlueprint(request, PROJECT_NAME)).pages.map((item) => item.title))
      .toContain("Raport serwisowy");
    await expectSaved(page);

    const releases = await openReleases(page);
    await releases.getByRole("region", { name: "Połączenie z Deployment Managerem" }).getByRole("button", { name: "Połącz", exact: true }).click();
    const draft = releases.getByRole("region", { name: "Przygotuj szkic wydania" });
    await draft.getByLabel("Opis zmian").fill("Strona Raport serwisowy");
    await draft.getByRole("button", { name: "Utwórz szkic z zapisanego Blueprintu" }).click();
    await publishLatest(releases);
    await deploy(deployments, "2");
    await expect(deployments.getByRole("status")).toContainText("Wdrożono wersję 2.");
    await expect(active).toContainText("v0.1.1");
  });

  await test.step("rollback returns to the template's first release", async () => {
    const history = deployments.getByRole("list", { name: "Historia wdrożeń" });
    await history.getByRole("button", { name: "Przywróć tę wersję" }).click();
    const confirmation = deployments.getByRole("group", { name: "Potwierdzenie operacji" });
    await confirmation.getByRole("button", { name: "Potwierdź przywrócenie" }).click();
    await expect(deployments.getByRole("status")).toContainText("Przywrócono wdrożenie wersji 1.");
    await expect(active).toContainText("v0.1.0");
    await expect(active).toContainText("Zdrowe");
  });
});
