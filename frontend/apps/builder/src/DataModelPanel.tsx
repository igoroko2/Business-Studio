/** Blueprint Data Model Builder — encje, pola, relacje i podstawowe walidacje. */

import type { Blueprint, Entity, EntityField, FieldType } from "@business-studio/renderer";
import { useRef, useState } from "react";
import { EntityDiagram } from "./EntityDiagram";
import { compareModelSchemas } from "./schemaChanges";
import { SchemaRemovalDialog } from "./SchemaRemovalDialog";
import { planEntityRemoval, planFieldRemoval, removeFieldAt } from "./schemaRemoval";

const FIELD_TYPES: { value: FieldType; label: string }[] = [
  { value: "text", label: "Tekst" },
  { value: "long_text", label: "Długi tekst" },
  { value: "integer", label: "Liczba całkowita" },
  { value: "decimal", label: "Liczba dziesiętna" },
  { value: "boolean", label: "Tak/Nie" },
  { value: "date", label: "Data" },
  { value: "datetime", label: "Data i godzina" },
  { value: "email", label: "E-mail" },
  { value: "phone", label: "Telefon" },
  { value: "enum", label: "Lista wyboru" },
  { value: "relation", label: "Relacja" },
  { value: "tags", label: "Tagi" },
];

const TEXT_TYPES = new Set<FieldType>(["text", "long_text", "email", "phone"]);
const NUMBER_TYPES = new Set<FieldType>(["integer", "decimal"]);
const INDEXABLE_TYPES = new Set<FieldType>([
  "text", "integer", "decimal", "boolean", "date", "datetime", "email", "phone", "enum",
]);

function canIndexField(field: EntityField): boolean {
  if (!INDEXABLE_TYPES.has(field.type)) return false;
  if (["text", "email", "phone"].includes(field.type)) return (field.max_length ?? 255) <= 500;
  if (field.type === "enum") return (field.options ?? []).every((option) => option.length <= 500);
  return true;
}

interface Props {
  blueprint: Pick<Blueprint, "entities" | "pages" | "roles" | "workflows">;
  baselineEntities: Entity[];
  onChange: (entities: Entity[]) => void;
}

type PendingRemoval =
  | { kind: "entity"; entityName: string }
  | { kind: "field"; entityName: string; fieldIndex: number };

function safeName(value: string): string {
  const map: Record<string, string> = {
    ą: "a", ć: "c", ę: "e", ł: "l", ń: "n", ó: "o", ś: "s", ź: "z", ż: "z",
  };
  return value
    .toLowerCase()
    .replace(/[ąćęłńóśźż]/g, (char) => map[char] ?? char)
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 63);
}

function nextName(base: string, names: Set<string>): string {
  if (!names.has(base)) return base;
  let suffix = 2;
  while (names.has(`${base}_${suffix}`)) suffix += 1;
  return `${base}_${suffix}`;
}

function newEntity(entities: Entity[]): Entity {
  const name = nextName("encja", new Set(entities.map((entity) => entity.name)));
  return {
    name,
    label: "Nowa encja",
    label_plural: "",
    fields: [{ name: "nazwa", label: "Nazwa", type: "text", required: true }],
  };
}

function newField(entity: Entity): EntityField {
  const name = nextName("pole", new Set(entity.fields.map((field) => field.name)));
  return { name, label: "Nowe pole", type: "text", required: false, unique: false };
}

function FieldDefault({ field, onChange }: { field: EntityField; onChange: (value: EntityField["default"]) => void }) {
  if (field.type === "tags") return <small>Wartość początkowa: pusta lista tagów.</small>;
  if (field.type === "boolean") {
    return (
      <label className="bs-model-check">
        <input
          type="checkbox"
          checked={field.default === true}
          onChange={(event) => onChange(event.target.checked)}
        />
        Wartość domyślna: tak
      </label>
    );
  }
  if (field.type === "enum") {
    return (
      <select
        aria-label="Wartość domyślna"
        value={String(field.default ?? "")}
        onChange={(event) => onChange(event.target.value || undefined)}
      >
        <option value="">Bez wartości domyślnej</option>
        {(field.options ?? []).map((option) => <option key={option} value={option}>{option}</option>)}
      </select>
    );
  }
  const numeric = NUMBER_TYPES.has(field.type);
  return (
    <input
      aria-label="Wartość domyślna"
      type={numeric ? "number" : "text"}
      step={field.type === "decimal" ? "any" : undefined}
      value={field.default === undefined || field.default === null ? "" : String(field.default)}
      onChange={(event) => {
        const value = event.target.value;
        onChange(value === "" ? undefined : numeric ? Number(value) : value);
      }}
    />
  );
}

