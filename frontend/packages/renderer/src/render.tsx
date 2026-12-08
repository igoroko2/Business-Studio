/**
 * Renderer — zamienia drzewo komponentów z Blueprintu na interfejs React.
 *
 * Ten sam Renderer działa w Canvas Buildera i w aplikacji klienta
 * (docs/ARCHITEKTURA.md, punkt 3). Różni je tylko `DataSource` i to,
 * czy węzły są klikalne (tryb edycji).
 */

import { Fragment, useState, type CSSProperties, type FormEvent, type ReactNode } from "react";

import type { Entity, EntityField, ViewNode } from "./blueprint";
import { aggregate, groupSum, type Aggregate, type DataSource } from "./data";

export interface RenderContext {
  data: DataSource;
  entities: Entity[];
  /** Tryb edycji: węzły można zaznaczać (Canvas). W aplikacji klienta wyłączony. */
  editing?: boolean;
  /** Runtime udostępnia interakcje i zapis; Canvas pozostaje podglądem projektu. */
  mode?: "builder" | "runtime";
  selectedId?: string;
  onSelect?: (id: string) => void;
  onSubmit?: (entity: string, values: Record<string, unknown>) => void | Promise<void>;
}

function prop<T>(node: ViewNode, name: string, fallback: T): T {
  const value = node.props?.[name];
  return (value === undefined ? fallback : value) as T;
}

function entityLabel(ctx: RenderContext, name: string): string {
  return ctx.entities.find((e) => e.name === name)?.label ?? name;
}

function fieldLabel(ctx: RenderContext, entityName: string, fieldName: string): string {
  const entity = ctx.entities.find((e) => e.name === entityName);
  return entity?.fields.find((f) => f.name === fieldName)?.label ?? fieldName;
}

function renderLeaf(node: ViewNode, ctx: RenderContext): ReactNode {
  switch (node.type) {
    case "text": {
      const variant = prop<string>(node, "variant", "body");
      const content = prop(node, "content", "");
      if (variant === "heading") return <h2>{content}</h2>;
      if (variant === "caption") return <small>{content}</small>;
      return <p>{content}</p>;
    }
    case "button":
      return <button type="button">{prop(node, "text", "Przycisk")}</button>;
    case "table":
      return <TableView node={node} ctx={ctx} />;
    case "form":
      return <FormView node={node} ctx={ctx} />;
    case "stat":
      return <StatView node={node} ctx={ctx} />;
    case "chart":
      return <ChartView node={node} ctx={ctx} />;
    default:
      return <div data-unknown={node.type}>Nieznany komponent: {node.type}</div>;
  }
}

