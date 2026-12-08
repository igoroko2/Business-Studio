import type { PropDefinition } from "@business-studio/components";

export type InspectorSectionId =
  | "general"
  | "appearance"
  | "layout"
  | "data"
  | "validation"
  | "events"
  | "actions"
  | "visibility"
  | "permissions"
  | "advanced"
  | "responsive";

export const INSPECTOR_SECTIONS: readonly { id: InspectorSectionId; label: string }[] = [
  { id: "general", label: "Ogólne" },
  { id: "appearance", label: "Wygląd" },
  { id: "layout", label: "Układ" },
  { id: "data", label: "Dane" },
  { id: "validation", label: "Walidacja" },
  { id: "events", label: "Zdarzenia" },
  { id: "actions", label: "Akcje" },
  { id: "visibility", label: "Widoczność" },
  { id: "permissions", label: "Uprawnienia" },
  { id: "advanced", label: "Zaawansowane" },
  { id: "responsive", label: "Responsywność" },
];

const DATA_PROP_NAMES = new Set([
  "entity", "field", "field_list", "columns", "filter_field", "filter_operator",
  "filter_value", "sort_field", "sort_order", "page_size", "searchable", "group_by",
  "value_field", "aggregate", "fields",
]);

export function inspectorSectionForProperty(name: string, definition: PropDefinition): InspectorSectionId {
  const group = definition.group?.trim().toLocaleLowerCase();
  if (group?.includes("wygląd")) return "appearance";
  if (group?.includes("układ")) return "layout";
  if (group?.includes("dane")) return "data";
  if (group?.includes("walid")) return "validation";
  if (group?.includes("zdarzen")) return "events";
  if (group?.includes("akcj")) return "actions";
  if (group?.includes("widoczn")) return "visibility";
  if (group?.includes("uprawn")) return "permissions";
  if (group?.includes("zaawans")) return "advanced";
  if (group?.includes("ogóln")) return "general";
  if (DATA_PROP_NAMES.has(name) || ["entity", "field", "field_list", "workflow"].includes(definition.type)) {
    return definition.type === "workflow" ? "actions" : "data";
  }
  return "general";
}

export function buildInspectorSections(
  entries: [string, PropDefinition][],
): Map<InspectorSectionId, [string, PropDefinition][]> {
  const sections = new Map<InspectorSectionId, [string, PropDefinition][]>();
  for (const [name, definition] of entries) {
    const section = inspectorSectionForProperty(name, definition);
    sections.set(section, [...(sections.get(section) ?? []), [name, definition]]);
  }
  return sections;
}
