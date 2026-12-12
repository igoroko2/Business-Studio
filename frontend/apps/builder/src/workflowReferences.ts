import type { Entity, WorkflowStep, WorkflowTrigger } from "@business-studio/renderer";

const VARIABLE_NAME = /^[a-z][a-z0-9_]{0,62}$/;

function addIfValid(target: Set<string>, value: string | null | undefined): void {
  if (typeof value === "string" && VARIABLE_NAME.test(value)) target.add(value);
}

function collectFromSequence(steps: WorkflowStep[]): Set<string> {
  const names = new Set<string>();
  for (const step of steps) {
    for (const name of collectGuaranteedFromStep(step)) names.add(name);
  }
  return names;
}

function intersection(left: Set<string>, right: Set<string>): Set<string> {
  return new Set([...left].filter((name) => right.has(name)));
}

function collectGuaranteedFromStep(step: WorkflowStep): Set<string> {
  const names = new Set<string>();
  switch (step.type) {
    case "set_variable":
      addIfValid(names, step.name);
      break;
    case "query_records":
      addIfValid(names, step.variable);
      break;
    case "integration_call":
      addIfValid(names, step.result_variable);
      break;
    case "branch": {
      return intersection(collectFromSequence(step.then_steps), collectFromSequence(step.else_steps));
    }
    case "for_each":
      // The loop can run zero times, so its body does not guarantee values afterward.
      break;
    case "try_catch":
      // Either branch may run; only variables assigned on both paths are guaranteed.
      return intersection(collectFromSequence(step.try_steps), collectFromSequence(step.catch_steps));
    case "create_record":
    case "update_record":
    case "delete_record":
      break;
  }
  return names;
}

export function collectWorkflowVariableNames(steps: WorkflowStep[]): string[] {
  return [...collectFromSequence(steps)];
}

function collectNonScalarOutputNames(steps: WorkflowStep[], insideLoop = false): Set<string> {
  const names = new Set<string>();
  for (const step of steps) {
    switch (step.type) {
      case "query_records":
        names.add(step.variable);
        break;
      case "integration_call":
        if (step.result_variable) names.add(step.result_variable);
        break;
      case "set_variable":
        if (insideLoop) {
          names.add(step.name);
        } else if (typeof step.value === "object" && step.value !== null && "ref" in step.value) {
          const sourceVariable = /^variables\.([a-z][a-z0-9_]*)/.exec(step.value.ref)?.[1];
          if (sourceVariable && names.has(sourceVariable)) names.add(step.name);
        }
        break;
      case "for_each":
        names.add(step.item_variable);
        collectNonScalarOutputNames(step.steps, true).forEach((name) => names.add(name));
        break;
      case "branch":
        collectNonScalarOutputNames(step.then_steps, insideLoop).forEach((name) => names.add(name));
        collectNonScalarOutputNames(step.else_steps, insideLoop).forEach((name) => names.add(name));
        break;
      case "try_catch":
        collectNonScalarOutputNames(step.try_steps, insideLoop).forEach((name) => names.add(name));
        collectNonScalarOutputNames(step.catch_steps, insideLoop).forEach((name) => names.add(name));
        break;
      case "create_record":
      case "update_record":
      case "delete_record":
        break;
    }
  }
  return names;
}

export function collectWorkflowScalarOutputNames(steps: WorkflowStep[]): string[] {
  const nonScalar = collectNonScalarOutputNames(steps);
  return collectWorkflowVariableNames(steps).filter((name) => !nonScalar.has(name));
}

export interface WorkflowRecordOutputCandidate {
  name: string;
  entity: string;
}

function collectQueryRecordSources(steps: WorkflowStep[], insideLoop = false): Map<string, Set<string>> {
  const sources = new Map<string, Set<string>>();
  const add = (name: string, entity: string) => {
    const entities = sources.get(name) ?? new Set<string>();
    entities.add(entity);
    sources.set(name, entities);
  };
  for (const step of steps) {
    switch (step.type) {
      case "query_records":
        add(step.variable, insideLoop ? "" : step.entity);
        break;
      case "integration_call":
        if (step.result_variable) add(step.result_variable, "");
        break;
      case "set_variable":
        add(step.name, "");
        break;
      case "for_each":
        add(step.item_variable, "");
        for (const [name, entities] of collectQueryRecordSources(step.steps, true)) {
          for (const entity of entities) add(name, entity);
        }
        break;
      case "branch":
        for (const branch of [step.then_steps, step.else_steps]) {
          for (const [name, entities] of collectQueryRecordSources(branch, insideLoop)) {
            for (const entity of entities) add(name, entity);
          }
        }
        break;
      case "try_catch":
        for (const branch of [step.try_steps, step.catch_steps]) {
          for (const [name, entities] of collectQueryRecordSources(branch, insideLoop)) {
            for (const entity of entities) add(name, entity);
          }
        }
        break;
      case "create_record":
      case "update_record":
      case "delete_record":
        break;
    }
  }
  return sources;
}

export function collectWorkflowRecordOutputCandidates(steps: WorkflowStep[]): WorkflowRecordOutputCandidate[] {
  const guaranteed = new Set(collectWorkflowVariableNames(steps));
  return [...collectQueryRecordSources(steps)]
    .filter(([name, entities]) => guaranteed.has(name) && entities.size === 1 && !entities.has(""))
    .map(([name, entities]) => ({ name, entity: [...entities][0]! }));
}

export function workflowTriggerReferences(trigger: WorkflowTrigger, entities: Entity[]): string[] {
  const references = ["trigger.event"];
  if (trigger.event === "manual" || trigger.event === "webhook") {
    references.push(...(trigger.parameters ?? []).map((parameter) => `trigger.params.${parameter.name}`));
  }
  if (trigger.event === "report.completed") {
    references.push(
      "trigger.params.report_title",
      "trigger.params.report_text",
      "trigger.params.run_id",
      "trigger.params.scheduled_for",
      "trigger.params.generated_at",
      "trigger.params.recipient",
      "trigger.params.recipient_group",
    );
  }
  if (trigger.event.startsWith("record.") && trigger.entity) {
    references.push("trigger.entity", "trigger.record.id");
    const entity = entities.find((candidate) => candidate.name === trigger.entity);
    for (const field of entity?.fields ?? []) references.push(`trigger.record.${field.name}`);
  }
  return references;
}

export function workflowReferencesForStep(
  trigger: WorkflowTrigger,
  entities: Entity[],
  previousSteps: WorkflowStep[],
  inheritedVariables: string[] = [],
): string[] {
  const variables = new Set<string>();
  inheritedVariables.forEach((name) => addIfValid(variables, name));
  collectWorkflowVariableNames(previousSteps).forEach((name) => addIfValid(variables, name));
  return [
    ...workflowTriggerReferences(trigger, entities),
    ...[...variables].map((name) => `variables.${name}`),
  ];
}

export function variableNamesFromReferences(references: string[]): string[] {
  return [...new Set(references.flatMap((reference) => {
    const match = /^variables\.([a-z][a-z0-9_]{0,62})(?:\.|$)/.exec(reference);
    return match?.[1] ? [match[1]] : [];
  }))];
}
