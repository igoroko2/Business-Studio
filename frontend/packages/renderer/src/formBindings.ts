import type { Entity, EntityField, ViewNode, Workflow, WorkflowOutputScalar, WorkflowOutputValue, WorkflowParameter } from "./blueprint";
import type { DataRecord } from "./data";

export interface WorkflowFieldBinding {
  workflow_id: string;
  output: string;
}

export type WorkflowFieldBindings = Record<string, WorkflowFieldBinding>;

const EMPTY_TAGS: string[] = [];

export function initialFormFieldValue(field: EntityField | undefined): unknown {
  // An unchecked yes/no box means "Nie" (false), as in the record editor, not an unset value.
  return field?.default ?? (field?.type === "tags" ? EMPTY_TAGS : field?.type === "boolean" ? false : "");
}

export interface WorkflowFormInputBinding {
  form_id: string;
  field: string;
}

export type WorkflowInputBindings = Record<string, WorkflowFormInputBinding>;

export interface WorkflowFormInputOption {
  formId: string;
  formLabel: string;
  field: EntityField;
  fieldLabel: string;
}

export function workflowFormInputOptions(
  root: ViewNode | undefined,
  entities: Entity[],
  parameterType: WorkflowParameter["type"],
): WorkflowFormInputOption[] {
  if (!root) return [];
  const allowedFieldTypes: Record<WorkflowParameter["type"], string[]> = {
    text: ["text", "long_text", "email", "phone", "enum"],
    number: ["integer", "decimal"],
    boolean: ["boolean"],
    date: ["date"],
  };
  const result: WorkflowFormInputOption[] = [];
  const visit = (node: ViewNode) => {
    if (node.type === "form") {
      const entityName = node.props?.entity;
      const selectedFields = node.props?.fields;
      const entity = entities.find((candidate) => candidate.name === entityName);
      if (entity && Array.isArray(selectedFields)) {
        const formLabel = `Formularz ${String(node.props?.title ?? node.id)} · ${entity.label}`;
        for (const fieldName of selectedFields) {
          const field = entity.fields.find((candidate) => candidate.name === fieldName);
          if (!field) continue;
          const relationTarget = field.type === "relation" && field.target
            ? entities.find((candidate) => candidate.name === field.target)
            : undefined;
          const compatibleRelation = parameterType === "text" && field.type === "relation" && relationTarget !== undefined;
          if (allowedFieldTypes[parameterType].includes(field.type) || compatibleRelation) {
            const fieldLabel = field.type === "relation" && relationTarget
              ? `${field.label || field.name} — ID rekordu ${relationTarget.label}`
              : field.label || field.name;
            result.push({ formId: node.id, formLabel, field, fieldLabel });
          }
        }
      }
    }
    for (const child of node.children ?? []) visit(child);
  };
  visit(root);
  return result;
}

export function resolveWorkflowFormInputs(
  parameters: WorkflowParameter[],
  bindings: unknown,
  formValues: Record<string, Record<string, unknown>>,
): { values: Record<string, unknown>; missingRequired: string[] } {
  if (typeof bindings !== "object" || bindings === null || Array.isArray(bindings)) {
    return { values: {}, missingRequired: [] };
  }
  const bindingMap = bindings as Record<string, unknown>;
  const values: Record<string, unknown> = {};
  const missingRequired: string[] = [];
  for (const parameter of parameters) {
    const rawBinding = bindingMap[parameter.name];
    if (rawBinding === undefined) continue;
    if (typeof rawBinding !== "object" || rawBinding === null || Array.isArray(rawBinding)) {
      if (parameter.required !== false) missingRequired.push(parameter.label);
      continue;
    }
    const binding = rawBinding as Record<string, unknown>;
    const formId = binding.form_id;
    const field = binding.field;
    if (typeof formId !== "string" || typeof field !== "string") {
      if (parameter.required !== false) missingRequired.push(parameter.label);
      continue;
    }
    const value = formValues[formId]?.[field];
    const valid = isWorkflowParameterValue(parameter.type, value);
    if (valid) {
      values[parameter.name] = value;
    } else if (parameter.required !== false) {
      missingRequired.push(parameter.label);
    }
  }
  return { values, missingRequired };
}

function isWorkflowParameterValue(type: WorkflowParameter["type"], value: unknown): boolean {
  if (value === undefined || value === null || value === "") return false;
  if (type === "text") return typeof value === "string" && value.length <= 5000;
  if (type === "number") return typeof value === "number" && Number.isFinite(value);
  if (type === "boolean") return typeof value === "boolean";
  return type === "date" && typeof value === "string" && isCanonicalIsoDate(value);
}

export function outputTypeForFormField(field: EntityField): "text" | "number" | "boolean" | "date" | "datetime" | null {
  if (["text", "long_text", "email", "phone", "enum"].includes(field.type)) return "text";
  if (["integer", "decimal"].includes(field.type)) return "number";
  if (field.type === "boolean") return "boolean";
  if (field.type === "date") return "date";
  if (field.type === "datetime") return "datetime";
  return null;
}

