import { createBuiltinRegistry } from "@business-studio/components";

import type {
  Blueprint,
  Entity,
  ViewNode,
  Workflow,
  WorkflowCondition,
  WorkflowStep,
  WorkflowValue,
} from "@business-studio/renderer";

export interface SchemaRemovalPlan {
  title: string;
  subject: string;
  summary: string;
  references: string[];
  blockerTitle?: string;
  canConfirm: boolean;
  confirmLabel: string;
}

type BlueprintReferences = Pick<Blueprint, "pages" | "roles" | "workflows">;

const EMPTY_REFERENCES: BlueprintReferences = { pages: [], roles: [], workflows: [] };
const COMPONENTS = createBuiltinRegistry();

function uniqueReferences(references: string[]): string[] {
  return [...new Set(references)];
}

function nodeEntityReferences(node: ViewNode, entityName: string, pageTitle: string): string[] {
  const references = node.props?.entity === entityName
    ? [`${pageTitle} · komponent ${node.type} (${node.id})`]
    : [];
  for (const child of node.children ?? []) {
    references.push(...nodeEntityReferences(child, entityName, pageTitle));
  }
  return references;
}

function stepEntityReferences(
  steps: WorkflowStep[],
  entityName: string,
  workflowName: string,
  prefix = "kroki",
): string[] {
  const references: string[] = [];
  steps.forEach((step, index) => {
    const path = `${workflowName} · ${prefix}[${index}] · ${step.type}`;
    if ("entity" in step && step.entity === entityName) references.push(path);
    switch (step.type) {
      case "branch":
        references.push(...stepEntityReferences(step.then_steps, entityName, workflowName, `${path}.then_steps`));
        references.push(...stepEntityReferences(step.else_steps, entityName, workflowName, `${path}.else_steps`));
        break;
      case "for_each":
        references.push(...stepEntityReferences(step.steps, entityName, workflowName, `${path}.steps`));
        break;
      case "try_catch":
        references.push(...stepEntityReferences(step.try_steps, entityName, workflowName, `${path}.try_steps`));
        references.push(...stepEntityReferences(step.catch_steps, entityName, workflowName, `${path}.catch_steps`));
        break;
    }
  });
  return references;
}

function entityReferences(
  entityName: string,
  entities: Entity[],
  blueprint: BlueprintReferences,
): string[] {
  const references = entities
    .filter((entity) => entity.name !== entityName)
    .flatMap((entity) => entity.fields
      .filter((field) => field.type === "relation" && field.target === entityName)
      .map((field) => `${entity.label} · relacja ${field.label}`));

  for (const page of blueprint.pages) {
    references.push(...nodeEntityReferences(page.root, entityName, `Strona ${page.title}`));
  }
  for (const role of blueprint.roles) {
    if (role.permissions?.some((permission) => permission.entity === entityName)) {
      references.push(`Rola ${role.label} · uprawnienia do encji`);
    }
  }
  for (const workflow of blueprint.workflows ?? []) {
    references.push(...workflowEntityReferences(workflow, entityName));
  }
  return uniqueReferences(references);
}

function workflowEntityReferences(workflow: Workflow, entityName: string): string[] {
  const references = workflow.trigger.entity === entityName
    ? [`Workflow ${workflow.name} · wyzwalacz`]
    : [];
  references.push(...stepEntityReferences(workflow.steps, entityName, workflow.name));
  return references;
}

