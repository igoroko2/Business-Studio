import type { WorkflowOutputValue } from "@business-studio/renderer";

const OUTPUT_NAME = /^[a-z][a-z0-9_]{0,62}$/;
const MAX_OUTPUT_STRING_LENGTH = 5_000;

/** Accept only the bounded scalar response shape supported by the Runtime API. */
export function parseWorkflowOutputs(value: unknown): Record<string, WorkflowOutputValue> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return {};
  const outputs: Record<string, WorkflowOutputValue> = {};
  for (const [name, output] of Object.entries(value)) {
    if (!OUTPUT_NAME.test(name)) continue;
    if (output === null || typeof output === "boolean") {
      outputs[name] = output;
    } else if (typeof output === "string" && output.length <= MAX_OUTPUT_STRING_LENGTH) {
      outputs[name] = output;
    } else if (typeof output === "number" && Number.isFinite(output)) {
      outputs[name] = output;
    }
  }
  return outputs;
}
