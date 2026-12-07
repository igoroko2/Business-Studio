/**
 * Renderer — zamienia drzewo komponentów z Blueprintu na interfejs React.
 *
 * Ten sam Renderer działa w Canvas Buildera i w aplikacji klienta
 * (docs/ARCHITEKTURA.md, punkt 3). Różni je tylko `DataSource` i to,
 * czy węzły są klikalne (tryb edycji).
 */

import { Fragment, type CSSProperties, type ReactNode } from "react";

import type { Entity, ViewNode } from "./blueprint";
import { aggregate, groupSum, type Aggregate, type DataSource } from "./data";

export interface RenderContext {
  data: DataSource;
  entities: Entity[];
  /** Tryb edycji: węzły można zaznaczać (Canvas). W aplikacji klienta wyłączony. */
  editing?: boolean;
  selectedId?: string;
  onSelect?: (id: string) => void;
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
  return (
    <form className="bs-form" onSubmit={(e) => e.preventDefault()}>
      {fields.map((field) => (
        <label key={field} className="bs-field">
          <span>{fieldLabel(ctx, entity, field)}</span>
          <input name={field} readOnly={!ctx.editing} />
        </label>
      ))}
      <button type="submit">{prop(node, "submit_label", "Zapisz")}</button>
    </form>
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
