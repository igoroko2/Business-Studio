/**
 * Rejestr komponentów.
 *
 * Każdy komponent zgłasza tu swój typ i schemat właściwości.
 * Z tego schematu powstanie automatycznie panel właściwości w Builderze
 * i walidacja Blueprintu (patrz docs/ARCHITEKTURA.md, punkt 4).
 *
 * Na etapie 1 to szkielet: rejestracja, odczyt i lista.
 * Konkretne komponenty (tabela, formularz, karta, wykres...) dochodzą w etapie 2.
 */

/** Typy właściwości, które Builder umie edytować w panelu właściwości. */
export type PropType = "string" | "number" | "boolean" | "enum";

export interface PropDefinition {
  type: PropType;
  label: string;
  default?: string | number | boolean;
  /** Dozwolone wartości, tylko dla typu "enum". */
  options?: readonly string[];
}

export interface ComponentDefinition {
  /** Unikalny identyfikator typu, np. "table" albo "form". */
  type: string;
  label: string;
  /** Czy komponent może zawierać inne komponenty (kontener). */
  container: boolean;
  props: Record<string, PropDefinition>;
}

export class ComponentRegistry {
  private readonly definitions = new Map<string, ComponentDefinition>();

  register(definition: ComponentDefinition): void {
    if (this.definitions.has(definition.type)) {
      throw new Error(`Komponent "${definition.type}" jest już zarejestrowany.`);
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
}