function nodeFieldReferences(
  node: ViewNode,
  entityName: string,
  fieldName: string,
  pageTitle: string,
  pageRoot: ViewNode = node,
): string[] {
  const references: string[] = [];
  if (node.props?.entity === entityName) {
    const definition = COMPONENTS.get(node.type);
    for (const [key, prop] of Object.entries(definition?.props ?? {})) {
      const value = node.props[key];
      if (prop.type === "field" && value === fieldName) {
        references.push(`${pageTitle} · ${node.type} (${node.id}) · ${key}`);
      }
      if (prop.type === "field_list" && Array.isArray(value) && value.includes(fieldName)) {
        references.push(`${pageTitle} · ${node.type} (${node.id}) · ${key}`);
      }
    }
  }
  const workflowBindings = node.props?.workflow_bindings;
  if (node.type === "button" && isRecord(workflowBindings)) {
    for (const [parameterName, rawBinding] of Object.entries(workflowBindings)) {
      if (!isRecord(rawBinding) || rawBinding.field !== fieldName || typeof rawBinding.form_id !== "string") continue;
      const sourceForm = findNodeById(pageRoot, rawBinding.form_id);
      if (sourceForm?.type === "form" && sourceForm.props?.entity === entityName) {
        references.push(`${pageTitle} · button (${node.id}) · workflow_bindings.${parameterName}`);
      }
    }
  }
  for (const child of node.children ?? []) {
    references.push(...nodeFieldReferences(child, entityName, fieldName, pageTitle, pageRoot));
  }
  return references;
}

