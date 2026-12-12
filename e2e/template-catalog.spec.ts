import { expect, test } from "@playwright/test";

import { createBlankProject } from "./support";

const BASE_PROJECT = "E2E projekt roboczy katalogu";
const NEW_PROJECT = "E2E CRM z katalogu";
const TEMPLATE_NAME = "CRM katalogu E2E";

test("imported templates persist across Builder reload and deleting a catalog entry keeps created projects", async ({ page, request }) => {
  test.setTimeout(180_000);

  const templatesResponse = await request.get("/api/templates");
  expect(templatesResponse.ok()).toBe(true);
  const templateCatalog = await templatesResponse.json() as {
    templates: { manifest: { id: string; version: string }; installable: boolean }[];
  };
  const sourceTemplate = templateCatalog.templates.find((entry) => entry.installable);
  expect(sourceTemplate).toBeDefined();

  const sourceResponse = await request.post("/api/projects/from-template", {
    data: {
      template_id: sourceTemplate!.manifest.id,
      template_version: sourceTemplate!.manifest.version,
      project_name: "E2E źródło katalogu",
    },
  });
  expect(sourceResponse.status()).toBe(201);
  const source = await sourceResponse.json() as { project: { id: string } };

  const exportResponse = await request.post(
    `/api/projects/${encodeURIComponent(source.project.id)}/template-package/export`,
    { data: { name: TEMPLATE_NAME, description: "Syntetyczny szablon CRM.", confirm_review: true } },
  );
  expect(exportResponse.ok()).toBe(true);
  const exported = await exportResponse.json() as { package: unknown };
  const packageText = JSON.stringify(exported.package);

  await createBlankProject(page, BASE_PROJECT);
  await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
  const projectDialog = page.getByRole("dialog", { name: "Nowy projekt" });
  await projectDialog.getByRole("button", { name: "Utwórz z szablonu" }).click();
  const builtInLibrary = page.getByRole("dialog", { name: "Utwórz projekt z szablonu" });
  await builtInLibrary.getByRole("button", { name: "Moje szablony" }).click();
  const importedCatalog = page.getByRole("dialog", { name: "Moje zaimportowane szablony" });
  await importedCatalog.getByRole("button", { name: "Importuj pakiet", exact: true }).click();

  const importDialog = page.getByRole("dialog", { name: "Dodaj pakiet do katalogu szablonów" });
  await importDialog.getByLabel("Pakiet JSON").setInputFiles({
    name: "crm-z-duplikatem.json",
    mimeType: "application/json",
    buffer: Buffer.from(packageText.replace(/^\{/, '{"name":"Podrobiona nazwa",'), "utf8"),
  });
  await importDialog.getByLabel("Kategoria").selectOption("CRM");
  await importDialog.getByLabel("Mam prawo użyć tego pakietu i sprawdziłem jego pochodzenie oraz zawartość.").check();
  await importDialog.getByRole("button", { name: "Dodaj do katalogu" }).click();
  await expect(importDialog.getByRole("alert")).toBeVisible();
  const emptyCatalog = await request.get("/api/template-catalog/imported");
  expect(emptyCatalog.status()).toBe(200);
  expect((await emptyCatalog.json() as { templates: unknown[] }).templates).toHaveLength(0);

  await importDialog.getByLabel("Pakiet JSON").setInputFiles({
    name: "crm-katalog-e2e.json",
    mimeType: "application/json",
    buffer: Buffer.from(packageText, "utf8"),
  });
  await importDialog.getByLabel("Mam prawo użyć tego pakietu i sprawdziłem jego pochodzenie oraz zawartość.").check();
  await importDialog.getByRole("button", { name: "Dodaj do katalogu" }).click();

  await expect(
    importedCatalog.getByText("Pakiet zapisano w katalogu szablonów.", { exact: true }),
  ).toBeVisible();
  await importedCatalog.getByLabel("Szukaj w katalogu").fill(TEMPLATE_NAME);
  await importedCatalog.getByLabel("Filtruj kategorię").selectOption("CRM");
  const templateCard = importedCatalog.getByRole("button", { name: new RegExp(TEMPLATE_NAME) });
  await expect(templateCard).toBeVisible();
  await expect(templateCard).toContainText("CRM");
  await expect(templateCard).toContainText("Pakiet v1");

  await importedCatalog.getByRole("button", { name: "Zamknij", exact: true }).click();
  await builtInLibrary.getByRole("button", { name: "Anuluj", exact: true }).click();

  await test.step("catalog metadata survives a Builder page restart", async () => {
    await page.reload();
    await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(BASE_PROJECT);
    await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
    await page.getByRole("dialog", { name: "Nowy projekt" }).getByRole("button", { name: "Utwórz z szablonu" }).click();
    await page.getByRole("dialog", { name: "Utwórz projekt z szablonu" }).getByRole("button", { name: "Moje szablony" }).click();
    const restartedCatalog = page.getByRole("dialog", { name: "Moje zaimportowane szablony" });
    await restartedCatalog.getByLabel("Szukaj w katalogu").fill(TEMPLATE_NAME);
    await restartedCatalog.getByLabel("Filtruj kategorię").selectOption("CRM");
    await expect(restartedCatalog.getByRole("button", { name: new RegExp(TEMPLATE_NAME) })).toBeVisible();
    await restartedCatalog.getByLabel("Nazwa nowego projektu").fill(NEW_PROJECT);
    await restartedCatalog.getByRole("button", { name: "Utwórz nowy projekt", exact: true }).click();
  });

  await expect(page.getByLabel("Nazwa aplikacji")).toHaveValue(NEW_PROJECT);
  const projectsResponse = await request.get("/api/projects?limit=500");
  expect(projectsResponse.ok()).toBe(true);
  const projects = (await projectsResponse.json() as { projects: { id: string; name: string }[] }).projects;
  const createdProject = projects.find((project) => project.name === NEW_PROJECT);
  expect(createdProject).toBeDefined();
  const originalProject = projects.find((project) => project.name === BASE_PROJECT);
  expect(originalProject).toBeDefined();
  const originalProjectResponse = await request.get(
    `/api/projects/${encodeURIComponent(originalProject!.id)}`,
  );
  expect(originalProjectResponse.status()).toBe(200);
  expect((await originalProjectResponse.json() as { project: { name: string } }).project.name).toBe(BASE_PROJECT);

  await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
  await page.getByRole("dialog", { name: "Nowy projekt" }).getByRole("button", { name: "Utwórz z szablonu" }).click();
  await page.getByRole("dialog", { name: "Utwórz projekt z szablonu" }).getByRole("button", { name: "Moje szablony" }).click();
  const catalogForDelete = page.getByRole("dialog", { name: "Moje zaimportowane szablony" });
  await catalogForDelete.getByLabel("Szukaj w katalogu").fill(TEMPLATE_NAME);
  await catalogForDelete.getByRole("button", { name: new RegExp(TEMPLATE_NAME) }).click();
  await catalogForDelete.getByRole("button", { name: "Usuń z katalogu" }).click();
  const confirmation = catalogForDelete.getByRole("alertdialog", { name: `Usunąć wpis „${TEMPLATE_NAME}”?` });
  await confirmation.getByRole("button", { name: "Usuń wpis" }).click();
  await expect(catalogForDelete.getByText("Katalog jest pusty")).toBeVisible();

  const retainedProject = await request.get(`/api/projects/${encodeURIComponent(createdProject!.id)}`);
  expect(retainedProject.status()).toBe(200);
  expect((await retainedProject.json() as { project: { name: string } }).project.name).toBe(NEW_PROJECT);
});
