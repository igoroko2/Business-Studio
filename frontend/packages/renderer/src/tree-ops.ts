/**
 * Czyste operacje na drzewie widoku.
 *
 * Każda funkcja zwraca NOWE drzewo i nie zmienia wejścia — dzięki temu
 * stan Buildera można cofać (historia to po prostu lista poprzednich drzew).
 */

import type { ResponsiveSettings, ViewNode } from "./blueprint";

export function findNode(root: ViewNode, id: string): ViewNode | undefined {
  if (root.id === id) return root;
  for (const child of root.children ?? []) {
    const found = findNode(child, id);
    if (found) return found;
  }
  return undefined;
}

/** Zwraca rodzica węzła i pozycję węzła wśród jego dzieci. */
export function findParent(
  root: ViewNode,
  id: string,
): { parent: ViewNode; index: number } | undefined {
  const children = root.children ?? [];
  const index = children.findIndex((c) => c.id === id);
  if (index >= 0) return { parent: root, index };
  for (const child of children) {
    const found = findParent(child, id);
    if (found) return found;
  }
  return undefined;
}

export function collectIds(root: ViewNode, into: Set<string> = new Set()): Set<string> {
  into.add(root.id);
  for (const child of root.children ?? []) collectIds(child, into);
  return into;
}

/** Nowy identyfikator węzła, unikalny w obrębie drzewa (np. "table_3"). */
export function nextId(root: ViewNode, type: string): string {
  const ids = collectIds(root);
  const prefix = type.replace(/[^a-z0-9]/gi, "").toLowerCase() || "node";
  let n = 1;
  while (ids.has(`${prefix}_${n}`)) n += 1;
  return `${prefix}_${n}`;
}

function mapNode(root: ViewNode, id: string, fn: (node: ViewNode) => ViewNode): ViewNode {
  if (root.id === id) return fn(root);
  if (!root.children) return root;
  let changed = false;
  const children = root.children.map((child) => {
    const next = mapNode(child, id, fn);
    if (next !== child) changed = true;
    return next;
  });
  return changed ? { ...root, children } : root;
}

/** Wstawia węzeł jako dziecko `parentId`, na pozycji `index` (domyślnie na końcu). */
export function insertNode(
  root: ViewNode,
  parentId: string,
  node: ViewNode,
  index?: number,
): ViewNode {
  return mapNode(root, parentId, (parent) => {
    const children = [...(parent.children ?? [])];
    const at = index === undefined ? children.length : Math.max(0, Math.min(index, children.length));
    children.splice(at, 0, node);
    return { ...parent, children };
  });
}

/** Usuwa węzeł wraz z dziećmi. Korzenia nie da się usunąć. */
export function removeNode(root: ViewNode, id: string): ViewNode {
  if (root.id === id) return root;
  const location = findParent(root, id);
  if (!location) return root;
  return mapNode(root, location.parent.id, (parent) => ({
    ...parent,
    children: (parent.children ?? []).filter((c) => c.id !== id),
  }));
}

/** Ustawia właściwość. Wartość `undefined` usuwa ją z węzła. */
export function setProp(root: ViewNode, id: string, name: string, value: unknown): ViewNode {
  return mapNode(root, id, (node) => {
    const props = { ...(node.props ?? {}) };
    if (value === undefined) delete props[name];
    else props[name] = value;
    return { ...node, props };
  });
}

/** Replaces device-specific layout overrides without changing desktop props. */
export function setResponsive(root: ViewNode, id: string, responsive: ResponsiveSettings | undefined): ViewNode {
  return mapNode(root, id, (node) => {
    if (responsive && Object.keys(responsive).length > 0) return { ...node, responsive };
    const { responsive: _removed, ...rest } = node;
    return rest;
  });
}

/** Przesuwa węzeł o jedno miejsce w górę (-1) lub w dół (+1) wśród rodzeństwa. */
export function moveSibling(root: ViewNode, id: string, delta: -1 | 1): ViewNode {
  const location = findParent(root, id);
  if (!location) return root;
  const target = location.index + delta;
  const siblings = location.parent.children ?? [];
  if (target < 0 || target >= siblings.length) return root;
  return mapNode(root, location.parent.id, (parent) => {
    const children = [...(parent.children ?? [])];
    const [moved] = children.splice(location.index, 1);
    if (moved) children.splice(target, 0, moved);
    return { ...parent, children };
  });
}

/** Czy `ancestorId` leży na drodze od korzenia do `id` (lub jest nim). */
export function isAncestor(root: ViewNode, ancestorId: string, id: string): boolean {
  const ancestor = findNode(root, ancestorId);
  return ancestor ? findNode(ancestor, id) !== undefined : false;
}

/**
 * Przenosi węzeł do innego rodzica. Odmawia przeniesienia węzła do jego
 * własnego potomka — powstałaby pętla i węzeł zniknąłby z drzewa.
 */
export function moveNode(
  root: ViewNode,
  id: string,
  newParentId: string,
  index?: number,
): ViewNode {
  if (id === root.id || isAncestor(root, id, newParentId)) return root;
  const node = findNode(root, id);
  if (!node || !findNode(root, newParentId)) return root;
  return insertNode(removeNode(root, id), newParentId, node, index);
}
