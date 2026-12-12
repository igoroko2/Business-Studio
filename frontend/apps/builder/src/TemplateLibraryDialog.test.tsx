import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { TemplateLibraryDialog } from "./TemplateLibraryDialog";
import type { ProjectTemplateCatalog, ProjectTemplatePlan } from "./templates";

const catalog: ProjectTemplateCatalog = {
  templates: [{
    manifest: {
      template_version: 1,
      id: "crm-services",
      version: "1.0.0",
      name: "CRM dla firmy usługowej",
      description: "Firmy, kontakty, aktywności i szanse sprzedaży.",
      category: "crm",
      icon: "briefcase",
      project_description: "Punkt startowy",
      modules: [{ id: "business.crm", version: "1.0.0" }],
    },
    installable: true,
    unavailable_reason: null,
    module_count: 1,
    entity_count: 4,
    page_count: 5,
    role_count: 3,
    workflow_count: 0,
    changes_data: false,
  }],
};

const plan: ProjectTemplatePlan = {
  template_id: "crm-services",
  template_version: "1.0.0",
  modules: [{ id: "business.crm", version: "1.0.0" }],
  entities: ["crm_company", "crm_contact"],
  pages: [{ id: "crm-dashboard", title: "Pulpit CRM" }],
  roles: [{ name: "crm_manager", label: "Menedżer CRM" }],
  workflow_count: 0,
  changes_data: false,
  creates_project: true,
};

describe("TemplateLibraryDialog", () => {
  it("shows a pinned template scope and makes the new empty project behavior clear", () => {
    const markup = renderToStaticMarkup(
      <TemplateLibraryDialog
        initialCatalog={catalog}
        initialPlan={plan}
        onClose={() => undefined}
        onCreate={async () => undefined}
        onCreateImported={async () => undefined}
      />,
    );

    expect(markup).toContain('role="dialog"');
    expect(markup).toContain("Utwórz projekt z szablonu");
    expect(markup).toContain("CRM dla firmy usługowej");
    expect(markup).toContain("business.crm@1.0.0");
    expect(markup).toContain("4 encji · 5 stron");
    expect(markup).toContain("crm_company");
    expect(markup).toContain("Pulpit CRM");
    expect(markup).toContain("Menedżer CRM");
    expect(markup).toContain("Szablon nie kopiuje rekordów ani sekretów");
    expect(markup).toContain("nie zmienia wdrożonych aplikacji");
    expect(markup).toContain('aria-pressed="true"');
  });

  it("clearly identifies unavailable template dependencies", () => {
    const unavailableCatalog: ProjectTemplateCatalog = {
      templates: [{
        ...catalog.templates[0]!,
        installable: false,
        unavailable_reason: "Brak business.crm@1.0.0.",
      }],
    };
    const markup = renderToStaticMarkup(
      <TemplateLibraryDialog
        initialCatalog={unavailableCatalog}
        onClose={() => undefined}
        onCreate={async () => undefined}
        onCreateImported={async () => undefined}
      />,
    );

    expect(markup).toContain("Niedostępny");
    expect(markup).toContain("Szablon jest chwilowo niedostępny");
    expect(markup).toContain('disabled=""');
  });
});