function TableView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const entity = prop(node, "entity", "");
  const columns = prop<string[]>(node, "columns", []);
  const rows = ctx.data.list(entity);
  return (
    <table className="bs-table">
      <thead>
        <tr>
          {columns.map((col) => (
            <th key={col}>{fieldLabel(ctx, entity, col)}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={String(row.id)}>
            {columns.map((col) => (
              <td key={col}>{String(row[col] ?? "")}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function FormView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const entity = prop(node, "entity", "");
  const fields = prop<string[]>(node, "fields", []);
  const definition = ctx.entities.find((item) => item.name === entity);
  const [values, setValues] = useState<Record<string, unknown>>(() =>
    Object.fromEntries(
      fields.map((name) => {
        const field = definition?.fields.find((item) => item.name === name);
        return [name, field?.default ?? ""];
      }),
    ),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const runtime = ctx.mode === "runtime";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!runtime || !ctx.onSubmit) return;
    setSaving(true);
    setError(null);
    try {
      await ctx.onSubmit(entity, values);
      setValues(Object.fromEntries(fields.map((name) => [name, ""])));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="bs-form" onSubmit={submit}>
      {fields.map((name) => {
        const field = definition?.fields.find((item) => item.name === name);
        if (!field) return null;
        return (
          <label key={name} className="bs-field">
            <span>{field.label || fieldLabel(ctx, entity, name)}</span>
            <FieldInput
              field={field}
              value={values[name]}
              disabled={!runtime || saving}
              onChange={(value) => setValues((current) => ({ ...current, [name]: value }))}
            />
          </label>
        );
      })}
      {error && <p className="bs-error" role="alert">{error}</p>}
      {runtime && ctx.onSubmit && (
        <button type="submit" disabled={saving}>
          {saving ? "Zapisuję…" : prop(node, "submit_label", "Zapisz")}
        </button>
      )}
    </form>
  );
}

function FieldInput({
  field,
  value,
  disabled,
  onChange,
}: {
  field: EntityField;
  value: unknown;
  disabled: boolean;
  onChange: (value: unknown) => void;
}): ReactNode {
  if (field.type === "long_text") {
    return (
      <textarea
        name={field.name}
        required={field.required}
        maxLength={field.max_length ?? undefined}
        value={String(value ?? "")}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      />
    );
  }
  if (field.type === "enum") {
    return (
      <select
        name={field.name}
        required={field.required}
        value={String(value ?? "")}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">Wybierz…</option>
        {(field.options ?? []).map((option) => <option key={option} value={option}>{option}</option>)}
      </select>
    );
  }
  if (field.type === "boolean") {
    return (
      <input
        name={field.name}
        type="checkbox"
        checked={Boolean(value)}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
    );
  }
  const type =
    field.type === "integer" || field.type === "decimal" || field.type === "relation"
      ? "number"
      : field.type === "date"
        ? "date"
        : field.type === "datetime"
          ? "datetime-local"
          : field.type === "email"
            ? "email"
            : field.type === "phone"
              ? "tel"
              : "text";
  return (
    <input
      name={field.name}
      type={type}
      step={field.type === "decimal" ? "any" : undefined}
      required={field.required}
      maxLength={field.max_length ?? undefined}
      min={field.min ?? undefined}
      max={field.max ?? undefined}
      pattern={field.pattern ?? undefined}
      value={String(value ?? "")}
      disabled={disabled}
      onChange={(event) => {
        const input = event.target.value;
        if (input === "") onChange("");
        else if (field.type === "integer" || field.type === "relation") onChange(Number(input));
        else onChange(input);
      }}
    />
  );
}

function StatView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const entity = prop(node, "entity", "");
  const kind = prop<Aggregate>(node, "aggregate", "count");
  const valueField = prop<string | undefined>(node, "value_field", undefined);
  const value = aggregate(ctx.data.list(entity), kind, valueField);
  return (
    <div className="bs-stat">
      <div className="bs-stat-value">{Number.isInteger(value) ? value : value.toFixed(2)}</div>
      <div className="bs-stat-label">{prop(node, "label", entityLabel(ctx, entity))}</div>
    </div>
  );
}

function ChartView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const entity = prop(node, "entity", "");
  const groupBy = prop(node, "group_by", "");
  const valueField = prop<string | undefined>(node, "value_field", undefined);
  const groups = groupBy ? groupSum(ctx.data.list(entity), groupBy, valueField) : [];
  const max = Math.max(1, ...groups.map((g) => g.value));
  return (
    <div className="bs-chart" role="img" aria-label={`Wykres: ${prop(node, "kind", "bar")}`}>
      {groups.map((g) => (
        <div key={g.key} className="bs-chart-row">
          <span className="bs-chart-key">{g.key}</span>
          <span className="bs-chart-bar" style={{ width: `${(g.value / max) * 100}%` }} />
          <span className="bs-chart-value">{g.value}</span>
        </div>
      ))}
    </div>
  );
}

function containerStyle(node: ViewNode): CSSProperties {
  if (node.type !== "container") return {};
  return {
    display: "flex",
    flexDirection: prop<string>(node, "direction", "column") === "row" ? "row" : "column",
    gap: prop(node, "gap", 16),
  };
}

/** Renderuje pojedynczy węzeł i jego poddrzewo. */
export function RenderNode({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const isContainer = node.type === "page" || node.type === "container" || node.type === "card";
  const inner = isContainer ? (
    <Fragment>
      {node.type === "page" && <h1>{prop(node, "title", "")}</h1>}
      {node.type === "card" && prop(node, "title", "") ? <h3>{prop(node, "title", "")}</h3> : null}
      <div style={containerStyle(node)}>
        {(node.children ?? []).map((child) => (
          <RenderNode key={child.id} node={child} ctx={ctx} />
        ))}
      </div>
    </Fragment>
  ) : (
    renderLeaf(node, ctx)
  );

  if (!ctx.editing) {
    return <div className={`bs-node bs-${node.type}`}>{inner}</div>;
  }

  const selected = ctx.selectedId === node.id;
  return (
    <div
      className={`bs-node bs-${node.type}${selected ? " bs-selected" : ""}`}
      data-node-id={node.id}
      onClick={(e) => {
        e.stopPropagation();
        ctx.onSelect?.(node.id);
      }}
      style={{
        outline: selected ? "2px solid #2563eb" : "1px dashed #cbd5e1",
        padding: 8,
        borderRadius: 6,
      }}
    >
      {inner}
    </div>
  );
}

/** Renderuje całą stronę (korzeń drzewa). */
export function RenderView({ root, ctx }: { root: ViewNode; ctx: RenderContext }): ReactNode {
  return <RenderNode node={root} ctx={ctx} />;
}
