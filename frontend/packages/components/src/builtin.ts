/**
 * Wbudowany katalog komponentów — wspólny plik z backendem.
 */
import catalogJson from "../../../../blueprint/schema/v1/components.json";

import { ComponentRegistry, type ComponentCatalog } from "./registry";

// JSON z TypeScriptu ma typy wywnioskowane (np. type: string zamiast PropType),
// dlatego rzutowanie idzie przez unknown. Poprawność sprawdza fromCatalog przy rejestracji.
export const builtinCatalog = catalogJson as unknown as ComponentCatalog;

/** Nowy rejestr z wbudowanymi komponentami. */
export function createBuiltinRegistry(): ComponentRegistry {
  return ComponentRegistry.fromCatalog(builtinCatalog);
}
