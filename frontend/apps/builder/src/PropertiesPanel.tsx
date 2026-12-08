/**
 * Panel właściwości — generowany automatycznie ze schematu komponentu
 * w rejestrze (docs/ARCHITEKTURA.md, punkt 4). Dodanie komponentu do katalogu
 * nie wymaga pisania tu nic nowego.
 */

import type { ComponentRegistry, PropDefinition } from "@business-studio/components";
import type { Blueprint, EntityField, ResponsiveLayout, ResponsiveSettings, ViewNode } from "@business-studio/renderer";
import { useState } from "react";
import { clearedEntityBindings, fieldOptionLabel, getEntityBindingDefaults } from "./bindings";
import { buildInspectorSections, INSPECTOR_SECTIONS, type InspectorSectionId } from "./inspectorSections";
import type { BuilderViewport } from "./preferences";

interface Props {
  registry: ComponentRegistry;
  blueprint: Blueprint;
  node: ViewNode | null;
  responsiveViewport: BuilderViewport;
  onResponsiveChange: (responsive: ResponsiveSettings | undefined) => void;
  readOnly?: boolean;
  onChange: (name: string, value: unknown) => void;
  onChangeMany: (values: Record<string, unknown>) => void;
}

/** Pola, których wartością jest nazwa encji / pola — listy zależne od modelu danych. */
function entityOptions(blueprint: Blueprint): { value: string; label: string }[] {
  return blueprint.entities.map((entity) => ({
    value: entity.name,
    label: `${entity.label} · ${entity.name}`,
  }));
}

function fieldOptions(blueprint: Blueprint, entityName: unknown, allowedTypes?: readonly string[]): EntityField[] {
  const entity = blueprint.entities.find((e) => e.name === entityName);
  return entity
    ? entity.fields.filter((field) => !allowedTypes || allowedTypes.includes(field.type))
    : [];
}

