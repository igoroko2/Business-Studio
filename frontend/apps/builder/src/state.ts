/**
 * Stan Buildera — czysty reducer z historią cofania.
 *
 * Cała logika edycji jest tutaj, poza komponentami React, żeby dała się
 * testować bez przeglądarki. Komponenty tylko wysyłają akcje.
 */

import type { ComponentRegistry } from "@business-studio/components";
import {
  findNode,
  findParent,
  insertNode,
  moveNode,
  moveSibling,
  nextId,
  removeNode,
  setProp,
  type Blueprint,
  type Page,
  type ViewNode,
} from "@business-studio/renderer";

const HISTORY_LIMIT = 100;

export interface BuilderState {
  blueprint: Blueprint;
  pageId: string | null;
  selectedId: string | null;
  past: Blueprint[];
  future: Blueprint[];
  /** Czy są zmiany niezapisane od ostatniego zapisu. */
  dirty: boolean;
}

export type BuilderAction =
  | { type: "load"; blueprint: Blueprint }
  | { type: "selectPage"; pageId: string }
  | { type: "select"; nodeId: string | null }
  | { type: "addPage"; title: string }
  | { type: "removePage"; pageId: string }
  | { type: "setEntities"; entities: Blueprint["entities"] }
  | { type: "setWorkflows"; workflows: NonNullable<Blueprint["workflows"]> }
  | { type: "addComponent"; componentType: string; parentId?: string }
  | { type: "removeSelected" }
  | { type: "setProp"; nodeId: string; name: string; value: unknown }
  | { type: "moveSibling"; nodeId: string; delta: -1 | 1 }
  | { type: "moveNode"; nodeId: string; parentId: string; index?: number }
  | { type: "rename"; name: string }
  | { type: "undo" }
  | { type: "redo" }
  | { type: "markSaved" };

export function initialState(blueprint: Blueprint): BuilderState {
  return {
    blueprint,
    pageId: blueprint.pages[0]?.id ?? null,
    selectedId: null,
    past: [],
    future: [],
    dirty: false,
  };
}

export function currentPage(state: BuilderState): Page | undefined {
  return state.blueprint.pages.find((p) => p.id === state.pageId);
}

/** Zastępuje Blueprint, zapamiętując poprzedni w historii. */
function commit(state: BuilderState, blueprint: Blueprint, patch: Partial<BuilderState> = {}) {
  if (blueprint === state.blueprint) return { ...state, ...patch };
  const past = [...state.past, state.blueprint].slice(-HISTORY_LIMIT);
  return { ...state, ...patch, blueprint, past, future: [], dirty: true };
}

function updatePageRoot(
  state: BuilderState,
  fn: (root: ViewNode) => ViewNode,
  patch: Partial<BuilderState> = {},
): BuilderState {
  const page = currentPage(state);
  if (!page) return state;
  const root = fn(page.root);
  if (root === page.root) return { ...state, ...patch };
  const pages = state.blueprint.pages.map((p) => (p.id === page.id ? { ...p, root } : p));
  return commit(state, { ...state.blueprint, pages }, patch);
}

function rewriteNodeReferences(
  node: ViewNode,
  entityRenames: Map<string, string>,
  fieldRenames: Map<string, Map<string, string>>,
): ViewNode {
  const props = { ...(node.props ?? {}) };
  const oldEntity = typeof props.entity === "string" ? props.entity : null;
  if (oldEntity && entityRenames.has(oldEntity)) props.entity = entityRenames.get(oldEntity);
  const names = oldEntity ? fieldRenames.get(oldEntity) : undefined;
  if (names) {
    for (const key of ["field", "value_field", "group_by"]) {
      const value = props[key];
      if (typeof value === "string" && names.has(value)) props[key] = names.get(value);
    }
    for (const key of ["fields", "columns"]) {
      const value = props[key];
      if (Array.isArray(value)) {
        props[key] = value.map((field) =>
          typeof field === "string" ? names.get(field) ?? field : field,
        );
      }
    }
  }
  const children = node.children?.map((child) =>
    rewriteNodeReferences(child, entityRenames, fieldRenames),
  );
  return { ...node, props, ...(children ? { children } : {}) };
}

function reconcileModelReferences(
  blueprint: Blueprint,
  entities: Blueprint["entities"],
): Blueprint {
  if (blueprint.entities.length !== entities.length) return { ...blueprint, entities };
  const entityRenames = new Map<string, string>();
  const fieldRenames = new Map<string, Map<string, string>>();
  blueprint.entities.forEach((previous, index) => {
    const updated = entities[index];
    if (!updated) return;
    if (previous.name !== updated.name) entityRenames.set(previous.name, updated.name);
    if (previous.fields.length === updated.fields.length) {
      const renamed = new Map<string, string>();
      previous.fields.forEach((field, fieldIndex) => {
        const next = updated.fields[fieldIndex];
        if (next && field.name !== next.name) renamed.set(field.name, next.name);
      });
      if (renamed.size) fieldRenames.set(previous.name, renamed);
    }
  });

  const reconciledEntities = entities.map((entity, entityIndex) => {
    const previous = blueprint.entities[entityIndex];
    const names = previous ? fieldRenames.get(previous.name) : undefined;
    const displayField = entity.display_field;
    return {
      ...entity,
      display_field: displayField && names?.has(displayField) ? names.get(displayField) : displayField,
      fields: entity.fields.map((field) => ({
        ...field,
        target: field.target ? entityRenames.get(field.target) ?? field.target : field.target,
      })),
    };
  });
  const roles = entityRenames.size
    ? blueprint.roles.map((role) => ({
        ...role,
        permissions: role.permissions?.map((permission) => ({
          ...permission,
          entity: entityRenames.get(permission.entity) ?? permission.entity,
        })),
      }))
    : blueprint.roles;
  const pages = fieldRenames.size || entityRenames.size
    ? blueprint.pages.map((page) => ({
        ...page,
        root: rewriteNodeReferences(page.root, entityRenames, fieldRenames),
      }))
    : blueprint.pages;
  return { ...blueprint, entities: reconciledEntities, roles, pages };
}

