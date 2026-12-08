import type { EntityField } from "@business-studio/renderer";

/** Adds a field once or removes it, preserving the visual column/form order. */
export function toggleSelectedField(selected: readonly string[], fieldName: string): string[] {
  return selected.includes(fieldName)
    ? selected.filter((item) => item !== fieldName)
    : [...selected, fieldName];
}

/** Moves a selected field one position while keeping all other selections stable. */
export function moveSelectedField(
  selected: readonly string[],
  fieldName: string,
  direction: -1 | 1,
): string[] {
  const index = selected.indexOf(fieldName);
  const nextIndex = index + direction;
  if (index < 0 || nextIndex < 0 || nextIndex >= selected.length) return [...selected];

  const next = [...selected];
  [next[index], next[nextIndex]] = [next[nextIndex]!, next[index]!];
  return next;
}

/** Searches available fields by friendly name, technical name, type, and relation target. */
export function findAvailableFields(
  fields: readonly EntityField[],
  selected: readonly string[],
  query: string,
): EntityField[] {
  const selectedNames = new Set(selected);
  return fields.filter((field) => {
    if (selectedNames.has(field.name)) return false;
    return matchesFieldQuery(field, query);
  });
}

/** Searches all fields, including an already-selected value in a single binding. */
export function searchEntityFields(fields: readonly EntityField[], query: string): EntityField[] {
  return fields.filter((field) => matchesFieldQuery(field, query));
}

function matchesFieldQuery(field: EntityField, query: string): boolean {
  const term = fold(query.trim());
  if (!term) return true;
  const searchable = fold([field.label, field.name, field.type, field.target].filter(Boolean).join(" "));
  return searchable.includes(term);
}

function fold(value: string): string {
  return value.normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase("pl-PL");
}