export function formFieldWorkflowOutputs(
  field: EntityField,
  workflows: Workflow[],
): { workflow: Workflow; output: NonNullable<Workflow["outputs"]>[number] }[] {
  const expectedType = outputTypeForFormField(field);
  const expectedTypes = field.type === "relation" ? ["text", "number"] : expectedType ? [expectedType] : [];
  if (expectedTypes.length === 0) return [];
  return workflows
    .filter((workflow) => workflow.enabled !== false && workflow.trigger.event === "manual")
    .flatMap((workflow) => (workflow.outputs ?? [])
      .filter((output) => expectedTypes.includes(output.value_type ?? "text"))
      .map((output) => ({ workflow, output })));
}

export interface FormWorkflowRelationDefaultCandidate {
  fieldName: string;
  targetEntity: string;
  recordId: number;
}

export interface ResolvedFormWorkflowRelationDefaults {
  values: Record<string, number>;
  records: Record<string, DataRecord>;
}

type RelationRecordResolver = (
  entity: string,
  ids: Array<number | string>,
  signal?: AbortSignal,
) => Promise<DataRecord[]>;

/** Prepare only canonical positive record IDs from declared manual workflow outputs. */
export function formRelationWorkflowDefaultCandidates(
  fieldNames: string[],
  entity: Entity | undefined,
  bindings: unknown,
  workflowOutputs: Record<string, Record<string, WorkflowOutputValue>> | undefined,
  workflows: Workflow[],
): FormWorkflowRelationDefaultCandidate[] {
  if (!entity || typeof bindings !== "object" || bindings === null || Array.isArray(bindings)) return [];
  const bindingMap = bindings as Record<string, unknown>;
  const candidates: FormWorkflowRelationDefaultCandidate[] = [];
  for (const fieldName of fieldNames) {
    const field = entity.fields.find((item) => item.name === fieldName);
    const binding = bindingMap[fieldName];
    if (field?.type !== "relation" || !field.target || typeof binding !== "object" ||
        binding === null || Array.isArray(binding)) continue;
    const workflowId = (binding as Record<string, unknown>).workflow_id;
    const outputName = (binding as Record<string, unknown>).output;
    if (typeof workflowId !== "string" || typeof outputName !== "string") continue;
    const workflow = workflows.find((item) => item.id === workflowId && item.enabled !== false &&
      item.trigger.event === "manual");
    const outputDefinition = workflow?.outputs?.find((item) => item.name === outputName);
    if (!outputDefinition) continue;
    const output = workflowOutputs?.[workflowId]?.[outputName];
    const valueType = outputDefinition.value_type ?? "text";
    if ((valueType !== "text" && valueType !== "number") ||
        (valueType === "text" && typeof output !== "string") ||
        (valueType === "number" && typeof output !== "number")) continue;
    const recordId = positiveRelationRecordId(output);
    if (recordId !== undefined) candidates.push({ fieldName, targetEntity: field.target, recordId });
  }
  return candidates;
}

/** Resolve relation defaults through Runtime's permission-scoped record lookup. */
export async function resolveFormWorkflowRelationDefaults(
  candidates: FormWorkflowRelationDefaultCandidate[],
  resolveRecords: RelationRecordResolver,
  signal?: AbortSignal,
): Promise<ResolvedFormWorkflowRelationDefaults> {
  const idsByEntity = new Map<string, Set<number>>();
  for (const candidate of candidates) {
    const ids = idsByEntity.get(candidate.targetEntity) ?? new Set<number>();
    ids.add(candidate.recordId);
    idsByEntity.set(candidate.targetEntity, ids);
  }
  const recordsByEntity = new Map<string, Map<number, DataRecord>>();
  await Promise.all([...idsByEntity].map(async ([targetEntity, ids]) => {
    const records = await resolveRecords(targetEntity, [...ids], signal);
    const visible = new Map<number, DataRecord>();
    for (const record of records) {
      const recordId = positiveRelationRecordId(record.id);
      if (recordId !== undefined) visible.set(recordId, record);
    }
    recordsByEntity.set(targetEntity, visible);
  }));

  const values: Record<string, number> = {};
  const resolvedRecords: Record<string, DataRecord> = {};
  for (const candidate of candidates) {
    const record = recordsByEntity.get(candidate.targetEntity)?.get(candidate.recordId);
    if (!record) continue;
    values[candidate.fieldName] = candidate.recordId;
    resolvedRecords[candidate.fieldName] = record;
  }
  return { values, records: resolvedRecords };
}

function positiveRelationRecordId(value: unknown): number | undefined {
  if (typeof value === "number") {
    return Number.isSafeInteger(value) && value > 0 ? value : undefined;
  }
  if (typeof value !== "string" || !/^[1-9]\d{0,15}$/.test(value)) return undefined;
  const id = Number(value);
  return Number.isSafeInteger(id) && id > 0 ? id : undefined;
}