export function DataModelPanel({ blueprint, baselineEntities, onChange }: Props) {
  const { entities } = blueprint;
  const [selectedIndex, setSelectedIndex] = useState<number | null>(entities.length ? 0 : null);
  const [showDiagram, setShowDiagram] = useState(true);
  const [pendingRemoval, setPendingRemoval] = useState<PendingRemoval | null>(null);
  const removalTriggerRef = useRef<HTMLButtonElement | null>(null);
  const selected = selectedIndex === null ? null : entities[selectedIndex] ?? null;
  const schemaChanges = compareModelSchemas(baselineEntities, entities);
  const removalPlan = pendingRemoval?.kind === "entity"
    ? planEntityRemoval(pendingRemoval.entityName, entities, baselineEntities, blueprint)
    : pendingRemoval
      ? planFieldRemoval(pendingRemoval.entityName, pendingRemoval.fieldIndex, entities, baselineEntities, blueprint)
      : null;

  function replaceEntity(index: number, updated: Entity) {
    onChange(entities.map((entity, current) => current === index ? updated : entity));
  }

  function addEntity() {
    const entity = newEntity(entities);
    onChange([...entities, entity]);
    setSelectedIndex(entities.length);
  }

  function requestRemoval(removal: PendingRemoval, trigger: HTMLButtonElement) {
    removalTriggerRef.current = trigger;
    setPendingRemoval(removal);
  }

  function cancelRemoval() {
    setPendingRemoval(null);
    window.setTimeout(() => removalTriggerRef.current?.focus(), 0);
  }

  function confirmRemoval() {
    if (!pendingRemoval || !removalPlan?.canConfirm) return;
    if (pendingRemoval.kind === "entity") {
      const index = entities.findIndex((entity) => entity.name === pendingRemoval.entityName);
      if (index < 0) return cancelRemoval();
      const remaining = entities.filter((_, current) => current !== index);
      const nextIndex = remaining.length ? Math.min(index, remaining.length - 1) : null;
      onChange(remaining);
      setSelectedIndex(nextIndex);
      setPendingRemoval(null);
      window.setTimeout(() => {
        const target = nextIndex === null
          ? document.getElementById("bs-model-add-entity")
          : document.getElementById(`bs-model-entity-${nextIndex}`);
        target?.focus();
      }, 0);
      return;
    }

    const entityIndex = entities.findIndex((entity) => entity.name === pendingRemoval.entityName);
    const entity = entities[entityIndex];
    if (!entity) return cancelRemoval();
    const updated = removeFieldAt(entity, pendingRemoval.fieldIndex);
    if (updated === entity) return cancelRemoval();
    onChange(entities.map((item, index) => index === entityIndex ? updated : item));
    setPendingRemoval(null);
    window.setTimeout(() => document.getElementById("bs-model-add-field")?.focus(), 0);
  }

  function addField() {
    if (selectedIndex === null || !selected) return;
    replaceEntity(selectedIndex, { ...selected, fields: [...selected.fields, newField(selected)] });
  }

  function updateField(index: number, updated: EntityField) {
    if (selectedIndex === null || !selected) return;
    replaceEntity(selectedIndex, {
      ...selected,
      fields: selected.fields.map((field, current) => current === index ? updated : field),
    });
  }

  return (
    <section className="bs-data-model" aria-label="Model danych">
      <aside className="bs-data-entities">
        <header>
          <h2>Encje</h2>
          <button id="bs-model-add-entity" type="button" onClick={addEntity}>+ Dodaj encję</button>
        </header>
        {entities.length === 0 ? (
          <p className="bs-empty">Dodaj pierwszą encję, np. Klient lub Zamówienie.</p>
        ) : (
          <ul>
            {entities.map((entity, index) => (
              <li key={`${entity.name}-${index}`}>
                <button
                  type="button"
                  id={`bs-model-entity-${index}`}
                  className={index === selectedIndex ? "bs-model-selected" : ""}
                  onClick={() => setSelectedIndex(index)}
                >
                  <strong>{entity.label}</strong>
                  <code>{entity.name}</code>
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      <div className="bs-data-fields">
        {schemaChanges.length > 0 && (
          <aside className="bs-schema-review" aria-label="Przegląd zmian modelu">
            <h3>Przegląd zmian od otwarcia projektu</h3>
            <p>To porównanie Blueprintu, nie odczyt bieżącej bazy danych. Runtime ponownie sprawdza plan migracji i blokuje niebezpieczne zmiany.</p>
            <ul>
              {schemaChanges.map((change, index) => (
                <li className={change.severity === "warning" ? "bs-schema-warning" : "bs-schema-info"} key={`${change.entity}-${index}`}>
                  <strong>{change.entity}</strong>
                  <span>{change.message}</span>
                </li>
              ))}
            </ul>
          </aside>
        )}
        {!selected || selectedIndex === null ? (
          <p className="bs-empty">Wybierz encję lub utwórz nową.</p>
        ) : (
          <>
            <header className="bs-model-header">
              <div>
                <h2>{selected.label}</h2>
                <p>Model trafia do tabel PostgreSQL po walidacji i migracji Blueprintu.</p>
              </div>
              <button
                type="button"
                className="bs-danger"
                onClick={(event) => requestRemoval({ kind: "entity", entityName: selected.name }, event.currentTarget)}
              >
                Usuń encję
              </button>
            </header>

            <div className="bs-entity-settings">
              <label>
                Nazwa wyświetlana
                <input
                  value={selected.label}
                  onChange={(event) => replaceEntity(selectedIndex, { ...selected, label: event.target.value })}
                />
              </label>
              <label>
                Identyfikator SQL
                <input
                  value={selected.name}
                  pattern="[a-z][a-z0-9_]{0,62}"
                  onChange={(event) => replaceEntity(selectedIndex, {
                    ...selected,
                    name: safeName(event.target.value),
                  })}
                />
              </label>
              <label>
                Etykieta liczby mnogiej
                <input
                  value={selected.label_plural ?? ""}
                  onChange={(event) => replaceEntity(selectedIndex, { ...selected, label_plural: event.target.value })}
                />
              </label>
              <label>
                Pole nazwy rekordu
                <select
                  value={selected.display_field ?? ""}
                  onChange={(event) => replaceEntity(selectedIndex, {
                    ...selected,
                    display_field: event.target.value || null,
                  })}
                >
                  <option value="">Wybierz pole</option>
                  {selected.fields.map((field) => <option key={field.name} value={field.name}>{field.label}</option>)}
                </select>
              </label>
            </div>

            <section className="bs-erd-section">
              <button
                type="button"
                className="bs-erd-toggle"
                aria-expanded={showDiagram}
                onClick={() => setShowDiagram((current) => !current)}
              >
                {showDiagram ? "Ukryj diagram relacji" : "Pokaż diagram relacji"}
                <span aria-hidden="true">{showDiagram ? "⌃" : "⌄"}</span>
              </button>
              {showDiagram && (
                <EntityDiagram
                  entities={entities}
                  onSelect={(entityName) => {
                    const index = entities.findIndex((entity) => entity.name === entityName);
                    if (index >= 0) setSelectedIndex(index);
                  }}
                />
              )}
            </section>

            <div className="bs-model-fields-header">
              <h3>Pola ({selected.fields.length})</h3>
              <button id="bs-model-add-field" type="button" onClick={addField}>+ Dodaj pole</button>
            </div>

            {selected.fields.map((field, index) => {
              const stringType = TEXT_TYPES.has(field.type);
              const numericType = NUMBER_TYPES.has(field.type);
              return (
                <fieldset className="bs-model-field" key={`${field.name}-${index}`}>
                  <legend>Pole {index + 1}</legend>
                  <button
                    type="button"
                    className="bs-model-remove"
                    aria-label={`Usuń pole ${field.label}`}
                    disabled={selected.fields.length === 1}
                    onClick={(event) => requestRemoval({ kind: "field", entityName: selected.name, fieldIndex: index }, event.currentTarget)}
                  >
                    Usuń
                  </button>
                  <label>
                    Etykieta
                    <input
                      value={field.label}
                      onChange={(event) => updateField(index, { ...field, label: event.target.value })}
                    />
                  </label>
                  <label>
                    Identyfikator
                    <input
                      value={field.name}
                      pattern="[a-z][a-z0-9_]{0,62}"
                      onChange={(event) => updateField(index, { ...field, name: safeName(event.target.value) })}
                    />
                  </label>
                  <label>
                    Typ
                    <select
                      value={field.type}
                      onChange={(event) => {
                        const type = event.target.value as FieldType;
                        const updated: EntityField = { ...field, type };
                        if (type !== "enum") delete updated.options;
                        if (type !== "relation") { delete updated.target; delete updated.on_delete; }
                        if (!INDEXABLE_TYPES.has(type)) delete updated.indexed;
                        if (type === "tags") { updated.unique = false; delete updated.default; }
                        if (type !== "tags" && Array.isArray(updated.default)) delete updated.default;
                        if (!TEXT_TYPES.has(type)) { delete updated.max_length; delete updated.pattern; }
                        if (!NUMBER_TYPES.has(type)) { delete updated.min; delete updated.max; }
                        updateField(index, updated);
                      }}
                    >
                      {FIELD_TYPES.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                    </select>
                  </label>
                  <FieldDefault field={field} onChange={(value) => updateField(index, { ...field, default: value })} />
                  <label className="bs-model-check">
                    <input
                      type="checkbox"
                      checked={Boolean(field.required)}
                      onChange={(event) => updateField(index, { ...field, required: event.target.checked })}
                    />
                    Wymagane
                  </label>
                  <label className="bs-model-check">
                    <input
                      type="checkbox"
                      checked={Boolean(field.unique)}
                      disabled={field.type === "tags"}
                      onChange={(event) => updateField(index, {
                        ...field,
                        unique: event.target.checked,
                        ...(event.target.checked ? { indexed: false } : {}),
                      })}
                    />
                    Wartość unikalna
                  </label>
                  <label className="bs-model-check" title="Indeks może przyspieszyć filtrowanie i raporty, ale zwiększa rozmiar bazy i koszt zapisów.">
                    <input
                      type="checkbox"
                      checked={Boolean(field.indexed) || Boolean(field.unique) || field.type === "relation"}
                      disabled={!canIndexField(field) || Boolean(field.unique)}
                      onChange={(event) => updateField(index, { ...field, indexed: event.target.checked })}
                    />
                    Indeks dla filtrów i raportów
                  </label>
                  <small>
                    {field.unique
                      ? "Pole unikalne otrzymuje indeks automatycznie."
                      : field.type === "relation"
                        ? "Pola relacji otrzymują indeks automatycznie."
                        : canIndexField(field)
                          ? "Indeks może przyspieszyć filtrowanie, ale zajmuje miejsce i spowalnia zapisy. Wyłączenie opcji nie usuwa istniejącego indeksu; wymaga on osobnej migracji."
                          : "Indeks nie jest dostępny dla tagów, długiego tekstu ani tekstu dłuższego niż 500 znaków. Usunięcie istniejącego indeksu wymaga osobnej migracji."}
                  </small>
                  {stringType && (
                    <label>
                      Maksymalna długość
                      <input
                        type="number"
                        min={1}
                        max={10000}
                        value={field.max_length ?? ""}
                        onChange={(event) => updateField(index, {
                          ...field,
                          max_length: event.target.value ? Number(event.target.value) : null,
                          ...(event.target.value && Number(event.target.value) > 500 ? { indexed: false } : {}),
                        })}
                      />
                    </label>
                  )}
                  {numericType && (
                    <>
                      <label>
                        Minimum
                        <input
                          type="number"
                          step={field.type === "decimal" ? "any" : 1}
                          value={field.min ?? ""}
                          onChange={(event) => updateField(index, {
                            ...field,
                            min: event.target.value ? Number(event.target.value) : null,
                          })}
                        />
                      </label>
                      <label>
                        Maksimum
                        <input
                          type="number"
                          step={field.type === "decimal" ? "any" : 1}
                          value={field.max ?? ""}
                          onChange={(event) => updateField(index, {
                            ...field,
                            max: event.target.value ? Number(event.target.value) : null,
                          })}
                        />
                      </label>
                    </>
                  )}
                  {field.type === "enum" && (
                    <label className="bs-model-wide">
                      Dozwolone wartości (oddziel przecinkami)
                      <input
                        value={(field.options ?? []).join(", ")}
                        onChange={(event) => updateField(index, {
                          ...field,
                          options: event.target.value.split(",").map((item) => item.trim()).filter(Boolean),
                        })}
                      />
                    </label>
                  )}
                  {field.type === "relation" && (
                    <>
                      <label>
                        Encja docelowa
                        <select
                          value={field.target ?? ""}
                          onChange={(event) => updateField(index, { ...field, target: event.target.value || null })}
                        >
                          <option value="">Wybierz encję</option>
                          {entities.map((entity) => <option key={entity.name} value={entity.name}>{entity.label}</option>)}
                        </select>
                      </label>
                      <label>
                        Po usunięciu rekordu docelowego
                        <select
                          value={field.on_delete ?? "restrict"}
                          onChange={(event) => updateField(index, {
                            ...field,
                            on_delete: event.target.value as EntityField["on_delete"],
                          })}
                        >
                          <option value="restrict">Zablokuj usunięcie</option>
                          <option value="set_null" disabled={Boolean(field.required)}>Wyczyść relację</option>
                          <option value="cascade">Usuń powiązane dane</option>
                        </select>
                      </label>
                    </>
                  )}
                  {stringType && (
                    <label className="bs-model-wide">
                      Wzorzec walidacji (regex)
                      <input
                        value={field.pattern ?? ""}
                        onChange={(event) => updateField(index, { ...field, pattern: event.target.value || null })}
                      />
                    </label>
                  )}
                </fieldset>
              );
            })}
          </>
        )}
      </div>
      {pendingRemoval && removalPlan && (
        <SchemaRemovalDialog plan={removalPlan} onCancel={cancelRemoval} onConfirm={confirmRemoval} />
      )}
    </section>
  );
}
