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
  collectIds,
  insertNode,
  moveNode,
  moveSibling,
  nextId,
  removeNode,
  PAGE_MENU_ICONS,
  setProp,
  setResponsive,
  type Blueprint,
  type Page,
  type ResponsiveSettings,
  type ViewNode,
  type WorkflowCondition,
  type WorkflowStep,
  type WorkflowValue,
} from "@business-studio/renderer";

const HISTORY_LIMIT = 100;
const PAGE_PATH_PATTERN = /^\/(?:[a-z0-9][a-z0-9-]*(?:\/[a-z0-9][a-z0-9-]*)*)?$/;
const PAGE_RESERVED_PATH_PREFIXES = ["/api", "/healthz", "/docs", "/redoc"] as const;
const PAGE_MENU_ICON_IDS = new Set<string>(PAGE_MENU_ICONS.map((icon) => icon.id));

export interface BuilderState {
  blueprint: Blueprint;
  pageId: string | null;
  selectedId: string | null;
  selectedIds: string[];
  /** Schowek elementów Canvas, niezależny od historii zmian Blueprintu. */
  clipboard: { sourcePageId: string | null; sourceParentId: string | null; sourceIndexes: number[]; nodes: ViewNode[] } | null;
  past: Blueprint[];
  future: Blueprint[];
  /** Czy są zmiany niezapisane od ostatniego zapisu. */
  dirty: boolean;
}

export type BuilderAction =
  | { type: "load"; blueprint: Blueprint }
  | { type: "selectPage"; pageId: string }
  | { type: "select"; nodeId: string | null; additive?: boolean }
  | { type: "addPage"; title: string }
  | {
      type: "updatePage";
      pageId: string;
      changes: Partial<Pick<Page, "title" | "path" | "in_menu" | "menu_parent_id" | "menu_icon">>;
    }
  | { type: "movePage"; pageId: string; delta: -1 | 1 }
  | { type: "removePage"; pageId: string }
  | { type: "setEntities"; entities: Blueprint["entities"] }
  | { type: "setRoles"; roles: Blueprint["roles"] }
  | { type: "setTheme"; theme: NonNullable<Blueprint["theme"]> }
  | { type: "setResponsive"; nodeId: string; responsive: ResponsiveSettings | undefined }
  | { type: "setWorkflows"; workflows: NonNullable<Blueprint["workflows"]> }
  | { type: "addComponent"; componentType: string; parentId?: string }
  | { type: "removeSelected" }
  | { type: "duplicateSelected" }
  | { type: "copySelected" }
  | { type: "pasteCopied" }
  | { type: "groupSelected" }
  | { type: "setProp"; nodeId: string; name: string; value: unknown }
  | { type: "setProps"; nodeId: string; values: Record<string, unknown> }
  | { type: "moveSibling"; nodeId: string; delta: -1 | 1 }
  | { type: "moveNode"; nodeId: string; parentId: string; index?: number }
  | { type: "rename"; name: string }
  | { type: "undo" }
  | { type: "redo" }
  | { type: "markSaved"; blueprint?: Blueprint };

export function initialState(blueprint: Blueprint): BuilderState {
  return {
    blueprint,
    pageId: blueprint.pages[0]?.id ?? null,
    selectedId: null,
    selectedIds: [],
    clipboard: null,
    past: [],
    future: [],
    dirty: false,
  };
}

export function currentPage(state: BuilderState): Page | undefined {
  return state.blueprint.pages.find((p) => p.id === state.pageId);
}

export function canSetPageMenuParent(pages: Page[], pageId: string, parentId: string | null): boolean {
  if (parentId === null) return true;
  if (parentId === pageId || !pages.some((page) => page.id === parentId)) return false;
  const visited = new Set<string>();
  let currentId: string | null = parentId;
  while (currentId) {
    if (currentId === pageId || visited.has(currentId)) return false;
    visited.add(currentId);
    currentId = pages.find((page) => page.id === currentId)?.menu_parent_id ?? null;
  }
  return true;
}

