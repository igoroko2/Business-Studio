/** Drzewo warstw z zaznaczaniem i bezpiecznym porządkowaniem hierarchii. */

import { useState } from "react";
import type { ComponentRegistry } from "@business-studio/components";
import { findNode, findParent, isAncestor, type ViewNode } from "@business-studio/renderer";
import type { LayerState } from "./layers";

interface Props {
  registry: ComponentRegistry;
  root: ViewNode;
  selectedId: string | null;
  selectedIds: string[];
  onSelect: (id: string, additive?: boolean) => void;
  onMove: (id: string, delta: -1 | 1) => void;
  onReparent: (id: string, parentId: string, index?: number) => void;
  layerState: LayerState;
  isLocked: (id: string) => boolean;
  onToggleHidden: (id: string) => void;
  onToggleLocked: (id: string) => void;
}

interface TreeItemProps extends Props {
  node: ViewNode;
  depth: number;
  isRoot: boolean;
  collapsedIds: Set<string>;
  onToggle: (id: string) => void;
}

function nodeDisplayName(node: ViewNode): string | null {
  const value = [node.props?.title, node.props?.label, node.props?.text, node.props?.content]
    .find((item) => typeof item === "string" && item.trim());
  return typeof value === "string" ? value.trim() : null;
}

function TreeItem({
  root,
  node,
  depth,
  registry,
  selectedId,
  selectedIds,
  onSelect,
  onMove,
  onReparent,
  layerState,
  isLocked,
  onToggleHidden,
  onToggleLocked,
  isRoot,
  collapsedIds,
  onToggle,
}: TreeItemProps) {
  const definition = registry.get(node.type);
  const label = definition?.label ?? node.type;
  const displayName = nodeDisplayName(node);
  const selected = selectedIds.includes(node.id) || selectedId === node.id;
  const hidden = layerState.hiddenIds.includes(node.id);
  const locked = isLocked(node.id);
  const children = node.children ?? [];
  const collapsed = collapsedIds.has(node.id);
  const location = isRoot ? undefined : findParent(root, node.id);
  const previous = location && location.index > 0 ? location.parent.children?.[location.index - 1] : undefined;
  const canIndent = Boolean(previous && registry.get(previous.type)?.container);
  const parentLocation = location && findParent(root, location.parent.id);
  const canOutdent = Boolean(location && parentLocation);
  const canAcceptNode = (event: React.DragEvent<HTMLDivElement>) =>
    Array.from(event.dataTransfer.types).includes("application/x-business-studio-node") &&
    Boolean(definition?.container) && !locked;

  return (
    <li>
      <div
        className={`bs-tree-row${selected ? " bs-selected" : ""}${hidden ? " bs-layer-hidden" : ""}${locked ? " bs-layer-locked" : ""}`}
        style={{ "--tree-depth": depth } as React.CSSProperties}
        onDragOver={(event) => {
          if (!canAcceptNode(event)) return;
          event.preventDefault();
          event.stopPropagation();
          event.dataTransfer.dropEffect = "move";
          event.currentTarget.classList.add("bs-drop-target");
        }}
        onDragLeave={(event) => event.currentTarget.classList.remove("bs-drop-target")}
        onDrop={(event) => {
          if (!canAcceptNode(event)) return;
          const movingId = event.dataTransfer.getData("application/x-business-studio-node");
          if (!movingId || isAncestor(root, movingId, node.id) || !findNode(root, movingId) || isLocked(movingId)) return;
          event.preventDefault();
          event.stopPropagation();
          event.currentTarget.classList.remove("bs-drop-target");
          onReparent(movingId, node.id);
        }}
      >
        {children.length > 0 ? (
          <button
            type="button"
            className="bs-tree-toggle"
            aria-label={`${collapsed ? "Rozwiń" : "Zwiń"}: ${displayName ?? label}`}
            aria-expanded={!collapsed}
            onClick={() => onToggle(node.id)}
          >
            {collapsed ? "▸" : "▾"}
          </button>
        ) : <span className="bs-tree-toggle-spacer" />}
        <button
          type="button"
          className="bs-tree-label"
          aria-pressed={selected}
          draggable={!isRoot && !locked}
          onDragStart={(event) => {
            if (isRoot) return;
            event.dataTransfer.effectAllowed = "move";
            event.dataTransfer.setData("application/x-business-studio-node", node.id);
          }}
          onClick={(event) => onSelect(node.id, event.shiftKey)}
          title={displayName ? `${label}: ${displayName}` : label}
        >
          <span>{label}</span>
          {displayName && <span className="bs-tree-display-name">{displayName}</span>}
          <code>{node.id}</code>
        </button>
        {!isRoot && (
          <span className="bs-tree-actions">
            <button
              type="button"
              aria-label={`${hidden ? "Pokaż" : "Ukryj"} ${displayName ?? label} na Canvas`}
              aria-pressed={hidden}
              onClick={() => onToggleHidden(node.id)}
            >{hidden ? "◉" : "○"}</button>
            <button
              type="button"
              aria-label={`${layerState.lockedIds.includes(node.id) ? "Odblokuj" : "Zablokuj"} ${displayName ?? label}`}
              aria-pressed={layerState.lockedIds.includes(node.id)}
              onClick={() => onToggleLocked(node.id)}
            >{layerState.lockedIds.includes(node.id) ? "🔒" : "🔓"}</button>
            <button
              type="button"
              aria-label={`Przesuń ${displayName ?? label} w górę`}
              disabled={locked || !location || location.index === 0}
              onClick={() => onMove(node.id, -1)}
            >↑</button>
            <button
              type="button"
              aria-label={`Przesuń ${displayName ?? label} w dół`}
              disabled={locked || !location || location.index >= (location.parent.children?.length ?? 1) - 1}
              onClick={() => onMove(node.id, 1)}
            >↓</button>
            <button
              type="button"
              aria-label={`Zagnieźdź ${displayName ?? label} w poprzednim kontenerze`}
              disabled={locked || !canIndent || !previous || Boolean(previous && isLocked(previous.id))}
              onClick={() => previous && onReparent(node.id, previous.id)}
            >→</button>
            <button
              type="button"
              aria-label={`Przenieś ${displayName ?? label} poziom wyżej`}
              disabled={locked || !canOutdent || !location || !parentLocation || Boolean(parentLocation && isLocked(parentLocation.parent.id))}
              onClick={() => location && parentLocation && onReparent(node.id, parentLocation.parent.id, parentLocation.index + 1)}
            >←</button>
          </span>
        )}
      </div>
      {children.length > 0 && !collapsed && (
        <ul>
          {children.map((child) => (
            <TreeItem
              key={child.id}
              {...{ root, registry, selectedId, selectedIds, onSelect, onMove, onReparent, layerState, isLocked, onToggleHidden, onToggleLocked, collapsedIds, onToggle }}
              node={child}
              depth={depth + 1}
              isRoot={false}
            />
          ))}
        </ul>
      )}
    </li>
  );
}

export function TreePanel(props: Props) {
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(() => new Set());
  function toggle(id: string) {
    setCollapsedIds((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }
  return (
    <ul className="bs-tree" aria-label="Warstwy strony">
      <TreeItem {...props} node={props.root} depth={0} isRoot collapsedIds={collapsedIds} onToggle={toggle} />
    </ul>
  );
}
