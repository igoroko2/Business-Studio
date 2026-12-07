/**
 * Typy App Blueprint v1 po stronie frontendu.
 *
 * Lustro modelu z `backend/core/blueprint.py`. Źródłem prawdy o poprawności
 * jest backend (`POST /api/blueprint/validate`) — te typy służą tylko
 * do bezpiecznej edycji w Builderze i renderowania.
 */

export const FORMAT_VERSION = 1;

export type FieldType =
  | "text"
  | "long_text"
  | "integer"
  | "decimal"
  | "boolean"
  | "date"
  | "datetime"
  | "email"
  | "phone"
  | "enum"
  | "relation";

export interface EntityField {
  name: string;
  label: string;
  type: FieldType;
  required?: boolean;
  unique?: boolean;
  default?: string | number | boolean | null;
  max_length?: number | null;
  min?: number | null;
  max?: number | null;
  pattern?: string | null;
  options?: string[] | null;
  target?: string | null;
  on_delete?: "restrict" | "set_null" | "cascade";
}

export interface Entity {
  name: string;
  label: string;
  label_plural?: string;
  display_field?: string | null;
  fields: EntityField[];
}

export interface ViewNode {
  id: string;
  type: string;
  props?: Record<string, unknown>;
  children?: ViewNode[];
}

export interface Page {
  id: string;
  title: string;
  path: string;
  in_menu?: boolean;
  root: ViewNode;
}

export interface Permission {
  entity: string;
  actions: ("read" | "create" | "update" | "delete")[];
  scope?: "all" | "own";
}

export interface Role {
  name: string;
  label: string;
  admin?: boolean;
  permissions?: Permission[];
  pages?: string[] | null;
}

export interface Blueprint {
  format_version: number;
  meta: { name: string; description?: string };
  entities: Entity[];
  pages: Page[];
  roles: Role[];
}

export function emptyBlueprint(name = "Nowa aplikacja"): Blueprint {
  return {
    format_version: FORMAT_VERSION,
    meta: { name, description: "" },
    entities: [],
    pages: [],
    roles: [{ name: "admin", label: "Administrator", admin: true, permissions: [] }],
  };
}
