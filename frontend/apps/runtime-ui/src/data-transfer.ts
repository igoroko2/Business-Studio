import type { Entity, Role } from "@business-studio/renderer";

export interface TransferCapabilities {
  canExport: boolean;
  canImport: boolean;
}

export const MAX_IMPORT_BYTES = 2 * 1024 * 1024;

export function importFileFormat(name: string, size: number): "csv" | "json" | "xlsx" {
  if (size > MAX_IMPORT_BYTES) throw new Error("Plik importu przekracza limit 2 MiB.");
  const normalized = name.toLowerCase();
  if (normalized.endsWith(".xlsx")) return "xlsx";
  if (normalized.endsWith(".json")) return "json";
  if (normalized.endsWith(".csv")) return "csv";
  throw new Error("Wybierz plik CSV lub JSON.");
}

export function transferCapabilities(role: Role, entity: Entity): TransferCapabilities {
  if (role.admin) return { canExport: true, canImport: true };
  const permissions = (role.permissions ?? []).filter((permission) => permission.entity === entity.name);
  return {
    canExport: permissions.some((permission) => permission.actions.includes("read")),
    canImport: permissions.some((permission) => permission.actions.includes("create")),
  };
}

function parseCsvHeader(text: string): string[] {
  const headers: string[] = [];
  let value = "";
  let quoted = false;
  for (let index = 0; index < text.length; index += 1) {
    const character = text[index];
    if (quoted) {
      if (character === '"' && text[index + 1] === '"') {
        value += '"';
        index += 1;
      } else if (character === '"') {
        quoted = false;
      } else {
        value += character;
      }
    } else if (character === '"' && value === "") {
      quoted = true;
    } else if (character === ",") {
      headers.push(value.trim());
      value = "";
    } else if (character === "\r" || character === "\n") {
      break;
    } else {
      value += character;
    }
  }
  if (quoted) throw new Error("Nagłówek CSV zawiera niedomknięty cudzysłów.");
  headers.push(value.trim());
  if (
    headers.length === 0 ||
    headers.length > 100 ||
    headers.some((header) => !header) ||
    new Set(headers).size !== headers.length
  ) {
    throw new Error("Nagłówki CSV muszą być niepuste, unikalne i mieć najwyżej 100 kolumn.");
  }
  return headers;
}

export function importColumns(content: string, format: "csv" | "json"): string[] {
  if (format === "csv") return parseCsvHeader(content.replace(/^\uFEFF/, ""));
  let document: unknown;
  try {
    document = JSON.parse(content) as unknown;
  } catch {
    throw new Error("Plik nie zawiera poprawnego JSON.");
  }
  if (!Array.isArray(document) || document.length === 0 || document.length > 500) {
    throw new Error("JSON musi zawierać od 1 do 500 rekordów.");
  }
  if (document.some((row) => row === null || typeof row !== "object" || Array.isArray(row))) {
    throw new Error("Każdy rekord JSON musi być obiektem.");
  }
  const columns = [...new Set(document.flatMap((row) => Object.keys(row as Record<string, unknown>)))];
  if (columns.length === 0 || columns.length > 100) {
    throw new Error("JSON musi zawierać od 1 do 100 kolumn.");
  }
  return columns;
}

export function defaultImportMapping(columns: string[], entity: Entity): Record<string, string> {
  const fieldNames = new Set(entity.fields.map((field) => field.name));
  return Object.fromEntries(columns.map((column) => [column, fieldNames.has(column) ? column : ""]));
}

export function importMappingIsUsable(mapping: Record<string, string>): boolean {
  const targets = Object.values(mapping).filter(Boolean);
  return targets.length > 0 && new Set(targets).size === targets.length;
}
