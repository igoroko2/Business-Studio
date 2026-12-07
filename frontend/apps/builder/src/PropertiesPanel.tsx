/**
 * Panel właściwości — generowany automatycznie ze schematu komponentu
 * w rejestrze (docs/ARCHITEKTURA.md, punkt 4). Dodanie komponentu do katalogu
 * nie wymaga pisania tu nic nowego.
 */

import type { ComponentRegistry, PropDefinition } from "@business-studio/components";
import type { Blueprint, ViewNode } from "@business-studio/renderer";

interface Props {
  registry: ComponentRegistry;
  blueprint: Blueprint;
  node: ViewNode | null;
  onChange: (name: string, value: unknown) => void;
}

/** Pola, których wartością jest nazwa encji / pola — listy zależne od modelu danych. */
function entityOptions(blueprint: Blueprint): string[] {
  return blueprint.entities.map((e) => e.name);
}

function fieldOptions(blueprint: Blueprint, entityName: unknown): string[] {
  const entity = blueprint.entities.find((e) => e.name === entityName);
  return entity ? entity.fields.map((f) => f.name) : [];
}

function PropEditor({
  name,
  def,
  value,
  blueprint,
  node,
  onChange,
}: {
  name: string;
  def: PropDefinition;
  value: unknown;
  blueprint: Blueprint;
  node: ViewNode;
  onChange: (name: string, value: unknown) => void;
}) {
  const id = `prop-${name}`;

  switch (def.type) {
    case "boolean":
      return (
        <label htmlFor={id} className="bs-prop">
          <span>{def.label}</span>
          <input
            id={id}
            type="checkbox"
            checked={Boolean(value)}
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
            value={value === undefined ? "" : String(value)}
            onChange={(e) => onChange(name, e.target.value === "" ? undefined : Number(e.target.value))}
          />
        </label>
      );

    case "enum":
    case "entity":
    case "field": {
      const options =
        def.type === "enum"
          ? [...(def.options ?? [])]
          : def.type === "entity"
            ? entityOptions(blueprint)
            : fieldOptions(blueprint, node.props?.entity);
      return (
        <label htmlFor={id} className="bs-prop">
          <span>{def.label}</span>
          <select id={id} value={String(value ?? "")} onChange={(e) => onChange(name, e.target.value)}>
            <option value="">—</option>
            {options.map((opt) => (
              <option key={opt} value={opt}>
                {opt}
              </option>
            ))}
          </select>
        </label>
      );
    }

    case "field_list": {
      const options = fieldOptions(blueprint, node.props?.entity);
      const selected = Array.isArray(value) ? (value as string[]) : [];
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
            <label key={field} className="bs-checkbox">
              <input
                type="checkbox"
                checked={selected.includes(field)}
                onChange={() => toggle(field)}
              />
              {field}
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
            value={String(value ?? "")}
            onChange={(e) => onChange(name, e.target.value)}
          />
        </label>
      );
  }
}

export function PropertiesPanel({ registry, blueprint, node, onChange }: Props) {
  if (!node) {
    return <p className="bs-empty">Zaznacz komponent, aby zobaczyć jego właściwości.</p>;
  }
  const definition = registry.get(node.type);
  if (!definition) {
    return <p className="bs-empty">Nieznany komponent: {node.type}</p>;
  }
  const entries = Object.entries(definition.props);
  return (
    <div className="bs-properties">
      <header>
        <strong>{definition.label}</strong>
        <code>{node.id}</code>
      </header>
      {entries.length === 0 && <small>Ten komponent nie ma właściwości.</small>}
      {entries.map(([name, def]) => (
        <PropEditor
          key={name}
          name={name}
          def={def}
          value={node.props?.[name]}
          blueprint={blueprint}
          node={node}
          onChange={onChange}
        />
      ))}
    </div>
  );
}
