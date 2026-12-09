import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { TemplateExportDialog } from "./TemplateExportDialog";
import { TemplateImportDialog, isPortableTemplatePackage } from "./TemplateImportDialog";

const project = {
  id: "project-1",
  name: "CRM źródłowy",
  created_at: "2026-12-09T10:00:00Z",
  updated_at: "2026-12-09T10:00:00Z",
  revision: 2,
  archived_at: null,
};

describe("portable template transfer dialogs", () => {
  it("rejects malformed module pins before rendering package details", () => {
    expect(isPortableTemplatePackage({
      format: "business-studio.template",
      format_version: 1,
      name: "CRM",
      description: "",
      blueprint: { entities: [], pages: [], roles: [], workflows: [], modules: [null] },
    })).toBe(false);
  });

  it("requires human review before preparing a safe export", () => {
    const markup = renderToStaticMarkup(
      <TemplateExportDialog project={project} onClose={() => undefined} onExport={async () => ({
        package: { format: "business-studio.template", format_version: 1, name: "CRM", description: "", blueprint: {} as never },
        redactions: [],
      })} />,
    );

    expect(markup).toContain("Sprawdziłem Blueprint pod kątem danych klientów");
    expect(markup).toContain("nie rozpoznają każdego możliwego tekstu klienta");
    expect(markup).toContain("Sprawdź i przygotuj");
    expect(markup).toContain('disabled=""');
    expect(markup).toContain("Nazwa projektu nie jest kopiowana do pakietu");
  });

  it("limits import to a reviewed JSON file and a new project", () => {
    const markup = renderToStaticMarkup(
      <TemplateImportDialog onClose={() => undefined} onImport={async () => ({
        project: project,
        blueprint: {} as never,
        template: { format_version: 1 },
      })} />,
    );

    expect(markup).toContain('accept="application/json,.json"');
    expect(markup).toContain("Importuj jako nowy projekt");
    expect(markup).toContain("sprawdziłem jego pochodzenie oraz zawartość");
    expect(markup).toContain("nie zostanie zapisany w katalogu szablonów");
    expect(markup).toContain('disabled=""');
  });
});
