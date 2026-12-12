import { readFileSync } from "node:fs";

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import {
  addCustomerEntity,
  addCustomerFormAndTable,
  createBlankProject,
  expectSaved,
  openTool,
  startLivePreview,
  stopLeftoverPreviews,
} from "./support";

// Stage 9 (#245): export a project as a portable template file and import it through the
// Builder as a new draft. Synthetic project, synthetic record and fake secret markers only:
// the markers must never reach the exported file, a tampered package must be refused by
// the server, and the source project must stay unchanged.
const PROJECT_A = "E2E szablon źródłowy";
const IMPORTED = "E2E szablon zaimportowany";
const TEMPLATE_NAME = "Szablon E2E round-trip";
const DEFAULT_MARKER = "DOMYSLNA-WARTOSC-MARKER-245";
const LOGO_MARKER = "Firma Testowa MARKER-245";
const RECORD_MARKER = "REKORD-MARKER-245";
// A fake token shape the template safety check must block (not a real credential).
const FAKE_TOKEN = "sk-e2etestmarker245notarealkey00";

test.afterEach(async ({ request }) => {
  await stopLeftoverPreviews(request);
});

interface SavedProject {
  id: string;
  revision: number;
  blueprint: Record<string, unknown> & {
    meta: { name: string };
    entities: { name: string; fields: { name: string; default?: unknown }[] }[];
    pages: { id: string; title: string }[];
    theme?: { logo_text?: string };
  };
}

async function projectNames(request: APIRequestContext): Promise<string[]> {
  const list = await request.get("/api/projects?limit=500");
  expect(list.ok()).toBe(true);
  return (await list.json() as { projects: { name: string }[] }).projects.map((project) => project.name);
}

async function savedProject(request: APIRequestContext, name: string): Promise<SavedProject> {
  const list = await request.get("/api/projects?limit=500");
  expect(list.ok()).toBe(true);
  const matches = (await list.json() as { projects: { id: string; name: string }[] }).projects.filter((item) => item.name === name);
  expect(matches).toHaveLength(1);
  const detail = await request.get(`/api/projects/${encodeURIComponent(matches[0]!.id)}`);
  expect(detail.ok()).toBe(true);
  const body = await detail.json() as { project: { id: string; revision: number }; blueprint: SavedProject["blueprint"] };
  return { id: body.project.id, revision: body.project.revision, blueprint: body.blueprint };
}

async function renamePage(page: Page, from: RegExp, to: string): Promise<void> {
  await openTool(page, "Builder");
  await page.getByRole("button", { name: from }).first().click();
  await page.getByLabel("Nazwa w menu").fill(to);
  await page.getByRole("button", { name: "Zapisz ustawienia" }).click();
  await expectSaved(page);
}