function PropEditor({
  name,
  def,
  value,
  blueprint,
  node,
  onChange,
  onChangeMany,
}: {
  name: string;
  def: PropDefinition;
  value: unknown;
  blueprint: Blueprint;
  node: ViewNode;
  onChange: (name: string, value: unknown) => void;
  onChangeMany: (values: Record<string, unknown>) => void;
}) {
  const id = `prop-${name}`;
  const shownValue = value === undefined ? def.default : value;

  if (node.type === "button" && name === "action") {
    return (
      <label htmlFor={id} className="bs-prop">
        <span>Akcja po kliknięciu</span>
        <select id={id} value={shownValue === "run_workflow" ? "run_workflow" : "none"} onChange={(e) => onChange(name, e.target.value === "none" ? "" : e.target.value)}>
          <option value="none">Brak akcji</option>
          <option value="run_workflow">Uruchom workflow ręczny</option>
        </select>
      </label>
    );
  }

  switch (def.type) {
    case "boolean":
      return (
        <label htmlFor={id} className="bs-prop">
          <span>{def.label}</span>
          <input
            id={id}
            type="checkbox"
            checked={Boolean(shownValue)}
            onChange={(e) => onChange(name, e.target.checked)}
          />
        </label>
      );

    case "number":
      return (
        <label htmlFor={id} className="bs-prop">
          <span>{def.label}</span>
          <input
            id={id}
            type="number"
            min={def.min}
            max={def.max}
            step={1}
            value={shownValue === undefined ? "" : String(shownValue)}
            onChange={(e) => onChange(name, e.target.value === "" ? undefined : Number(e.target.value))}
          />
        </label>
      );

    case "enum":
    case "entity":
    case "field":
    case "workflow": {
      const options: { value: string; label: string }[] =
        def.type === "enum"
          ? [...(def.options ?? [])].map((option) => ({ value: option, label: option }))
          : def.type === "entity"
            ? entityOptions(blueprint)
            : def.type === "field"
              ? fieldOptions(
                  blueprint,
                  node.props?.entity,
                  def.field_types ?? (node.type === "stat" && name === "value_field" ? ["integer", "decimal"] : undefined),
                ).map((field) => ({ value: field.name, label: fieldOptionLabel(field) }))
              : (blueprint.workflows ?? [])
                  .filter((workflow) => workflow.enabled !== false && workflow.trigger.event === "manual")
                  .map((workflow) => ({ value: workflow.id, label: workflow.name }));
      return (
        <label htmlFor={id} className="bs-prop">
          <span>{def.label}</span>
          <select
            id={id}
            value={String(shownValue ?? "")}
            onChange={(event) => {
              const nextValue = event.target.value;
              if (def.type === "entity") {
                const entity = blueprint.entities.find((candidate) => candidate.name === nextValue);
                onChangeMany(entity ? getEntityBindingDefaults(node.type, entity) : clearedEntityBindings(node.type));
              } else {
                onChange(name, nextValue || undefined);
              }
            }}
          >
            <option value="">{def.type === "workflow" ? "— wybierz workflow —" : "—"}</option>
            {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </label>
      );
    }

    case "field_list": {
      const options = fieldOptions(blueprint, node.props?.entity);
      const selected = Array.isArray(shownValue) ? (shownValue as string[]) : [];
      const toggle = (field: string) =>
        onChange(
          name,
          selected.includes(field) ? selected.filter((f) => f !== field) : [...selected, field],
        );
      return (
        <fieldset className="bs-prop">
          <legend>{def.label}</legend>
          {options.length === 0 && <small>Najpierw wybierz encję.</small>}
          {options.map((field) => (
            <label key={field.name} className="bs-checkbox">
              <input
                type="checkbox"
                checked={selected.includes(field.name)}
                onChange={() => toggle(field.name)}
              />
              {fieldOptionLabel(field)}
            </label>
          ))}
        </fieldset>
      );
    }

    default:
      return (
        <label htmlFor={id} className="bs-prop">
          <span>{def.label}</span>
          <input
            id={id}
            type="text"
            value={String(shownValue ?? "")}
            onChange={(e) => onChange(name, e.target.value)}
          />
        </label>
      );
  }
}

export function PropertiesPanel({
  registry,
  blueprint,
  node,
  responsiveViewport,
  onResponsiveChange,
  onChange,
  onChangeMany,
  readOnly = false,
}: Props) {
  const [activeSection, setActiveSection] = useState<InspectorSectionId>("general");
  if (!node) {
    return <p className="bs-empty">Zaznacz komponent, aby zobaczyć jego właściwości.</p>;
  }
  const definition = registry.get(node.type);
  if (!definition) {
    return <p className="bs-empty">Nieznany komponent: {node.type}</p>;
  }
  const entries = Object.entries(definition.props).filter(
    ([name]) =>
      (name !== "workflow_id" || node.props?.action === "run_workflow") &&
      !(node.type === "stat" && name === "value_field" && (node.props?.aggregate ?? "count") === "count"),
  );
  const breakpoint = responsiveViewport === "desktop" ? null : responsiveViewport;
  const responsiveValue = breakpoint ? node.responsive?.[breakpoint] ?? {} : {};
  const updateResponsive = (name: keyof ResponsiveLayout, value: ResponsiveLayout[keyof ResponsiveLayout] | undefined) => {
    if (!breakpoint) return;
    const nextBreakpoint = { ...responsiveValue, [name]: value };
    if (value === undefined) delete nextBreakpoint[name];
    const next = { ...node.responsive, [breakpoint]: nextBreakpoint };
    if (Object.keys(nextBreakpoint).length === 0) delete next[breakpoint];
    onResponsiveChange(Object.keys(next).length > 0 ? next : undefined);
  };
  const sections = buildInspectorSections(entries);
  const availableSections = INSPECTOR_SECTIONS.filter(
    (section) => section.id === "responsive" || sections.has(section.id),
  );
  const selectedSection = availableSections.some((section) => section.id === activeSection)
    ? activeSection
    : availableSections[0]?.id ?? "responsive";
  const selectedProperties = sections.get(selectedSection) ?? [];
  return (
    <div className="bs-properties">
      <header>
        <strong>{definition.label}</strong>
        <code>{node.id}</code>
      </header>
      {readOnly && <p className="bs-feature-note" role="status">Ta warstwa jest zablokowana. Odblokuj ją w drzewie warstw, aby edytować właściwości.</p>}
      {node.type === "button" && (
        <p className="bs-feature-note" role="note">
          Przycisk może uruchomić aktywny workflow ręczny. Runtime i backend sprawdzają uprawnienia roli przed wykonaniem.
        </p>
      )}
      {entries.length === 0 && <small>Ten komponent nie ma właściwości.</small>}
      <nav className="bs-inspector-tabs" aria-label="Sekcje właściwości">
        {availableSections.map((section) => (
          <button
            key={section.id}
            type="button"
            aria-pressed={selectedSection === section.id}
            onClick={() => setActiveSection(section.id)}
          >
            {section.label}
          </button>
        ))}
      </nav>
      {selectedSection === "responsive" ? (
        <details className="bs-prop-group bs-responsive-group" open>
          <summary>Układ dla urządzenia</summary>
          <div className="bs-prop-group-content">
            {breakpoint === null ? (
              <p className="bs-feature-note" role="status">
                Wybierz Tablet lub Telefon w pasku nad Canvas, aby ustawić nadpisania dla danego widoku.
              </p>
            ) : (
              <>
                <p className="bs-feature-note">
                  Nadpisania dotyczą tylko widoku: {breakpoint === "tablet" ? "tablet" : "telefon"}. Pozostałe wartości dziedziczą ustawienia bazowe.
                </p>
                <fieldset className="bs-inspector-fields" disabled={readOnly}>
                  <ResponsiveNumber
                    label="Szerokość (%)"
                    value={responsiveValue.width_percent}
                    min={10}
                    max={100}
                    onChange={(value) => updateResponsive("width_percent", value)}
                  />
                  <ResponsiveNumber
                    label="Minimalna wysokość (px)"
                    value={responsiveValue.min_height}
                    min={0}
                    max={2000}
                    onChange={(value) => updateResponsive("min_height", value)}
                  />
                  {definition.container && (
                    <>
                      <ResponsiveSelect label="Układ" value={responsiveValue.layout} options={[["block", "Blokowy"], ["flex", "Flex"], ["grid", "Siatka"]]} onChange={(value) => updateResponsive("layout", value as ResponsiveLayout["layout"] | undefined)} />
                      <ResponsiveSelect label="Kierunek" value={responsiveValue.direction} options={[["column", "Kolumna"], ["row", "Wiersz"]]} onChange={(value) => updateResponsive("direction", value as ResponsiveLayout["direction"] | undefined)} />
                      <ResponsiveNumber label="Kolumny siatki" value={responsiveValue.columns} min={1} max={12} onChange={(value) => updateResponsive("columns", value)} />
                      <ResponsiveNumber label="Odstęp (px)" value={responsiveValue.gap} min={0} max={64} onChange={(value) => updateResponsive("gap", value)} />
                      <ResponsiveNumber label="Wypełnienie (px)" value={responsiveValue.padding} min={0} max={64} onChange={(value) => updateResponsive("padding", value)} />
                      <ResponsiveSelect label="Wyrównanie" value={responsiveValue.align} options={[["stretch", "Rozciągnij"], ["start", "Początek"], ["center", "Środek"], ["end", "Koniec"]]} onChange={(value) => updateResponsive("align", value as ResponsiveLayout["align"] | undefined)} />
                      <ResponsiveSelect label="Rozmieszczenie" value={responsiveValue.justify} options={[["start", "Początek"], ["center", "Środek"], ["end", "Koniec"], ["space_between", "Równe odstępy"]]} onChange={(value) => updateResponsive("justify", value as ResponsiveLayout["justify"] | undefined)} />
                    </>
                  )}
                </fieldset>
                <button
                  type="button"
                  disabled={readOnly || !node.responsive?.[breakpoint]}
                  onClick={() => {
                    const next = { ...node.responsive };
                    delete next[breakpoint];
                    onResponsiveChange(Object.keys(next).length ? next : undefined);
                  }}
                >
                  Wyczyść ustawienia dla {breakpoint === "tablet" ? "tabletu" : "telefonu"}
                </button>
              </>
            )}
          </div>
        </details>
      ) : (
        <fieldset className="bs-inspector-fields" disabled={readOnly}>
          {selectedProperties.map(([name, def]) => (
            <PropEditor
              key={name}
              name={name}
              def={def}
              value={node.props?.[name]}
              blueprint={blueprint}
              node={node}
              onChange={onChange}
              onChangeMany={onChangeMany}
            />
          ))}
        </fieldset>
      )}
    </div>
  );
}

function ResponsiveNumber({ label, value, min, max, onChange }: {
  label: string;
  value: number | undefined;
  min: number;
  max: number;
  onChange: (value: number | undefined) => void;
}) {
  const id = `responsive-${label.toLocaleLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return (
    <label htmlFor={id} className="bs-prop">
      <span>{label}</span>
      <input id={id} type="number" min={min} max={max} value={value ?? ""} onChange={(event) => onChange(event.target.value === "" ? undefined : Number(event.target.value))} />
    </label>
  );
}

function ResponsiveSelect({ label, value, options, onChange }: {
  label: string;
  value: string | undefined;
  options: [string, string][];
  onChange: (value: string | undefined) => void;
}) {
  const id = `responsive-${label.toLocaleLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return (
    <label htmlFor={id} className="bs-prop">
      <span>{label}</span>
      <select id={id} value={value ?? ""} onChange={(event) => onChange(event.target.value || undefined)}>
        <option value="">Dziedzicz bazowe</option>
        {options.map(([option, title]) => <option key={option} value={option}>{title}</option>)}
      </select>
    </label>
  );
}
