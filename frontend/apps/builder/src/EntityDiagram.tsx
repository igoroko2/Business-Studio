import type { Entity } from "@business-studio/renderer";

export interface DiagramNode {
  entity: Entity;
  x: number;
  y: number;
  width: number;
  height: number;
  column: number;
}

export function layoutEntities(entities: Entity[]): { nodes: DiagramNode[]; width: number; height: number } {
  const width = 520;
  const columnWidth = 250;
  const rowHeight = 142;
  const nodes = entities.map((entity, index): DiagramNode => {
    const column = index % 2;
    const visibleFields = Math.min(entity.fields.length, 3) + (entity.fields.length > 3 ? 1 : 0);
    return {
      entity,
      column,
      x: 8 + column * columnWidth,
      y: 8 + Math.floor(index / 2) * rowHeight,
      width: 230,
      height: 54 + visibleFields * 16,
    };
  });
  return { nodes, width, height: Math.max(108, Math.ceil(entities.length / 2) * rowHeight + 8) };
}

function shorten(value: string, length = 28): string {
  return value.length > length ? `${value.slice(0, length - 1)}…` : value;
}

export function EntityDiagram({ entities, onSelect }: { entities: Entity[]; onSelect: (entityName: string) => void }) {
  const layout = layoutEntities(entities);
  const byName = new Map(layout.nodes.map((node) => [node.entity.name, node]));
  const relations = layout.nodes.flatMap((source) => source.entity.fields.flatMap((field) => {
    if (field.type !== "relation" || !field.target) return [];
    const target = byName.get(field.target);
    if (!target) return [];
    const forward = target.x >= source.x;
    const sx = forward ? source.x + source.width : source.x;
    const tx = forward ? target.x : target.x + target.width;
    const sy = source.y + 44;
    const ty = target.y + 44;
    const middle = (sx + tx) / 2;
    return [{ key: `${source.entity.name}.${field.name}`, source, target, field, sx, sy, tx, ty, middle }];
  }));

  if (!entities.length) return <p className="bs-empty">Dodaj encje, aby zobaczyć relacje.</p>;
  return (
    <figure className="bs-erd">
      <figcaption>Relacje encji — strzałka prowadzi do encji wskazanej w polu relacji.</figcaption>
      <div className="bs-erd-scroll">
        <svg
          className="bs-erd-diagram"
          viewBox={`0 0 ${layout.width} ${layout.height}`}
          role="img"
          aria-label={`Diagram modelu danych: ${entities.length} encji, ${relations.length} relacji`}
          style={{ minHeight: `${Math.min(layout.height, 460)}px` }}
        >
          <defs>
            <marker id="bs-erd-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" className="bs-erd-arrow" />
            </marker>
          </defs>
          {relations.map((relation) => (
            <g key={relation.key}>
              <path
                d={`M ${relation.sx} ${relation.sy} C ${relation.middle} ${relation.sy}, ${relation.middle} ${relation.ty}, ${relation.tx} ${relation.ty}`}
                className="bs-erd-edge"
                markerEnd="url(#bs-erd-arrow)"
              />
              <title>{`${relation.source.entity.label}.${relation.field.label} → ${relation.target.entity.label}`}</title>
            </g>
          ))}
          {layout.nodes.map((node) => (
            <g
              key={node.entity.name}
              className="bs-erd-entity"
              role="button"
              tabIndex={0}
              aria-label={`Wybierz encję ${node.entity.label}`}
              onClick={() => onSelect(node.entity.name)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelect(node.entity.name);
                }
              }}
            >
              <rect x={node.x} y={node.y} width={node.width} height={node.height} rx="8" />
              <text x={node.x + 12} y={node.y + 22} className="bs-erd-title">{shorten(node.entity.label)}</text>
              <text x={node.x + 12} y={node.y + 39} className="bs-erd-name">{shorten(node.entity.name)}</text>
              {node.entity.fields.slice(0, 3).map((field, index) => (
                <text key={field.name} x={node.x + 12} y={node.y + 57 + index * 16} className="bs-erd-field">
                  {`${field.type === "relation" ? "↗ " : "· "}${shorten(field.label, 25)}`}
                </text>
              ))}
              {node.entity.fields.length > 3 && (
                <text x={node.x + 12} y={node.y + 57 + 3 * 16} className="bs-erd-field">{`+ ${node.entity.fields.length - 3} pól`}</text>
              )}
            </g>
          ))}
        </svg>
      </div>
      {relations.length > 0 && (
        <ul className="bs-erd-relation-list" aria-label="Lista relacji">
          {relations.map(({ key, source, target, field }) => (
            <li key={key}>
              <button type="button" onClick={() => onSelect(source.entity.name)}>{source.entity.label}.{field.label}</button>
              <span aria-hidden="true">→</span>
              <button type="button" onClick={() => onSelect(target.entity.name)}>{target.entity.label}</button>
              <small>{field.required ? "wymagana" : "opcjonalna"}</small>
            </li>
          ))}
        </ul>
      )}
    </figure>
  );
}