describe("template API client", () => {
  it("creates projects by an exact template pin and keeps server errors readable", async () => {
    const savedProject = {
      project: {
        id: "project-1",
        name: "Firma testowa",
        created_at: "2026-12-09T10:00:00Z",
        updated_at: "2026-12-09T10:00:00Z",
        revision: 1,
        archived_at: null,
      },
      blueprint: { meta: { name: "Firma testowa" } },
      template: { id: "crm-services", version: "1.0.0" },
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ templates: catalog.templates }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(savedProject), { status: 201 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Wymagana wersja modułu jest niedostępna." }), { status: 409 }));
    vi.stubGlobal("fetch", fetchMock);
    try {
      const { createProjectFromTemplate, fetchProjectTemplates } = await import("./templates");
      await expect(fetchProjectTemplates()).resolves.toEqual(catalog);
      await expect(createProjectFromTemplate("crm-services", "1.0.0", "Firma testowa"))
        .resolves.toMatchObject({
          project: { id: "project-1", revision: 1 },
          template: { id: "crm-services", version: "1.0.0" },
        });
      await expect(createProjectFromTemplate("crm-services", "1.0.0", "Firma testowa"))
        .rejects.toThrow("Wymagana wersja modułu jest niedostępna.");
      expect(fetchMock).toHaveBeenLastCalledWith("/api/projects/from-template", expect.objectContaining({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          template_id: "crm-services",
          template_version: "1.0.0",
          project_name: "Firma testowa",
        }),
      }));
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("exports a reviewed project and imports a package only as a new project", async () => {
    const packageValue = {
      format: "business-studio.template" as const,
      format_version: 1 as const,
      name: "CRM usługowy",
      description: "",
      blueprint: {} as never,
    };
    const exported = { package: packageValue, redactions: ["theme.logo_text"] };
    const imported = {
      project: {
        id: "imported-1",
        name: "Nowy CRM",
        created_at: "2026-12-09T10:00:00Z",
        updated_at: "2026-12-09T10:00:00Z",
        revision: 1,
        archived_at: null,
      },
      blueprint: {} as never,
      template: { format_version: 1 as const },
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(exported), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(imported), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    try {
      const { createProjectFromTemplatePackage, exportProjectTemplate } = await import("./templates");
      await expect(exportProjectTemplate("project/1", "CRM usługowy", "Szablon"))
        .resolves.toEqual(exported);
      expect(fetchMock).toHaveBeenNthCalledWith(1,
        "/api/projects/project%2F1/template-package/export",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ name: "CRM usługowy", description: "Szablon", confirm_review: true }),
        }),
      );
      await expect(createProjectFromTemplatePackage("Nowy CRM", packageValue))
        .resolves.toMatchObject({ project: { id: "imported-1" } });
      expect(fetchMock).toHaveBeenNthCalledWith(2,
        "/api/projects/from-template-package",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ project_name: "Nowy CRM", package: packageValue, confirm_review: true }),
        }),
      );
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("uses the persistent imported-template catalog endpoints", async () => {
    const entry = {
      id: "catalog-1",
      name: "CRM testowy",
      category: "CRM",
      version: "Pakiet v1",
      format_version: 1,
      created_at: "2026-12-12T10:00:00Z",
      description: "",
      compatible: true,
      unavailable_reason: null,
      module_versions: [],
      entity_count: 0,
      page_count: 0,
      role_count: 0,
      workflow_count: 0,
      changes_data: false as const,
    };
    const catalog = { templates: [entry] };
    const imported = {
      project: {
        id: "project-from-catalog",
        name: "CRM kopia",
        created_at: "2026-12-12T10:00:00Z",
        updated_at: "2026-12-12T10:00:00Z",
        revision: 1,
        archived_at: null,
      },
      blueprint: {} as never,
      template: { catalog_id: "catalog-1", format_version: 1 },
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(catalog), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(entry), { status: 201 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(entry), { status: 201 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(imported), { status: 201 }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    try {
      const {
        createProjectFromImportedTemplate,
        deleteImportedTemplate,
        fetchImportedTemplates,
        saveImportedTemplate,
        saveImportedTemplateFile,
      } = await import("./templates");
      await expect(fetchImportedTemplates()).resolves.toEqual(catalog);
      const templatePackage = {
        format: "business-studio.template" as const,
        format_version: 1 as const,
        name: "CRM testowy",
        description: "",
        blueprint: {} as never,
      };
      await expect(saveImportedTemplate(templatePackage, "CRM")).resolves.toEqual(entry);
      expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/template-catalog/imported", expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ package: templatePackage, category: "CRM", confirm_review: true }),
      }));
      const rawPackageJson = '{"format":"business-studio.template","name":"CRM","name":"CRM"}';
      await expect(saveImportedTemplateFile(rawPackageJson, "CRM")).resolves.toEqual(entry);
      expect(fetchMock).toHaveBeenNthCalledWith(3, "/api/template-catalog/imported?category=CRM&confirm_review=true", expect.objectContaining({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: rawPackageJson,
      }));
      await expect(createProjectFromImportedTemplate("catalog-1", "CRM kopia")).resolves.toMatchObject({
        project: { id: "project-from-catalog" },
      });
      expect(fetchMock).toHaveBeenNthCalledWith(4, "/api/template-catalog/imported/catalog-1/projects", expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ project_name: "CRM kopia" }),
      }));
      await expect(deleteImportedTemplate("catalog-1")).resolves.toBeNull();
      expect(fetchMock).toHaveBeenNthCalledWith(5, "/api/template-catalog/imported/catalog-1", expect.objectContaining({
        method: "DELETE",
      }));
    } finally {
      vi.unstubAllGlobals();
    }
  });

});