export function formWorkflowValueIsCompatible(
  field: EntityField,
  value: WorkflowOutputValue | undefined,
): value is Exclude<WorkflowOutputScalar, null> {
  if (value === undefined || value === null) return false;
  switch (outputTypeForFormField(field)) {
    case "text":
      if (typeof value !== "string") return false;
      if (field.type === "enum") return field.options?.includes(value) === true;
      return field.max_length === undefined || field.max_length === null || value.length <= field.max_length;
    case "number":
      if (typeof value !== "number" || !Number.isFinite(value)) return false;
      if (field.type === "integer" && !Number.isSafeInteger(value)) return false;
      if (field.min !== undefined && field.min !== null && value < field.min) return false;
      return field.max === undefined || field.max === null || value <= field.max;
    case "boolean":
      return typeof value === "boolean";
    case "date":
      return typeof value === "string" && isCanonicalIsoDate(value);
    case "datetime":
      return typeof value === "string" && isCanonicalUtcDateTime(value);
    default:
      return false;
  }
}

function isCanonicalIsoDate(value: string): boolean {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return false;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const parsed = new Date(0);
  parsed.setUTCHours(0, 0, 0, 0);
  parsed.setUTCFullYear(year, month - 1, day);
  return parsed.getUTCFullYear() === year &&
    parsed.getUTCMonth() === month - 1 &&
    parsed.getUTCDate() === day;
}

function isCanonicalUtcDateTime(value: string): boolean {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$/.exec(value);
  if (!match || !isCanonicalIsoDate(`${match[1]}-${match[2]}-${match[3]}`)) return false;
  return Number(match[4]) <= 23 && Number(match[5]) <= 59 && Number(match[6]) <= 59;
}

function utcDateTimeToLocalInputValue(value: string): string | undefined {
  const instant = new Date(value);
  if (Number.isNaN(instant.getTime())) return undefined;
  const parts = [
    String(instant.getFullYear()).padStart(4, "0"),
    String(instant.getMonth() + 1).padStart(2, "0"),
    String(instant.getDate()).padStart(2, "0"),
    String(instant.getHours()).padStart(2, "0"),
    String(instant.getMinutes()).padStart(2, "0"),
    String(instant.getSeconds()).padStart(2, "0"),
  ];
  const year = Number(parts[0]);
  const month = Number(parts[1]);
  const day = Number(parts[2]);
  const hour = Number(parts[3]);
  const minute = Number(parts[4]);
  const second = Number(parts[5]);
  if (year < 1 || year > 9999 || !isCanonicalIsoDate(`${parts[0]}-${parts[1]}-${parts[2]}`) ||
      hour > 23 || minute > 59 || second > 59) return undefined;
  return `${parts[0]}-${parts[1]}-${parts[2]}T${parts[3]}:${parts[4]}:${parts[5]}`;
}

export function resolveFormWorkflowDefaults(
  fieldNames: string[],
  entity: Entity | undefined,
  bindings: unknown,
  workflowOutputs: Record<string, Record<string, WorkflowOutputValue>> | undefined,
): Record<string, Exclude<WorkflowOutputScalar, null>> {
  if (!entity || typeof bindings !== "object" || bindings === null || Array.isArray(bindings)) return {};
  const result: Record<string, Exclude<WorkflowOutputScalar, null>> = {};
  const bindingMap = bindings as Record<string, unknown>;
  for (const fieldName of fieldNames) {
    const field = entity.fields.find((item) => item.name === fieldName);
    const binding = bindingMap[fieldName];
    if (!field || typeof binding !== "object" || binding === null || Array.isArray(binding)) continue;
    const workflowId = (binding as Record<string, unknown>).workflow_id;
    const outputName = (binding as Record<string, unknown>).output;
    if (typeof workflowId !== "string" || typeof outputName !== "string") continue;
    const output = workflowOutputs?.[workflowId]?.[outputName];
    if (formWorkflowValueIsCompatible(field, output)) {
      if (field.type === "datetime" && typeof output === "string") {
        const localValue = utcDateTimeToLocalInputValue(output);
        if (localValue !== undefined) result[fieldName] = localValue;
      } else {
        result[fieldName] = output;
      }
    }
  }
  return result;
}

export function mergeUntouchedFormValues(
  currentValues: Record<string, unknown>,
  fieldNames: string[],
  touchedFields: Set<string>,
  entity: Entity | undefined,
  workflowDefaults: Record<string, Exclude<WorkflowOutputScalar, null>>,
): Record<string, unknown> {
  let changed = false;
  const next = { ...currentValues };
  for (const fieldName of fieldNames) {
    if (touchedFields.has(fieldName)) continue;
    const field = entity?.fields.find((item) => item.name === fieldName);
    const value = workflowDefaults[fieldName] ?? initialFormFieldValue(field);
    if (!Object.is(currentValues[fieldName], value)) {
      next[fieldName] = value;
      changed = true;
    }
  }
  return changed ? next : currentValues;
}

export function retainFormWorkflowDefaults(
  bindings: unknown,
  selectedFieldNames: string[],
): WorkflowFieldBindings {
  if (typeof bindings !== "object" || bindings === null || Array.isArray(bindings)) return {};
  const selected = new Set(selectedFieldNames);
  return Object.fromEntries(Object.entries(bindings).filter(([name]) => selected.has(name))) as WorkflowFieldBindings;
}
