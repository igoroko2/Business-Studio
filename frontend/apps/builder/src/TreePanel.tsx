/** Drzewo komponentów strony — nawigacja i zmiana kolejności. */

import type { ComponentRegistry } from "@business-studio/components";
import type { ViewNode } from "@business-studio/renderer";

interface Props {
  registry: ComponentRegistry;
  root: ViewNode;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onMove: (id: string, delta: -1 | 1) => void;
}

function TreeItem({
  node,
  depth,
  registry,
  selectedId,
  onSelect,
  onMove,
  isRoot,
}: Props & { node: ViewNode; depth: number; isRoot: boolean }) {
  const label = registry.get(node.type)?.label ?? node.type;
  const selected = selectedId === node.id;
  return (
    <li>
      <div className={`bs-tree-row${selected ? " bs-selected" : ""}`} style={{ paddingLeft: depth * 12 }}>
        <button type="button" className="bs-tree-label" onClick={() => onSelect(node.id)}>
          {label} <code>{node.id}</code>
        </button>
        {!isRoot && (
          <span className="bs-tree-actions">
            <button type="button" aria-label="W górę" onClick={() => onMove(node.id, -1)}>
              ↑
            </button>
            <button type="button" aria-label="W dół" onClick={() => onMove(node.id, 1)}>
              ↓
            </button>
          </span>
        )}
      </div>
      {node.children && node.children.length > 0 && (
        <ul>
          {node.children.map((child) => (
            <TreeItem
              key={child.id}
              node={child}
              depth={depth + 1}
              isRoot={false}
              registry={registry}
              root={node}
              selectedId={selectedId}
              onSelect={onSelect}
              onMove={onMove}
            />
          ))}
        </ul>
      )}
    </li>
  );
}

export function TreePanel(props: Props) {
  return (
    <ul className="bs-tree">
      <TreeItem {...props} node={props.root} depth={0} isRoot />
    </ul>
  );
}