test("templates: export to a file without records or secrets, refuse bad packages and import as a new draft", async ({ page, context, request }) => {
  test.setTimeout(180_000);
  await createBlankProject(page, PROJECT_A);

  await test.step("build a synthetic project with a field default and a brand name", async () => {
    await addCustomerEntity(page);
    const model = page.getByRole("region", { name: "Model danych" });
    await model.getByRole("group", { name: "Pole 1" }).getByLabel("Wartość domyślna").fill(DEFAULT_MARKER);
    await addCustomerFormAndTable(page);
    await openTool(page, "Motyw");
    await page.getByLabel("Nazwa marki w nagłówku").fill(LOGO_MARKER);
    await expectSaved(page);
    await expect.poll(async () => (await savedProject(request, PROJECT_A)).blueprint.theme?.logo_text).toBe(LOGO_MARKER);
  });

  await test.step("a synthetic record exists only in the Live Preview database", async () => {
    await openTool(page, "Builder");
    const previewUrl = await startLivePreview(page);
    const runtime = await context.newPage();
    await runtime.goto(previewUrl);
    const main = runtime.getByRole("main");
    await main.getByRole("textbox", { name: "Nazwa", exact: true }).fill(RECORD_MARKER);
    await main.getByRole("textbox", { name: "Email", exact: true }).fill("rekord-245@example.test");
    await main.getByRole("button", { name: "Zapisz", exact: true }).click();
    await expect(main.getByRole("cell", { name: RECORD_MARKER })).toBeVisible();
    await runtime.close();
  });

  const exportDialog = page.getByRole("dialog", { name: "Zapisz projekt jako szablon" });

  await test.step("a fake secret in the Blueprint blocks the export", async () => {
    await renamePage(page, /^Pulpit/, `Pulpit ${FAKE_TOKEN}`);
    await page.getByRole("button", { name: "Zapisz jako szablon" }).click();
    await exportDialog.getByLabel("Nazwa szablonu").fill(TEMPLATE_NAME);
    const prepare = exportDialog.getByRole("button", { name: "Sprawdź i przygotuj" });
    await expect(prepare).toBeDisabled();
    await exportDialog.getByRole("checkbox").check();
    await prepare.click();
    await expect(exportDialog.getByRole("alert")).toContainText("Szablon zawiera prawdopodobne dane osobowe, sekret");
    await expect(exportDialog.getByRole("button", { name: "Pobierz pakiet JSON" })).toHaveCount(0);
    await exportDialog.getByRole("button", { name: "Zamknij" }).click();
    await renamePage(page, /^Pulpit sk-/, "Pulpit");
  });

  let packageText = "";
  await test.step("the exported file has no record, default, brand name, secret or project name", async () => {
    await page.getByRole("button", { name: "Zapisz jako szablon" }).click();
    await exportDialog.getByLabel("Nazwa szablonu").fill(TEMPLATE_NAME);
    await exportDialog.getByLabel("Opis szablonu").fill("Syntetyczny szablon do testu E2E.");
    await exportDialog.getByRole("checkbox").check();
    await exportDialog.getByRole("button", { name: "Sprawdź i przygotuj" }).click();
    const ready = exportDialog.getByRole("status").filter({ hasText: "Pakiet jest gotowy do pobrania." });
    await expect(ready).toContainText("theme.logo_text");
    await expect(ready).toContainText(/entities\[\d+\]\.fields\[0\]\.default/);
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      ready.getByRole("button", { name: "Pobierz pakiet JSON" }).click(),
    ]);
    expect(download.suggestedFilename()).toBe("szablon-e2e-round-trip.business-studio-template.json");
    packageText = readFileSync(await download.path(), "utf8");
    for (const marker of [DEFAULT_MARKER, LOGO_MARKER, RECORD_MARKER, "rekord-245@example.test", FAKE_TOKEN, PROJECT_A]) {
      expect(packageText).not.toContain(marker);
    }
    const parsed = JSON.parse(packageText) as { format: string; format_version: number; name: string; blueprint: SavedProject["blueprint"] };
    expect(parsed).toMatchObject({ format: "business-studio.template", format_version: 1, name: TEMPLATE_NAME });
    expect(parsed.blueprint.meta.name).toBe(TEMPLATE_NAME);
    expect(parsed.blueprint.entities.map((entity) => entity.name)).toEqual(["klient"]);
    expect(parsed.blueprint.entities[0]!.fields.every((field) => field.default == null)).toBe(true);
    await exportDialog.getByRole("button", { name: "Zamknij" }).click();
  });

  const sourceBefore = await savedProject(request, PROJECT_A);
  const namesBefore = await projectNames(request);
  const importDialog = page.getByRole("dialog", { name: "Importuj szablon z pliku" });
  const fileInput = importDialog.getByLabel("Pakiet JSON");
  const submit = importDialog.getByRole("button", { name: "Importuj jako nowy projekt" });
  const jsonFile = (name: string, text: string) => ({ name, mimeType: "application/json", buffer: Buffer.from(text) });

  await test.step("damaged and foreign files are refused before anything is sent", async () => {
    await page.getByRole("button", { name: "Utwórz nowy projekt" }).click();
    await page.getByRole("dialog", { name: "Nowy projekt" }).getByRole("button", { name: "Importuj plik szablonu" }).click();
    await fileInput.setInputFiles(jsonFile("uszkodzony.json", packageText.slice(0, 40)));
    await expect(importDialog.getByRole("alert")).toBeVisible();
    await expect(submit).toBeDisabled();
    await fileInput.setInputFiles(jsonFile("obcy.json", JSON.stringify({ format: "other-tool.export", format_version: 1 })));
    await expect(importDialog.getByRole("alert")).toHaveText("Plik nie jest pakietem Business Studio Template v1.");
    await expect(submit).toBeDisabled();
  });

  await test.step("a tampered package is re-validated and refused by the server, creating nothing", async () => {
    const original = JSON.parse(packageText) as { blueprint: SavedProject["blueprint"] };
    const withBrand = structuredClone(original);
    withBrand.blueprint.theme = { ...(withBrand.blueprint.theme ?? {}), logo_text: LOGO_MARKER };
    const withDefault = structuredClone(original);
    withDefault.blueprint.entities[0]!.fields[0]!.default = DEFAULT_MARKER;
    for (const [file, tampered, message] of [
      ["z-marka.json", withBrand, "Pakiet zawiera logo lub nazwę firmy"],
      ["z-domyslna.json", withDefault, "Pakiet zawiera wartości domyślne pól"],
    ] as const) {
      await fileInput.setInputFiles(jsonFile(file, JSON.stringify(tampered)));
      await expect(importDialog.getByRole("region", { name: "Podgląd importowanego szablonu" })).toContainText(TEMPLATE_NAME);
      await importDialog.getByLabel("Nazwa nowego projektu").fill(IMPORTED);
      await importDialog.getByRole("checkbox").check();
      await submit.click();
      await expect(importDialog.getByRole("alert")).toContainText(message);
      expect(await projectNames(request)).toEqual(namesBefore);
    }
    expect(await savedProject(request, PROJECT_A)).toEqual(sourceBefore);
  });

  await test.step("the exported file imports as a new draft after explicit review", async () => {
    await fileInput.setInputFiles(jsonFile("szablon.json", packageText));
    const preview = importDialog.getByRole("region", { name: "Podgląd importowanego szablonu" });
    await expect(preview).toContainText(TEMPLATE_NAME);
    await expect(preview).toContainText("1 encji · 1 stron");
    await expect(importDialog.getByLabel("Nazwa nowego projektu")).toHaveValue(TEMPLATE_NAME);
    await expect(submit).toBeDisabled();
    await importDialog.getByLabel("Nazwa nowego projektu").fill(IMPORTED);
    await importDialog.getByRole("checkbox").check();
    await submit.click();
    await expect(importDialog).toHaveCount(0);
    await expect(page.getByRole("combobox", { name: "Projekt" })).toHaveValue((await savedProject(request, IMPORTED)).id);

    const imported = await savedProject(request, IMPORTED);
    expect(imported.id).not.toBe(sourceBefore.id);
    expect(imported.blueprint.entities.map((entity) => entity.name)).toEqual(["klient"]);
    expect(imported.blueprint.entities[0]!.fields.every((field) => field.default == null)).toBe(true);
    expect(imported.blueprint.pages.map((item) => item.id)).toEqual(sourceBefore.blueprint.pages.map((item) => item.id));
    expect(imported.blueprint.theme?.logo_text ?? "").toBe("");
    expect(await savedProject(request, PROJECT_A)).toEqual(sourceBefore);
  });

  await test.step("the imported project reopens with its model, and the source is untouched", async () => {
    await page.reload();
    await expect(page.getByRole("combobox", { name: "Projekt" })).toHaveValue((await savedProject(request, IMPORTED)).id);
    await openTool(page, "Dane");
    await expect(page.getByRole("region", { name: "Model danych" }).locator(".bs-data-entities")
      .getByRole("button", { name: /^Klient\s*klient$/ })).toBeVisible();
    expect(await savedProject(request, PROJECT_A)).toEqual(sourceBefore);
    expect((await projectNames(request)).filter((name) => name === IMPORTED)).toHaveLength(1);
  });
});
