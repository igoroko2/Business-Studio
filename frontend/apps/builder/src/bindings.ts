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
};

export function fieldOptionLabel(field: EntityField): string {
  const relationTarget = field.type === "relation" && field.target ? ` → ${field.target}` : "";
  return `${field.label} · ${field.name} · ${FIELD_TYPE_LABELS[field.type]}${relationTarget}`;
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
        filter_field: columns[0],
        filter_value: "",
        sort_field: undefined,
      };
    }
    case "form":
      return { entity: entity.name, fields: fields.map((field) => field.name) };
    case "chart":
      return {
        entity: entity.name,
        group_by: fields.find((field) => field.type !== "long_text")?.name,
        value_field: numericField?.name,
      };
    case "stat":
      return { entity: entity.name, value_field: numericField?.name };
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
        filter_value: undefined,
        sort_field: undefined,
      });
      break;
    case "form":
      cleared.fields = undefined;
      break;
    case "chart":
      Object.assign(cleared, { group_by: undefined, value_field: undefined });
      break;
    case "stat":
      cleared.value_field = undefined;
      break;
  }
  return cleared;
}
