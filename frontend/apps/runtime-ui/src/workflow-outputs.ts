import type { Workflow, WorkflowOutputValue, WorkflowRecordCollectionValue } from "@business-studio/renderer";

const OUTPUT_NAME = /^[a-z][a-z0-9_]{0,62}$/;
const MAX_OUTPUT_STRING_LENGTH = 5_000;
const MAX_OUTPUT_CELL_LENGTH = 1_000;
const MAX_OUTPUT_RECORDS = 100;
const MAX_OUTPUT_RESPONSE_BYTES = 1_000_000;

function isObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function scalarOutput(value: unknown, valueType: string | undefined): string | number | boolean | null | undefined {
  if (value === null) return null;
  if (valueType === undefined) {
    if (typeof value === "boolean") return value;
    if (typeof value === "string" && value.length <= MAX_OUTPUT_STRING_LENGTH) return value;
    if (typeof value === "number" && Number.isFinite(value)) return value;
    return undefined;
  }
  const type = valueType ?? "text";
  if (type === "text" || type === "date") {
    return typeof value === "string" && value.length <= MAX_OUTPUT_STRING_LENGTH ? value : undefined;
  }
  if (type === "datetime") {
    return typeof value === "string" && isCanonicalUtcDateTime(value) ? value : undefined;
  }
  if (type === "number") return typeof value === "number" && Number.isFinite(value) ? value : undefined;
  if (type === "boolean") return typeof value === "boolean" ? value : undefined;
  return undefined;
}

function isCanonicalUtcDateTime(value: string): boolean {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$/.exec(value);
  if (!match) return false;
  const [, yearText, monthText, dayText, hourText, minuteText, secondText] = match;
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  const hour = Number(hourText);
  const minute = Number(minuteText);
  const second = Number(secondText);
  const parsed = new Date(0);
  parsed.setUTCFullYear(year, month - 1, day);
  parsed.setUTCHours(hour, minute, second, 0);
  return parsed.getUTCFullYear() === year && parsed.getUTCMonth() === month - 1 &&
    parsed.getUTCDate() === day && hour <= 23 && minute <= 59 && second <= 59;
}

function recordCollection(value: unknown, fields: string[]): WorkflowRecordCollectionValue | undefined {
  if (!isObject(value) || !Array.isArray(value.records) || value.records.length > MAX_OUTPUT_RECORDS ||
      typeof value.truncated !== "boolean") return undefined;
  const projected: WorkflowRecordCollectionValue["records"] = [];
  let responseBytes = 0;
  let truncated = value.truncated;
  for (const candidate of value.records) {
    if (!isObject(candidate) || !Number.isSafeInteger(candidate.id) || (candidate.id as number) < 1) {
      truncated = true;
      continue;
    }
    const row: WorkflowRecordCollectionValue["records"][number] = { id: candidate.id as number };
    let valid = true;
    for (const field of fields) {
      const cell = candidate[field];
      if (cell === null || typeof cell === "boolean") row[field] = cell;
      else if (typeof cell === "string" && cell.length <= MAX_OUTPUT_CELL_LENGTH) row[field] = cell;
      else if (typeof cell === "number" && Number.isFinite(cell)) row[field] = cell;
      else {
        valid = false;
        break;
      }
    }
    if (!valid) {
      truncated = true;
      continue;
    }
    const rowBytes = new TextEncoder().encode(JSON.stringify(row)).byteLength;
    if (responseBytes + rowBytes > MAX_OUTPUT_RESPONSE_BYTES) {
      truncated = true;
      break;
    }
    projected.push(row);
    responseBytes += rowBytes;
  }
  return { records: projected, truncated };
}

/** Accept only declared scalar or explicitly projected, bounded record outputs. */
export function parseWorkflowOutputs(
  value: unknown,
  workflow?: Workflow,
): Record<string, WorkflowOutputValue> {
  if (!isObject(value)) return {};
  const declarations = workflow?.outputs;
  const outputs: Record<string, WorkflowOutputValue> = {};
  for (const [name, outputValue] of Object.entries(value)) {
    if (!OUTPUT_NAME.test(name)) continue;
    const declaration = declarations?.find((output) => output.name === name);
    if (declarations && !declaration) continue;
    let safeOutput: WorkflowOutputValue | undefined;
    if (declaration?.value_type === "records") {
      const fields = (declaration.fields ?? []).filter((field) => OUTPUT_NAME.test(field)).slice(0, 20);
      const collection = recordCollection(outputValue, fields);
      if (collection) safeOutput = collection;
    } else {
      safeOutput = scalarOutput(outputValue, declaration?.value_type);
    }
    if (safeOutput === undefined) continue;
    const candidate = { ...outputs, [name]: safeOutput };
    if (new TextEncoder().encode(JSON.stringify(candidate)).byteLength <= MAX_OUTPUT_RESPONSE_BYTES) {
      outputs[name] = safeOutput;
    }
  }
  return outputs;
}