function findNodeById(root: ViewNode, id: string): ViewNode | undefined {
  if (root.id === id) return root;
  for (const child of root.children ?? []) {
    const found = findNodeById(child, id);
    if (found) return found;
  }
  return undefined;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

type RecordVariables = Map<string, Set<string>>;

function cloneRecordVariables(variables: RecordVariables): RecordVariables {
  return new Map([...variables].map(([name, entities]) => [name, new Set(entities)]));
}

function mergeRecordVariables(target: RecordVariables, ...sources: RecordVariables[]): void {
  const merged: RecordVariables = new Map();
  for (const source of sources) {
    for (const [name, entities] of source) {
      const current = merged.get(name) ?? new Set<string>();
      for (const entity of entities) current.add(entity);
      merged.set(name, current);
    }
  }
  target.clear();
  for (const [name, entities] of merged) target.set(name, entities);
}

function recordVariableSource(value: WorkflowValue, variables: RecordVariables): Set<string> | undefined {
  if (value === null || typeof value !== "object") return undefined;
  const match = /^variables\.([a-z][a-z0-9_]*)$/.exec(value.ref);
  return match ? variables.get(match[1]!) : undefined;
}

function valueFieldReference(
  value: WorkflowValue | undefined,
  entityName: string,
  fieldName: string,
  triggerEntity: string | null | undefined,
  variables: RecordVariables,
): string | undefined {
  if (value === undefined || value === null || typeof value !== "object") return undefined;
  if (triggerEntity === entityName && value.ref === `trigger.record.${fieldName}`) {
    return `trigger.record.${fieldName}`;
  }
  const match = /^variables\.([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)$/.exec(value.ref);
  return match && match[2] === fieldName && variables.get(match[1]!)?.has(entityName)
    ? value.ref
    : undefined;
}

function conditionDataReferences(
  condition: WorkflowCondition,
  entityName: string,
  fieldName: string,
  triggerEntity: string | null | undefined,
  variables: RecordVariables,
  path: string,
): string[] {
  const references: string[] = [];
  const left = valueFieldReference({ ref: condition.ref }, entityName, fieldName, triggerEntity, variables);
  if (left) references.push(`${path} → ${left}`);
  const right = valueFieldReference(condition.value, entityName, fieldName, triggerEntity, variables);
  if (right) references.push(`${path}.value → ${right}`);
  return references;
}

function stepFieldReferences(
  steps: WorkflowStep[],
  entityName: string,
  fieldName: string,
  triggerEntity: string | null | undefined,
  variables: RecordVariables,
  prefix = "kroki",
): string[] {
  const references: string[] = [];
  steps.forEach((step, index) => {
    const path = `${prefix}[${index}]`;
    switch (step.type) {
      case "set_variable":
        {
          const fieldRef = valueFieldReference(step.value, entityName, fieldName, triggerEntity, variables);
          if (fieldRef) references.push(`${path}.value → ${fieldRef}`);
          const source = recordVariableSource(step.value, variables);
          if (source) variables.set(step.name, new Set(source));
          else variables.delete(step.name);
        }
        break;
      case "create_record":
      case "update_record":
        if (step.entity === entityName && Object.hasOwn(step.values, fieldName)) {
          references.push(`${path}.values.${fieldName}`);
        }
        for (const value of Object.values(step.values)) {
          const fieldRef = valueFieldReference(value, entityName, fieldName, triggerEntity, variables);
          if (fieldRef) references.push(`${path}.values → ${fieldRef}`);
        }
        if (step.type === "update_record") {
          const fieldRef = valueFieldReference(step.record_id, entityName, fieldName, triggerEntity, variables);
          if (fieldRef) references.push(`${path}.record_id → ${fieldRef}`);
        }
        break;
      case "delete_record":
        {
          const fieldRef = valueFieldReference(step.record_id, entityName, fieldName, triggerEntity, variables);
          if (fieldRef) references.push(`${path}.record_id → ${fieldRef}`);
        }
        break;
      case "for_each":
        {
          const fieldRef = valueFieldReference(step.items, entityName, fieldName, triggerEntity, variables);
          if (fieldRef) references.push(`${path}.items → ${fieldRef}`);
          const beforeLoop = cloneRecordVariables(variables);
          const loopVariables = cloneRecordVariables(variables);
          const itemEntities = recordVariableSource(step.items, variables);
          if (itemEntities) loopVariables.set(step.item_variable, new Set(itemEntities));
          else loopVariables.delete(step.item_variable);
          references.push(...stepFieldReferences(step.steps, entityName, fieldName, triggerEntity, loopVariables, `${path}.steps`));
          mergeRecordVariables(variables, beforeLoop, loopVariables);
        }
        break;
      case "try_catch":
        {
          const tryVariables = cloneRecordVariables(variables);
          references.push(...stepFieldReferences(step.try_steps, entityName, fieldName, triggerEntity, tryVariables, `${path}.try_steps`));
          const catchVariables = cloneRecordVariables(tryVariables);
          catchVariables.delete(step.error_variable ?? "error");
          references.push(...stepFieldReferences(step.catch_steps, entityName, fieldName, triggerEntity, catchVariables, `${path}.catch_steps`));
          mergeRecordVariables(variables, tryVariables, catchVariables);
        }
        break;
      case "integration_call":
        for (const value of Object.values(step.payload ?? {})) {
          const fieldRef = valueFieldReference(value, entityName, fieldName, triggerEntity, variables);
          if (fieldRef) references.push(`${path}.payload → ${fieldRef}`);
        }
        if (step.result_variable) variables.delete(step.result_variable);
        break;
      case "branch":
        references.push(...conditionDataReferences(step.condition, entityName, fieldName, triggerEntity, variables, `${path}.condition`));
        {
          const thenVariables = cloneRecordVariables(variables);
          const elseVariables = cloneRecordVariables(variables);
          references.push(...stepFieldReferences(step.then_steps, entityName, fieldName, triggerEntity, thenVariables, `${path}.then_steps`));
          references.push(...stepFieldReferences(step.else_steps, entityName, fieldName, triggerEntity, elseVariables, `${path}.else_steps`));
          mergeRecordVariables(variables, thenVariables, elseVariables);
        }
        break;
      case "query_records":
        variables.set(step.variable, new Set([step.entity]));
        break;
    }
  });
  return references;
}

function fieldReferences(
  entityName: string,
  fieldName: string,
  blueprint: BlueprintReferences,
): string[] {
  const references: string[] = [];
  for (const page of blueprint.pages) {
    references.push(...nodeFieldReferences(page.root, entityName, fieldName, `Strona ${page.title}`));
  }
  for (const workflow of blueprint.workflows ?? []) {
    const variables: RecordVariables = new Map();
    if (workflow.condition) {
      references.push(...conditionDataReferences(
        workflow.condition,
        entityName,
        fieldName,
        workflow.trigger.entity,
        variables,
        `Workflow ${workflow.name} · warunek`,
      ));
    }
    references.push(...stepFieldReferences(
      workflow.steps,
      entityName,
      fieldName,
      workflow.trigger.entity,
      variables,
      `Workflow ${workflow.name} · kroki`,
    ));
  }
  return uniqueReferences(references);
}

export function planEntityRemoval(
  entityName: string,
  entities: Entity[],
  baselineEntities: Entity[],
  blueprint: BlueprintReferences = EMPTY_REFERENCES,
): SchemaRemovalPlan {
  const entity = entities.find((item) => item.name === entityName);
  if (!entity) {
    return {
      title: "Nie znaleziono encji",
      subject: entityName,
      summary: "Odśwież model danych przed ponowieniem tej operacji.",
      references: [],
      blockerTitle: "Operacja jest niedostępna:",
      canConfirm: false,
      confirmLabel: "Usuń encję",
    };
  }

  const references = entityReferences(entityName, entities, blueprint);
  const wasInBaseline = baselineEntities.some((item) => item.name === entityName);

  return {
    title: "Usunąć encję z projektu?",
    subject: entity.label,
    summary: wasInBaseline
      ? "Ta encja była w Blueprintcie przy otwarciu projektu. Usunięcie definicji nie kasuje automatycznie tabeli ani rekordów. Panel nie odczytuje bazy; przed publikacją Runtime osobno waliduje migrację."
      : "Ta encja nie występowała w Blueprintcie przy otwarciu projektu. Panel nie odczytuje stanu wdrożonej bazy; usunięcie definicji nie kasuje automatycznie tabeli ani rekordów.",
    references,
    ...(references.length > 0 ? { blockerTitle: "Najpierw zmień lub usuń te odwołania:" } : {}),
    canConfirm: references.length === 0,
    confirmLabel: "Usuń encję",
  };
}

export function planFieldRemoval(
  entityName: string,
  fieldIndex: number,
  entities: Entity[],
  baselineEntities: Entity[],
  blueprint: BlueprintReferences = EMPTY_REFERENCES,
): SchemaRemovalPlan {
  const entity = entities.find((item) => item.name === entityName);
  const field = entity?.fields[fieldIndex];
  if (!entity || !field) {
    return {
      title: "Nie znaleziono pola",
      subject: entityName,
      summary: "Odśwież model danych przed ponowieniem tej operacji.",
      references: [],
      blockerTitle: "Operacja jest niedostępna:",
      canConfirm: false,
      confirmLabel: "Usuń pole",
    };
  }

  const inBaseline = baselineEntities
    .find((item) => item.name === entityName)
    ?.fields.some((item) => item.name === field.name) ?? false;
  const canRemove = entity.fields.length > 1;
  const references = fieldReferences(entityName, field.name, blueprint);
  if (!canRemove) references.unshift("Encja musi zawierać co najmniej jedno pole.");

  return {
    title: "Usunąć pole z projektu?",
    subject: `${entity.label} · ${field.label}`,
    summary: inBaseline
      ? "To pole było w Blueprintcie przy otwarciu projektu. Usunięcie definicji nie kasuje automatycznie danych. Panel nie odczytuje bazy; przed publikacją Runtime osobno waliduje migrację."
      : "Pole zostało dodane po otwarciu projektu. Usunięcie wycofa je z Blueprintu; panel nie odczytuje stanu wdrożonej bazy.",
    references,
    ...(references.length > 0
      ? { blockerTitle: canRemove ? "Najpierw zmień lub usuń te odwołania:" : "Nie można usunąć tego pola:" }
      : {}),
    canConfirm: canRemove && references.length === 0,
    confirmLabel: "Usuń pole",
  };
}

export function removeFieldAt(entity: Entity, fieldIndex: number): Entity {
  if (entity.fields.length <= 1 || fieldIndex < 0 || fieldIndex >= entity.fields.length) return entity;
  const removedField = entity.fields[fieldIndex];
  if (!removedField) return entity;
  const fields = entity.fields.filter((_, index) => index !== fieldIndex);
  return {
    ...entity,
    fields,
    ...(entity.display_field === removedField.name
      ? { display_field: fields[0]?.name ?? null }
      : {}),
  };
}
