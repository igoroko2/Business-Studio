import { describe, expect, it } from "vitest";

import { buildInspectorSections, inspectorSectionForProperty, nextInspectorSection } from "./inspectorSections";

describe("sekcje Inspectora", () => {
  it("przypisuje właściwości do sekcji na podstawie katalogu", () => {
    expect(inspectorSectionForProperty("gap", { type: "number", label: "Odstęp", group: "Układ" })).toBe("layout");
    expect(inspectorSectionForProperty("number_format", { type: "enum", label: "Format wartości", group: "Wygląd" })).toBe("appearance");
    expect(inspectorSectionForProperty("columns", { type: "field_list", label: "Kolumny" })).toBe("data");
    expect(inspectorSectionForProperty("workflow_id", { type: "workflow", label: "Workflow" })).toBe("actions");
    expect(inspectorSectionForProperty("workflow_bindings", { type: "workflow_bindings", label: "Parametry", group: "Akcje" })).toBe("actions");
    expect(inspectorSectionForProperty("text", { type: "string", label: "Tekst" })).toBe("general");
  });

  it("buduje wyłącznie sekcje używane przez komponent", () => {
    const sections = buildInspectorSections([
      ["entity", { type: "entity", label: "Encja", group: "Dane" }],
      ["filter_field", { type: "field", label: "Filtr", group: "Dane" }],
      ["page_size", { type: "number", label: "Wierszy", group: "Dane" }],
    ]);
    expect([...sections.keys()]).toEqual(["data"]);
    expect(sections.get("data")).toHaveLength(3);
  });
});

describe("nawigacja klawiaturą zakładek Inspectora", () => {
  const sections = [
    { id: "general" as const, label: "Ogólne" },
    { id: "data" as const, label: "Dane" },
    { id: "responsive" as const, label: "Responsywność" },
  ];

  it("przechodzi strzałkami i zawija na obu końcach", () => {
    expect(nextInspectorSection(sections, "general", "ArrowLeft")).toBe("responsive");
    expect(nextInspectorSection(sections, "responsive", "ArrowRight")).toBe("general");
    expect(nextInspectorSection(sections, "general", "ArrowRight")).toBe("data");
  });

  it("przechodzi do pierwszej lub ostatniej zakładki i obsługuje pustą listę", () => {
    expect(nextInspectorSection(sections, "data", "Home")).toBe("general");
    expect(nextInspectorSection(sections, "data", "End")).toBe("responsive");
    expect(nextInspectorSection([], "data", "End")).toBeUndefined();
  });
});