/** Identyfikator strony z tytułu: małe litery, bez polskich znaków, bezpieczny dla backendu. */
export function slugify(title: string): string {
  const map: Record<string, string> = {
    ą: "a", ć: "c", ę: "e", ł: "l", ń: "n", ó: "o", ś: "s", ź: "z", ż: "z",
  };
  const slug = title
    .toLowerCase()
    .replace(/[ąćęłńóśźż]/g, (c) => map[c] ?? c)
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  return /^[a-z]/.test(slug) ? slug.slice(0, 60) : `strona_${slug}`.slice(0, 60);
}

function uniquePageId(blueprint: Blueprint, base: string): string {
  const ids = new Set(blueprint.pages.map((p) => p.id));
  if (!ids.has(base)) return base;
  let n = 2;
  while (ids.has(`${base}_${n}`)) n += 1;
  return `${base}_${n}`;
}

/**
 * Rodzic dla nowego komponentu: zaznaczony kontener, rodzic zaznaczonego liścia,
 * a w braku zaznaczenia — korzeń strony.
 */
function targetParent(registry: ComponentRegistry, root: ViewNode, selectedId: string | null) {
  if (!selectedId) return root.id;
  const selected = findNode(root, selectedId);
  if (!selected) return root.id;
  if (registry.get(selected.type)?.container) return selected.id;
  return findParent(root, selectedId)?.parent.id ?? root.id;
}

export function createReducer(registry: ComponentRegistry) {
  return function reducer(state: BuilderState, action: BuilderAction): BuilderState {
    switch (action.type) {
      case "load":
        return initialState(action.blueprint);

      case "selectPage":
        return { ...state, pageId: action.pageId, selectedId: null };

      case "select":
        return { ...state, selectedId: action.nodeId };

      case "rename":
        return commit(state, {
          ...state.blueprint,
          meta: { ...state.blueprint.meta, name: action.name },
        });

      case "setEntities":
        return commit(state, reconcileModelReferences(state.blueprint, action.entities));

      case "setWorkflows":
        return commit(state, { ...state.blueprint, workflows: action.workflows });

      case "addPage": {
        const id = uniquePageId(state.blueprint, slugify(action.title || "strona"));
        const page: Page = {
          id,
          title: action.title || "Nowa strona",
          path: state.blueprint.pages.length === 0 ? "/" : `/${id.replace(/_/g, "-")}`,
          in_menu: true,
          root: {
            id: "root",
            type: "page",
            component_version: 1,
            props: { title: action.title },
            children: [],
          },
        };
        return commit(
          state,
          { ...state.blueprint, pages: [...state.blueprint.pages, page] },
          { pageId: id, selectedId: null },
        );
      }

      case "removePage": {
        const pages = state.blueprint.pages.filter((p) => p.id !== action.pageId);
        const pageId = state.pageId === action.pageId ? (pages[0]?.id ?? null) : state.pageId;
        return commit(state, { ...state.blueprint, pages }, { pageId, selectedId: null });
      }

      case "addComponent": {
        if (!registry.has(action.componentType)) return state;
        const page = currentPage(state);
        if (!page) return state;
        const parentId = action.parentId ?? targetParent(registry, page.root, state.selectedId);
        const node: ViewNode = {
          id: nextId(page.root, action.componentType),
          type: action.componentType,
          component_version: 1,
          props: registry.defaultProps(action.componentType),
          children: [],
        };
        return updatePageRoot(state, (root) => insertNode(root, parentId, node), {
          selectedId: node.id,
        });
      }

      case "removeSelected": {
        const page = currentPage(state);
        if (!page || !state.selectedId || state.selectedId === page.root.id) return state;
        const parent = findParent(page.root, state.selectedId)?.parent.id ?? null;
        const removed = state.selectedId;
        return updatePageRoot(state, (root) => removeNode(root, removed), { selectedId: parent });
      }

      case "setProp":
        return updatePageRoot(state, (root) =>
          setProp(root, action.nodeId, action.name, action.value),
        );

      case "moveSibling":
        return updatePageRoot(state, (root) => moveSibling(root, action.nodeId, action.delta));

      case "moveNode": {
        const page = currentPage(state);
        const parent = page && findNode(page.root, action.parentId);
        if (!parent || !registry.get(parent.type)?.container) return state;
        return updatePageRoot(state, (root) =>
          moveNode(root, action.nodeId, action.parentId, action.index),
        );
      }

      case "undo": {
        const previous = state.past[state.past.length - 1];
        if (!previous) return state;
        return {
          ...state,
          blueprint: previous,
          past: state.past.slice(0, -1),
          future: [state.blueprint, ...state.future],
          selectedId: null,
          dirty: true,
        };
      }

      case "redo": {
        const next = state.future[0];
        if (!next) return state;
        return {
          ...state,
          blueprint: next,
          past: [...state.past, state.blueprint],
          future: state.future.slice(1),
          selectedId: null,
          dirty: true,
        };
      }

      case "markSaved":
        return { ...state, dirty: false };
    }
  };
}
