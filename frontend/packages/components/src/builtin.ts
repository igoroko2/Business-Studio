/**
 * Wbudowany katalog komponentów — wspólny plik z backendem.
 */
import catalogJson from "../../../../blueprint/schema/v1/components.json";

import { ComponentRegistry, type ComponentCatalog } from "./registry";

export const builtinCatalog = catalogJson as ComponentCatalog;

/** Nowy rejestr z wbudowanymi komponentami. */
export function createBuiltinRegistry(): ComponentRegistry {
  return ComponentRegistry.fromCatalog(builtinCatalog);
}
