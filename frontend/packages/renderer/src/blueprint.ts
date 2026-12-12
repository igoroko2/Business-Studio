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
  | "relation"
  | "tags";

export interface EntityField {
  name: string;
  label: string;
  type: FieldType;
  required?: boolean;
  unique?: boolean;
  indexed?: boolean;
  default?: string | number | boolean | string[] | null;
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
  component_version?: number;
  props?: Record<string, unknown>;
  children?: ViewNode[];
  responsive?: ResponsiveSettings;
}

export interface ResponsiveLayout {
  layout?: "block" | "flex" | "grid";
  direction?: "row" | "column";
  columns?: number;
  gap?: number;
  padding?: number;
  align?: "start" | "center" | "end" | "stretch";
  justify?: "start" | "center" | "end" | "space_between";
  width_percent?: number;
  min_height?: number;
}

export interface ResponsiveSettings {
  tablet?: ResponsiveLayout;
  mobile?: ResponsiveLayout;
}

export interface Page {
  id: string;
  title: string;
  path: string;
  in_menu?: boolean;
  menu_parent_id?: string | null;
  menu_icon?: PageMenuIcon | null;
  root: ViewNode;
}

export const PAGE_MENU_ICONS = [
  { id: "home", label: "Pulpit", glyph: "⌂" },
  { id: "users", label: "Klienci", glyph: "♙" },
  { id: "briefcase", label: "Projekty", glyph: "▣" },
  { id: "file", label: "Dokumenty", glyph: "▤" },
  { id: "chart", label: "Raporty", glyph: "▥" },
  { id: "calendar", label: "Kalendarz", glyph: "▦" },
  { id: "inventory", label: "Magazyn", glyph: "⬡" },
  { id: "settings", label: "Ustawienia", glyph: "⚙" },
] as const;

export type PageMenuIcon = (typeof PAGE_MENU_ICONS)[number]["id"];

export interface ApplicationTheme {
  primary_color: string;
  appearance: "light" | "dark" | "system";
  navigation: "sidebar" | "top";
  font_family: "system" | "serif" | "monospace";
  border_radius: "compact" | "comfortable" | "rounded";
  logo_text: string;
}

export const DEFAULT_APPLICATION_THEME: ApplicationTheme = {
  primary_color: "#4F46E5",
  appearance: "light",
  navigation: "sidebar",
  font_family: "system",
  border_radius: "comfortable",
  logo_text: "",
};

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

export type WorkflowValue = string | number | boolean | null | { ref: string };

export interface WorkflowCondition {
  ref: string;
  operator: "eq" | "ne" | "gt" | "gte" | "lt" | "lte" | "contains" | "is_set";
  value?: WorkflowValue;
}

export interface WorkflowTrigger {
  event: "manual" | "scheduled" | "webhook" | "record.created" | "record.updated" | "record.deleted" | "report.completed";
  entity?: string | null;
  webhook_id?: string | null;
  page_id?: string | null;
  report_id?: string | null;
  interval_seconds?: number | null;
  daily_time?: string | null;
  timezone?: string | null;
  parameters?: WorkflowParameter[];
}

export interface WorkflowParameter {
  name: string;
  label: string;
  type: "text" | "number" | "boolean" | "date";
  required?: boolean;
}

export interface WorkflowOutput {
  name: string;
  label: string;
  value_type?: "text" | "number" | "boolean" | "date" | "datetime" | "records";
  entity?: string;
  fields?: string[];
}

export interface WorkflowRecordCollectionValue {
  records: Array<Record<string, string | number | boolean | null> & { id: number }>;
  truncated: boolean;
}

export type WorkflowOutputScalar = string | number | boolean | null;
export type WorkflowOutputValue = WorkflowOutputScalar | WorkflowRecordCollectionValue;

export type WorkflowStep =
  | { type: "set_variable"; name: string; value: WorkflowValue }
  | { type: "create_record"; entity: string; values: Record<string, WorkflowValue> }
  | { type: "update_record"; entity: string; record_id: WorkflowValue; values: Record<string, WorkflowValue> }
  | { type: "delete_record"; entity: string; record_id: WorkflowValue }
  | {
      type: "query_records";
      entity: string;
      variable: string;
      limit?: number;
      filters?: WorkflowQueryFilter[];
    }
  | { type: "for_each"; items: WorkflowValue; item_variable: string; steps: WorkflowStep[] }
  | { type: "try_catch"; error_variable?: string; try_steps: WorkflowStep[]; catch_steps: WorkflowStep[] }
  | {
      type: "integration_call";
      integration: string;
      action?: string | null;
      integration_version?: string | null;
      integration_sha256?: string | null;
      connection_name?: string | null;
      payload?: Record<string, WorkflowValue>;
      result_variable?: string | null;
    }
  | { type: "branch"; condition: WorkflowCondition; then_steps: WorkflowStep[]; else_steps: WorkflowStep[] };

export interface WorkflowQueryFilter {
  field: string;
  operator: "equals" | "contains" | "gt" | "gte" | "lt" | "lte";
  value: WorkflowValue;
}

export interface Workflow {
  id: string;
  name: string;
  enabled?: boolean;
  trigger: WorkflowTrigger;
  run_as_role?: string | null;
  condition?: WorkflowCondition | null;
  steps: WorkflowStep[];
  outputs?: WorkflowOutput[];
}

export interface Blueprint {
  format_version: number;
  blueprint_version?: number;
  app_version?: string;
  meta: { name: string; description?: string };
  entities: Entity[];
  pages: Page[];
  theme?: ApplicationTheme;
  roles: Role[];
  workflows?: Workflow[];
  modules?: BlueprintModule[];
}

export interface BlueprintModule {
  id: string;
  version: string;
  manifest_sha256: string;
  configuration: Record<string, string | number | boolean | null>;
  enabled?: boolean;
  contributions?: {
    entities: string[];
    pages: string[];
    roles: string[];
    workflows: string[];
  } | null;
}

export function emptyBlueprint(name = "Nowa aplikacja"): Blueprint {
  return {
    format_version: FORMAT_VERSION,
    blueprint_version: 1,
    app_version: "0.1.0",
    meta: { name, description: "" },
    entities: [],
    pages: [],
    theme: { ...DEFAULT_APPLICATION_THEME },
    roles: [{ name: "admin", label: "Administrator", admin: true, permissions: [] }],
    workflows: [],
  };
}
