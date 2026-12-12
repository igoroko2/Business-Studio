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

export type InspectorTabKey = "ArrowLeft" | "ArrowRight" | "Home" | "End";

export function nextInspectorSection(
  sections: readonly { id: InspectorSectionId; label: string }[],
  currentId: InspectorSectionId,
  key: InspectorTabKey,
): InspectorSectionId | undefined {
  if (sections.length === 0) return undefined;
  const currentIndex = sections.findIndex((section) => section.id === currentId);
  if (key === "Home") return sections[0]?.id;
  if (key === "End") return sections[sections.length - 1]?.id;
  if (currentIndex === -1) return sections[0]?.id;
  const direction = key === "ArrowLeft" ? -1 : 1;
  return sections[(currentIndex + direction + sections.length) % sections.length]?.id;
}

const DATA_PROP_NAMES = new Set([
  "entity", "field", "field_list", "columns", "filter_field", "filter_operator",
  "filter_value", "sort_field", "sort_order", "page_size", "searchable", "group_by",
  "value_field", "aggregate", "analytics_filters", "fields", "workflow_defaults",
  "comparison_enabled", "comparison_date_field", "comparison_window_days", "comparison_timezone",
  "global_date_field", "global_filter_id", "global_text_field", "global_number_field",
]);

export function inspectorSectionForProperty(name: string, definition: PropDefinition): InspectorSectionId {
  const group = definition.group?.trim().toLocaleLowerCase();
  if (group?.includes("wygląd")) return "appearance";
  if (group?.includes("układ")) return "layout";
  if (group?.includes("dane")) return "data";
  if (group?.includes("porówn")) return "data";
  if (group?.includes("formuł")) return "data";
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
