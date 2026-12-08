import type { Entity } from "@business-studio/renderer";

export interface SchemaRemovalPlan {
  title: string;
  subject: string;
  summary: string;
  references: string[];
  blockerTitle?: string;
  canConfirm: boolean;
  confirmLabel: string;
}

export function planEntityRemoval(
  entityName: string,
  entities: Entity[],
  baselineEntities: Entity[],
): SchemaRemovalPlan {
  const entity = entities.find((item) => item.name === entityName);
  if (!entity) {
    return {
      title: "Nie znaleziono encji",
      subject: entityName,
      summary: "Odśwież model danych przed ponowieniem tej operacji.",
      references: [],
      blockerTitle: "Operacja jest niedostępna:",
      canConfirm: false,
      confirmLabel: "Usuń encję",
    };
  }

  const references = entities
    .filter((item) => item.name !== entityName)
    .flatMap((item) => item.fields
      .filter((field) => field.type === "relation" && field.target === entityName)
      .map((field) => `${item.label} · ${field.label}`));
  const wasInBaseline = baselineEntities.some((item) => item.name === entityName);

  return {
    title: "Usunąć encję z projektu?",
    subject: entity.label,
    summary: wasInBaseline
      ? "Ta encja była w Blueprintcie przy otwarciu projektu. Usunięcie definicji nie kasuje automatycznie tabeli ani rekordów. Panel nie odczytuje bazy; przed publikacją Runtime osobno waliduje migrację."
      : "Ta encja nie występowała w Blueprintcie przy otwarciu projektu. Panel nie odczytuje stanu wdrożonej bazy; usunięcie definicji nie kasuje automatycznie tabeli ani rekordów.",
    references,
    ...(references.length > 0 ? { blockerTitle: "Najpierw zmień lub usuń te pola relacyjne:" } : {}),
    canConfirm: references.length === 0,
    confirmLabel: "Usuń encję",
  };
}

export function planFieldRemoval(
  entityName: string,
  fieldIndex: number,
  entities: Entity[],
  baselineEntities: Entity[],
): SchemaRemovalPlan {
  const entity = entities.find((item) => item.name === entityName);
  const field = entity?.fields[fieldIndex];
  if (!entity || !field) {
    return {
      title: "Nie znaleziono pola",
      subject: entityName,
      summary: "Odśwież model danych przed ponowieniem tej operacji.",
      references: [],
      blockerTitle: "Operacja jest niedostępna:",
      canConfirm: false,
      confirmLabel: "Usuń pole",
    };
  }

  const inBaseline = baselineEntities
    .find((item) => item.name === entityName)
    ?.fields.some((item) => item.name === field.name) ?? false;
  const canRemove = entity.fields.length > 1;

  return {
    title: "Usunąć pole z projektu?",
    subject: `${entity.label} · ${field.label}`,
    summary: inBaseline
      ? "To pole było w Blueprintcie przy otwarciu projektu. Usunięcie definicji nie kasuje automatycznie danych. Panel nie odczytuje bazy; przed publikacją Runtime osobno waliduje migrację. Sprawdź też komponenty korzystające z tego pola."
      : "Pole zostało dodane po otwarciu projektu. Usunięcie wycofa je z Blueprintu; panel nie odczytuje stanu wdrożonej bazy. Sprawdź przegląd zmian i komponenty korzystające z tego pola.",
    references: canRemove ? [] : ["Encja musi zawierać co najmniej jedno pole."],
    ...(!canRemove ? { blockerTitle: "Nie można usunąć ostatniego pola:" } : {}),
    canConfirm: canRemove,
    confirmLabel: "Usuń pole",
  };
}

export function removeFieldAt(entity: Entity, fieldIndex: number): Entity {
  if (entity.fields.length <= 1 || fieldIndex < 0 || fieldIndex >= entity.fields.length) return entity;
  const removedField = entity.fields[fieldIndex];
  if (!removedField) return entity;
  const fields = entity.fields.filter((_, index) => index !== fieldIndex);
  return {
    ...entity,
    fields,
    ...(entity.display_field === removedField.name
      ? { display_field: fields[0]?.name ?? null }
      : {}),
  };
}
