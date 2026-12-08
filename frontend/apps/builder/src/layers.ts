import { findParent, type ViewNode } from "@business-studio/renderer";

export interface LayerState {
  hiddenIds: string[];
  lockedIds: string[];
}

export const EMPTY_LAYER_STATE: LayerState = { hiddenIds: [], lockedIds: [] };

function layerKey(projectId: string, pageId: string): string {
  return `business-studio:layers:${encodeURIComponent(projectId)}:${encodeURIComponent(pageId)}`;
}

export function loadLayerState(
  projectId: string,
  pageId: string | null,
  storage?: Pick<Storage, "getItem">,
): LayerState {
  if (!pageId || !storage) return EMPTY_LAYER_STATE;
  try {
    const raw = storage.getItem(layerKey(projectId, pageId));
    if (!raw) return EMPTY_LAYER_STATE;
    const value: unknown = JSON.parse(raw);
    if (typeof value !== "object" || value === null) return EMPTY_LAYER_STATE;
    const record = value as { hiddenIds?: unknown; lockedIds?: unknown };
    return {
      hiddenIds: Array.isArray(record.hiddenIds) ? record.hiddenIds.filter((id): id is string => typeof id === "string") : [],
      lockedIds: Array.isArray(record.lockedIds) ? record.lockedIds.filter((id): id is string => typeof id === "string") : [],
    };
  } catch {
    return EMPTY_LAYER_STATE;
  }
}

export function saveLayerState(
  projectId: string,
  pageId: string | null,
  state: LayerState,
  storage?: Pick<Storage, "setItem">,
): void {
  if (!pageId || !storage) return;
  try {
    storage.setItem(layerKey(projectId, pageId), JSON.stringify({
      hiddenIds: [...new Set(state.hiddenIds)],
      lockedIds: [...new Set(state.lockedIds)],
    }));
  } catch {
    // Layer flags are an editor convenience; storage denial must not block editing.
  }
}

export function isLayerLocked(root: ViewNode, nodeId: string, lockedIds: ReadonlySet<string>): boolean {
  let currentId: string | null = nodeId;
  while (currentId) {
    if (lockedIds.has(currentId)) return true;
    currentId = findParent(root, currentId)?.parent.id ?? null;
  }
  return false;
}

export function omitHiddenLayers(root: ViewNode, hiddenIds: ReadonlySet<string>): ViewNode {
  return {
    ...root,
    children: (root.children ?? [])
      .filter((child) => !hiddenIds.has(child.id))
      .map((child) => omitHiddenLayers(child, hiddenIds)),
  };
}
