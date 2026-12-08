import { describe, expect, it } from "vitest";

import { buildInspectorSections, inspectorSectionForProperty } from "./inspectorSections";

describe("sekcje Inspectora", () => {
  it("przypisuje właściwości do sekcji na podstawie katalogu", () => {
    expect(inspectorSectionForProperty("gap", { type: "number", label: "Odstęp", group: "Układ" })).toBe("layout");
    expect(inspectorSectionForProperty("columns", { type: "field_list", label: "Kolumny" })).toBe("data");
    expect(inspectorSectionForProperty("workflow_id", { type: "workflow", label: "Workflow" })).toBe("actions");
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
