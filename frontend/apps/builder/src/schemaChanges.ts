import type { Entity } from "@business-studio/renderer";

export interface SchemaChange {
  severity: "warning" | "info";
  entity: string;
  message: string;
}

export function compareModelSchemas(previous: Entity[], current: Entity[]): SchemaChange[] {
  const changes: SchemaChange[] = [];
  const currentByName = new Map(current.map((entity) => [entity.name, entity]));
  const previousNames = new Set(previous.map((entity) => entity.name));

  for (const oldEntity of previous) {
    const nextEntity = currentByName.get(oldEntity.name);
    if (!nextEntity) {
      changes.push({ severity: "warning", entity: oldEntity.label, message: "Encji nie ma już w Blueprintcie. Runtime przestanie ją udostępniać, ale jej tabela i dane nie są automatycznie usuwane." });
      continue;
    }
    const nextFields = new Map(nextEntity.fields.map((field) => [field.name, field]));
    for (const oldField of oldEntity.fields) {
      const nextField = nextFields.get(oldField.name);
      if (!nextField) {
        changes.push({ severity: "warning", entity: `${oldEntity.label}.${oldField.label}`, message: "Usunięcie pola wymaga jawnego planu migracji; Runtime blokuje taką zmianę automatyczną." });
        continue;
      }
      if (oldField.type !== nextField.type) {
        changes.push({ severity: "warning", entity: `${oldEntity.label}.${oldField.label}`, message: `Zmiana typu z „${oldField.type}” na „${nextField.type}” wymaga jawnej migracji.` });
      }
      if (Boolean(oldField.required) !== Boolean(nextField.required)) {
        changes.push({ severity: "warning", entity: `${oldEntity.label}.${oldField.label}`, message: "Zmiana obowiązkowości wymaga jawnej migracji i weryfikacji istniejących rekordów." });
      }
      if (Boolean(oldField.unique) !== Boolean(nextField.unique)) {
        changes.push({ severity: "warning", entity: `${oldEntity.label}.${oldField.label}`, message: "Zmiana unikalności wymaga jawnej migracji i sprawdzenia powtórzonych wartości." });
      }
      if (oldField.target !== nextField.target || oldField.on_delete !== nextField.on_delete) {
        changes.push({ severity: "warning", entity: `${oldEntity.label}.${oldField.label}`, message: "Zmiana relacji wymaga jawnego planu migracji." });
      }
      if (JSON.stringify(oldField.options ?? []) !== JSON.stringify(nextField.options ?? [])) {
        changes.push({ severity: "warning", entity: `${oldEntity.label}.${oldField.label}`, message: "Zmiana wartości enum może wymagać migracji i mapowania istniejących danych." });
      }
    }
    for (const field of nextEntity.fields) {
      if (!oldEntity.fields.some((old) => old.name === field.name) && (field.required || field.unique || field.type === "relation")) {
        changes.push({ severity: "warning", entity: `${nextEntity.label}.${field.label}`, message: "Nowe pole wymagane, unikalne lub relacyjne może blokować migrację bazy z istniejącymi rekordami." });
      }
    }
  }

  for (const entity of current) {
    if (!previousNames.has(entity.name)) {
      changes.push({ severity: "info", entity: entity.label, message: "Nowa encja zostanie utworzona jako nowa tabela przy migracji Runtime." });
    }
  }
  return changes;
}