export function isReservedPagePath(path: string): boolean {
  return PAGE_RESERVED_PATH_PREFIXES.some(
    (prefix) => path === prefix || path.startsWith(`${prefix}/`),
  );
}

export function isValidPagePath(path: string): boolean {
  return PAGE_PATH_PATTERN.test(path) && !isReservedPagePath(path);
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

function rewriteWorkflowReference(ref: string, fieldNames?: Map<string, string>): string {
  const match = /^trigger\.record\.([a-z][a-z0-9_]*)$/.exec(ref);
  const renamed = match ? fieldNames?.get(match[1]!) : undefined;
  return renamed ? `trigger.record.${renamed}` : ref;
}

function rewriteWorkflowValue(value: WorkflowValue, triggerFields?: Map<string, string>): WorkflowValue {
  if (value === null || typeof value !== "object" || typeof value.ref !== "string") return value;
  return { ...value, ref: rewriteWorkflowReference(value.ref, triggerFields) };
}

function rewriteWorkflowCondition(
  condition: WorkflowCondition,
  triggerFields?: Map<string, string>,
): WorkflowCondition {
  return {
    ...condition,
    ref: rewriteWorkflowReference(condition.ref, triggerFields),
    ...(condition.value !== undefined
      ? { value: rewriteWorkflowValue(condition.value, triggerFields) }
      : {}),
  };
}

function rewriteWorkflowValues(
  values: Record<string, WorkflowValue>,
  fieldNames: Map<string, string> | undefined,
  triggerFields?: Map<string, string>,
): Record<string, WorkflowValue> {
  return Object.fromEntries(
    Object.entries(values).map(([field, value]) => [
      fieldNames?.get(field) ?? field,
      rewriteWorkflowValue(value, triggerFields),
    ]),
  );
}

function rewriteWorkflowSteps(
  steps: WorkflowStep[],
  entityRenames: Map<string, string>,
  entityFieldRenames: Map<string, Map<string, string>>,
  triggerFields?: Map<string, string>,
): WorkflowStep[] {
  return steps.map((step): WorkflowStep => {
    switch (step.type) {
      case "set_variable":
        return { ...step, value: rewriteWorkflowValue(step.value, triggerFields) };
      case "create_record":
        return {
          ...step,
          entity: entityRenames.get(step.entity) ?? step.entity,
          values: rewriteWorkflowValues(step.values, entityFieldRenames.get(step.entity), triggerFields),
        };
      case "update_record":
        return {
          ...step,
          entity: entityRenames.get(step.entity) ?? step.entity,
          record_id: rewriteWorkflowValue(step.record_id, triggerFields),
          values: rewriteWorkflowValues(step.values, entityFieldRenames.get(step.entity), triggerFields),
        };
      case "delete_record":
        return {
          ...step,
          entity: entityRenames.get(step.entity) ?? step.entity,
          record_id: rewriteWorkflowValue(step.record_id, triggerFields),
        };
      case "query_records":
        return { ...step, entity: entityRenames.get(step.entity) ?? step.entity };
      case "for_each":
        return {
          ...step,
          items: rewriteWorkflowValue(step.items, triggerFields),
          steps: rewriteWorkflowSteps(step.steps, entityRenames, entityFieldRenames, triggerFields),
        };
      case "try_catch":
        return {
          ...step,
          try_steps: rewriteWorkflowSteps(step.try_steps, entityRenames, entityFieldRenames, triggerFields),
          catch_steps: rewriteWorkflowSteps(step.catch_steps, entityRenames, entityFieldRenames, triggerFields),
        };
      case "integration_call":
        return {
          ...step,
          ...(step.payload
            ? { payload: rewriteWorkflowValues(step.payload, undefined, triggerFields) }
            : {}),
        };
      case "branch":
        return {
          ...step,
          condition: rewriteWorkflowCondition(step.condition, triggerFields),
          then_steps: rewriteWorkflowSteps(step.then_steps, entityRenames, entityFieldRenames, triggerFields),
          else_steps: rewriteWorkflowSteps(step.else_steps, entityRenames, entityFieldRenames, triggerFields),
        };
    }
  });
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
  const workflows = fieldRenames.size || entityRenames.size
    ? blueprint.workflows?.map((workflow) => {
        const triggerEntity = workflow.trigger.entity ?? null;
        const triggerFields = triggerEntity ? fieldRenames.get(triggerEntity) : undefined;
        return {
          ...workflow,
          trigger: {
            ...workflow.trigger,
            ...(workflow.trigger.entity
              ? { entity: entityRenames.get(workflow.trigger.entity) ?? workflow.trigger.entity }
              : {}),
          },
          ...(workflow.condition
            ? { condition: rewriteWorkflowCondition(workflow.condition, triggerFields) }
            : workflow.condition === null
              ? { condition: null }
              : {}),
          steps: rewriteWorkflowSteps(workflow.steps, entityRenames, fieldRenames, triggerFields),
        };
      })
    : blueprint.workflows;
  return {
    ...blueprint,
    entities: reconciledEntities,
    roles,
    pages,
    ...(workflows ? { workflows } : {}),
  };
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

function cloneSubtreeWithFreshIds(root: ViewNode, source: ViewNode): ViewNode {
  const usedIds = collectIds(root);
  const createId = (type: string) => {
    const prefix = type.replace(/[^a-z0-9]/gi, "").toLowerCase() || "node";
    let index = 1;
    while (usedIds.has(`${prefix}_copy_${index}`)) index += 1;
    const id = `${prefix}_copy_${index}`;
    usedIds.add(id);
    return id;
  };
  const clone = (node: ViewNode): ViewNode => ({
    ...node,
    id: createId(node.type),
    ...(node.children ? { children: node.children.map(clone) } : {}),
  });
  return clone(source);
}

export function createReducer(registry: ComponentRegistry) {
  return function reducer(state: BuilderState, action: BuilderAction): BuilderState {
    switch (action.type) {
      case "load":
        return initialState(action.blueprint);

      case "selectPage":
        return { ...state, pageId: action.pageId, selectedId: null, selectedIds: [] };

      case "select":
        if (!action.nodeId) return { ...state, selectedId: null, selectedIds: [] };
        if (!action.additive) return { ...state, selectedId: action.nodeId, selectedIds: [action.nodeId] };
        {
          const selectedIds = state.selectedIds.includes(action.nodeId)
            ? state.selectedIds.filter((id) => id !== action.nodeId)
            : [...state.selectedIds, action.nodeId];
          return { ...state, selectedId: selectedIds[selectedIds.length - 1] ?? null, selectedIds };
        }

      case "rename":
        return commit(state, {
          ...state.blueprint,
          meta: { ...state.blueprint.meta, name: action.name },
        });

      case "setEntities":
        return commit(state, reconcileModelReferences(state.blueprint, action.entities));

      case "setRoles":
        return commit(state, { ...state.blueprint, roles: action.roles });

      case "setTheme":
        return commit(state, { ...state.blueprint, theme: action.theme });

      case "setResponsive":
        return updatePageRoot(state, (root) => setResponsive(root, action.nodeId, action.responsive));

      case "setWorkflows":
        return commit(state, { ...state.blueprint, workflows: action.workflows });

      case "addPage": {
        const id = uniquePageId(state.blueprint, slugify(action.title || "strona"));
        const page: Page = {
          id,
          title: action.title || "Nowa strona",
          path: state.blueprint.pages.length === 0 ? "/" : `/${id.replace(/_/g, "-")}`,
          in_menu: true,
          menu_parent_id: null,
          menu_icon: null,
          root: {
            id: "root",
            type: "page",
            component_version: 1,
            props: { ...registry.defaultProps("page"), title: action.title },
            children: [],
          },
        };
        return commit(
          state,
          { ...state.blueprint, pages: [...state.blueprint.pages, page] },
          { pageId: id, selectedId: null, selectedIds: [] },
        );
      }

      case "updatePage": {
        const page = state.blueprint.pages.find((item) => item.id === action.pageId);
        if (!page) return state;
        const changes = { ...action.changes };
        if (typeof changes.title === "string") {
          changes.title = changes.title.trim();
          if (!changes.title) return state;
        }
        if (typeof changes.path === "string") {
          changes.path = changes.path.trim();
          if (!isValidPagePath(changes.path)) return state;
          if (state.blueprint.pages.some((item) => item.id !== page.id && item.path === changes.path)) return state;
        }
        if ("menu_parent_id" in changes && !canSetPageMenuParent(
          state.blueprint.pages,
          page.id,
          changes.menu_parent_id ?? null,
        )) return state;
        if (changes.menu_icon !== undefined && changes.menu_icon !== null && !PAGE_MENU_ICON_IDS.has(changes.menu_icon)) {
          return state;
        }
        if (Object.entries(changes).every(([key, value]) => page[key as keyof Page] === value)) return state;
        const pages = state.blueprint.pages.map((item) => {
          if (item.id === action.pageId) return { ...item, ...changes };
          if (changes.in_menu === false && item.menu_parent_id === action.pageId) {
            return { ...item, menu_parent_id: null };
          }
          return item;
        });
        return commit(state, { ...state.blueprint, pages });
      }

      case "movePage": {
        const index = state.blueprint.pages.findIndex((page) => page.id === action.pageId);
        const target = index + action.delta;
        if (index < 0 || target < 0 || target >= state.blueprint.pages.length) return state;
        const pages = [...state.blueprint.pages];
        [pages[index], pages[target]] = [pages[target]!, pages[index]!];
        return commit(state, { ...state.blueprint, pages });
      }

      case "removePage": {
        const pages = state.blueprint.pages.filter((p) => p.id !== action.pageId);
        const pageId = state.pageId === action.pageId ? (pages[0]?.id ?? null) : state.pageId;
        const pagesWithoutDeletedParent = pages.map((page) =>
          page.menu_parent_id === action.pageId ? { ...page, menu_parent_id: null } : page,
        );
        const roles = state.blueprint.roles.map((role) =>
          role.pages ? { ...role, pages: role.pages.filter((id) => id !== action.pageId) } : role,
        );
        return commit(state, { ...state.blueprint, pages: pagesWithoutDeletedParent, roles }, { pageId, selectedId: null, selectedIds: [] });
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
          selectedIds: [node.id],
        });
      }

      case "removeSelected": {
        const page = currentPage(state);
        if (!page || !state.selectedId || state.selectedId === page.root.id) return state;
        const selected = [...new Set(state.selectedIds.length ? state.selectedIds : [state.selectedId])]
          .filter((id) => id !== page.root.id && findNode(page.root, id));
        if (selected.length === 0) return state;
        const parent = findParent(page.root, selected[0]!)?.parent.id ?? page.root.id;
        const destination = selected.includes(parent) ? page.root.id : parent;
        return updatePageRoot(state, (root) => selected.reduce((next, id) => removeNode(next, id), root), {
          selectedId: destination,
          selectedIds: [destination],
        });
      }

      case "duplicateSelected": {
        const page = currentPage(state);
        const selectedId = state.selectedId;
        if (!page || !selectedId || selectedId === page.root.id) return state;
        const sourceIds = state.selectedIds.length > 1 ? state.selectedIds : [selectedId];
        let root = page.root;
        const copies: ViewNode[] = [];
        for (const sourceId of sourceIds) {
          const location = findParent(root, sourceId);
          const source = findNode(root, sourceId);
          if (!location || !source) continue;
          const copy = cloneSubtreeWithFreshIds(root, source);
          root = insertNode(root, location.parent.id, copy, location.index + 1);
          copies.push(copy);
        }
        if (copies.length === 0) return state;
        return updatePageRoot(state, () => root, {
          selectedId: copies[copies.length - 1]!.id,
          selectedIds: copies.map((copy) => copy.id),
        });
      }

      case "copySelected": {
        const page = currentPage(state);
        if (!page || state.selectedIds.length === 0) return state;
        const nodes = state.selectedIds
          .filter((id) => id !== page.root.id)
          .map((id) => findNode(page.root, id))
          .filter((node): node is ViewNode => node !== undefined);
        if (nodes.length === 0) return state;
        const locations = nodes.map((node) => findParent(page.root, node.id));
        const parentIds = locations.map((location) => location?.parent.id);
        const sourceParentId = parentIds.every((id) => id === parentIds[0]) ? parentIds[0] ?? null : null;
        return {
          ...state,
          clipboard: {
            sourcePageId: state.pageId,
            sourceParentId,
            sourceIndexes: locations.map((location) => location?.index ?? -1),
            nodes,
          },
        };
      }

      case "pasteCopied": {
        const page = currentPage(state);
        const clipboard = state.clipboard;
        if (!page || !clipboard || clipboard.nodes.length === 0) return state;
        const existingSourceLocations = clipboard.sourcePageId === state.pageId && clipboard.sourceParentId
          ? clipboard.nodes.map((node) => findParent(page.root, node.id))
          : [];
        const canPasteBesideSource = existingSourceLocations.length === clipboard.nodes.length &&
          existingSourceLocations.every((location) => location?.parent.id === clipboard.sourceParentId);
        const parentId = canPasteBesideSource
          ? clipboard.sourceParentId!
          : targetParent(registry, page.root, state.selectedId);
        const parent = findNode(page.root, parentId);
        if (!parent || !registry.get(parent.type)?.container) return state;
        let root = page.root;
        const pasted: ViewNode[] = [];
        const insertionIndex = canPasteBesideSource
          ? Math.max(...existingSourceLocations.map((location) => location!.index)) + 1
          : undefined;
        for (const source of clipboard.nodes) {
          const copy = cloneSubtreeWithFreshIds(root, source);
          root = insertNode(root, parentId, copy, insertionIndex === undefined ? undefined : insertionIndex + pasted.length);
          pasted.push(copy);
        }
        return updatePageRoot(state, () => root, {
          selectedId: pasted[pasted.length - 1]!.id,
          selectedIds: pasted.map((node) => node.id),
        });
      }

      case "groupSelected": {
        const page = currentPage(state);
        if (!page) return state;
        const selectedIds = [...new Set(state.selectedIds)].filter((id) => id !== page.root.id);
        if (selectedIds.length < 2) return state;
        const locations = selectedIds.map((id) => findParent(page.root, id));
        if (locations.some((location) => !location) || new Set(locations.map((location) => location?.parent.id)).size !== 1) return state;
        const parentId = locations[0]!.parent.id;
        const parent = findNode(page.root, parentId);
        if (!parent || !registry.get(parent.type)?.container) return state;
        const selectedSet = new Set(selectedIds);
        const siblings = (parent.children ?? []).filter((child) => selectedSet.has(child.id));
        if (siblings.length < 2) return state;
        const firstIndex = Math.min(...locations.map((location) => location!.index));
        const group: ViewNode = {
          id: nextId(page.root, "container"),
          type: "container",
          component_version: 1,
          props: registry.defaultProps("container"),
          children: [],
        };
        const groupedRoot = siblings.reduce(
          (root, sibling) => moveNode(root, sibling.id, group.id),
          insertNode(page.root, parentId, group, firstIndex),
        );
        return updatePageRoot(state, () => groupedRoot, { selectedId: group.id, selectedIds: [group.id] });
      }

      case "setProp":
        return updatePageRoot(state, (root) =>
          setProp(root, action.nodeId, action.name, action.value),
        );

      case "setProps":
        return updatePageRoot(state, (root) =>
          Object.entries(action.values).reduce(
            (current, [name, value]) => setProp(current, action.nodeId, name, value),
            root,
          ),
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
          selectedIds: [],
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
          selectedIds: [],
          dirty: true,
        };
      }

      case "markSaved":
        if (action.blueprint && state.blueprint !== action.blueprint) return state;
        return { ...state, dirty: false };
    }
  };
}
