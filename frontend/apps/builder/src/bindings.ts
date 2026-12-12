import type { Entity, EntityField, ViewNode } from "@business-studio/renderer";

const FIELD_TYPE_LABELS: Record<EntityField["type"], string> = {
  text: "Tekst",
  long_text: "Dłuższy tekst",
  integer: "Liczba całkowita",
  decimal: "Liczba dziesiętna",
  boolean: "Tak/Nie",
  date: "Data",
  datetime: "Data i czas",
  email: "Email",
  phone: "Telefon",
  enum: "Wybór",
  relation: "Relacja",
  tags: "Tagi",
};

export function fieldOptionLabel(field: EntityField): string {
  const relationTarget = field.type === "relation" && field.target ? ` → ${field.target}` : "";
  return `${field.label} · ${field.name} · ${FIELD_TYPE_LABELS[field.type]}${relationTarget}`;
}

const CONTAINS_FIELD_TYPES = new Set<EntityField["type"]>(["text", "long_text", "email", "phone", "tags"]);

/** Reset a table filter when its source field changes, choosing a compatible operator. */
export function tableFilterFieldDefaults(field: EntityField | undefined): Record<string, unknown> {
  return {
    filter_field: field?.name,
    filter_operator: !field || CONTAINS_FIELD_TYPES.has(field.type) ? "contains" : "equals",
    filter_value: "",
    filter_interactive: field?.type === "relation",
  };
}

export function tableFilterSupportsContains(field: EntityField | undefined): boolean {
  return !field || CONTAINS_FIELD_TYPES.has(field.type);
}

export function getEntityBindingDefaults(nodeType: string, entity: Entity): Record<string, unknown> {
  const fields = entity.fields;
  const numericField = fields.find((field) => field.type === "integer" || field.type === "decimal");
  switch (nodeType) {
    case "table": {
      const columns = fields.slice(0, 5).map((field) => field.name);
      return {
        entity: entity.name,
        columns,
        ...tableFilterFieldDefaults(fields.find((field) => field.name === columns[0])),
        sort_field: undefined,
        global_date_field: undefined,
        global_filter_id: undefined,
      };
    }
    case "form":
      return { entity: entity.name, fields: fields.map((field) => field.name) };
    case "chart":
      return {
        entity: entity.name,
        analytics_filters: [],
        group_by: fields.find((field) => field.type !== "long_text")?.name,
        value_field: numericField?.name,
        aggregate: numericField ? "sum" : "count",
        group_interval: undefined,
        global_date_field: undefined,
        global_filter_id: undefined,
      };
    case "report":
      return {
        entity: entity.name,
        group_by: fields.find((field) => ["text", "integer", "boolean", "date", "email", "phone", "enum"].includes(field.type))?.name,
        group_interval: undefined,
        aggregate: numericField ? "sum" : "count",
        value_field: numericField?.name,
        analytics_filters: [],
        global_date_field: undefined,
        global_filter_id: undefined,
        global_text_field: undefined,
        global_number_field: undefined,
      };
    case "stat":
      return {
        entity: entity.name,
        value_field: numericField?.name,
        analytics_filters: [],
        comparison_date_field: fields.find((field) => field.type === "date" || field.type === "datetime")?.name,
        global_date_field: undefined,
        global_filter_id: undefined,
      };
    case "global_select_filter":
      return { entity: entity.name, field: undefined };
    default:
      return { entity: entity.name };
  }
}

export function clearedEntityBindings(nodeType: ViewNode["type"]): Record<string, unknown> {
  const cleared: Record<string, unknown> = { entity: undefined };
  switch (nodeType) {
    case "table":
      Object.assign(cleared, {
        columns: undefined,
        filter_field: undefined,
        filter_interactive: false,
        filter_value: undefined,
        sort_field: undefined,
        global_date_field: undefined,
        global_filter_id: undefined,
      });
      break;
    case "form":
      cleared.fields = undefined;
      break;
    case "chart":
      Object.assign(cleared, {
        group_by: undefined,
        group_interval: undefined,
        value_field: undefined,
        aggregate: undefined,
        analytics_filters: [],
        global_date_field: undefined,
        global_filter_id: undefined,
      });
      break;
    case "report":
      Object.assign(cleared, {
        group_by: undefined,
        group_interval: undefined,
        value_field: undefined,
        aggregate: undefined,
        analytics_filters: [],
        global_date_field: undefined,
        global_filter_id: undefined,
        global_text_field: undefined,
        global_number_field: undefined,
      });
      break;
    case "stat":
      Object.assign(cleared, {
        value_field: undefined,
        formula_left_field: undefined,
        formula_right_field: undefined,
        analytics_filters: [],
        comparison_enabled: false,
        comparison_date_field: undefined,
        global_date_field: undefined,
        global_filter_id: undefined,
      });
      break;
    case "global_select_filter":
      cleared.field = undefined;
      break;
  }
  return cleared;
}
