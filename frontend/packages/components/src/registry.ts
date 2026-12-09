/**
 * Rejestr komponentów.
 *
 * Każdy komponent zgłasza tu swój typ i schemat właściwości.
 * Z tego schematu powstaje panel właściwości w Builderze i walidacja Blueprintu
 * (docs/ARCHITEKTURA.md, punkt 4).
 *
 * Wbudowane komponenty pochodzą z `blueprint/schema/v1/components.json` —
 * tego samego pliku, z którego korzysta backend (`backend/core/components.py`).
 */

/**
 * Typy właściwości, które Builder umie edytować w panelu właściwości.
 * "entity", "field" i "field_list" to odwołania do modelu danych Blueprintu.
 */
export type PropType =
  | "string"
  | "number"
  | "boolean"
  | "enum"
  | "entity"
  | "field"
  | "field_list"
  | "workflow"
  | "workflow_defaults"
  | "workflow_bindings"
  | "analytics_filters";

export const PROP_TYPES: readonly PropType[] = [
  "string",
  "number",
  "boolean",
  "enum",
  "entity",
  "field",
  "field_list",
  "workflow",
  "workflow_defaults",
  "workflow_bindings",
  "analytics_filters",
];

export interface PropDefinition {
  type: PropType;
  label: string;
  group?: string;
  default?: string | number | boolean;
  min?: number;
  max?: number;
  /** Dozwolone wartości, tylko dla typu "enum". */
  options?: readonly string[];
  /** Ogranicza wybór pola do wymienionych typów danych. */
  field_types?: readonly string[];
}

const FIELD_TYPES = new Set([
  "text", "long_text", "integer", "decimal", "boolean", "date", "datetime",
  "email", "phone", "enum", "relation", "tags",
]);

export interface ComponentDefinition {
  /** Unikalny identyfikator typu, np. "table" albo "form". */
  type: string;
  label: string;
  /** Czy komponent może zawierać inne komponenty (kontener). */
  container: boolean;
  props: Record<string, PropDefinition>;
}

export interface ComponentCatalog {
  catalog_version: number;
  components: ComponentDefinition[];
}

export class ComponentRegistry {
  private readonly definitions = new Map<string, ComponentDefinition>();

  /** Tworzy rejestr z katalogu JSON, sprawdzając jego poprawność. */
  static fromCatalog(catalog: ComponentCatalog): ComponentRegistry {
    const registry = new ComponentRegistry();
    for (const definition of catalog.components) {
      registry.register(definition);
    }
    return registry;
  }

  register(definition: ComponentDefinition): void {
    if (this.definitions.has(definition.type)) {
      throw new Error(`Komponent "${definition.type}" jest już zarejestrowany.`);
    }
    for (const [name, prop] of Object.entries(definition.props)) {
      if (!PROP_TYPES.includes(prop.type)) {
        throw new Error(`${definition.type}.${name}: nieznany typ właściwości "${prop.type}".`);
      }
      if (prop.group !== undefined && (typeof prop.group !== "string" || !prop.group.trim())) {
        throw new Error(`${definition.type}.${name}: grupa musi być niepustym tekstem.`);
      }
      if (prop.type === "enum" && (!prop.options || prop.options.length === 0)) {
        throw new Error(`${definition.type}.${name}: właściwość enum wymaga listy options.`);
      }
      if (prop.field_types !== undefined) {
        if (
          prop.type !== "field" || !Array.isArray(prop.field_types) || prop.field_types.length === 0 ||
          prop.field_types.some((fieldType) => typeof fieldType !== "string" || !FIELD_TYPES.has(fieldType)) ||
          new Set(prop.field_types).size !== prop.field_types.length
        ) {
          throw new Error(`${definition.type}.${name}: field_types zawiera nieprawidłowe typy pól.`);
        }
      }
      if ((prop.min !== undefined || prop.max !== undefined) && prop.type !== "number") {
        throw new Error(`${definition.type}.${name}: zakres min/max dotyczy tylko liczb.`);
      }
      if (
        (prop.min !== undefined && !Number.isFinite(prop.min)) ||
        (prop.max !== undefined && !Number.isFinite(prop.max)) ||
        (prop.min !== undefined && prop.max !== undefined && prop.min > prop.max)
      ) {
        throw new Error(`${definition.type}.${name}: nieprawidłowy zakres liczbowy.`);
      }
      if (
        prop.type === "number" && typeof prop.default === "number" &&
        ((prop.min !== undefined && prop.default < prop.min) ||
          (prop.max !== undefined && prop.default > prop.max))
      ) {
        throw new Error(`${definition.type}.${name}: wartość domyślna jest poza zakresem.`);
      }
    }
    this.definitions.set(definition.type, definition);
  }

  get(type: string): ComponentDefinition | undefined {
    return this.definitions.get(type);
  }

  has(type: string): boolean {
    return this.definitions.has(type);
  }

  list(): ComponentDefinition[] {
    return [...this.definitions.values()];
  }

  /** Wartości domyślne właściwości — używane, gdy Builder wstawia nowy komponent. */
  defaultProps(type: string): Record<string, unknown> {
    const definition = this.get(type);
    if (!definition) return {};
    const props: Record<string, unknown> = {};
    for (const [name, prop] of Object.entries(definition.props)) {
      if (prop.default !== undefined) props[name] = prop.default;
    }
    return props;
  }
}
