import { describe, expect, it } from "vitest";

import type { WorkflowStep, WorkflowTrigger } from "@business-studio/renderer";
import {
  collectWorkflowScalarOutputNames,
  collectWorkflowVariableNames,
  variableNamesFromReferences,
  workflowReferencesForStep,
} from "./workflowReferences";

const trigger: WorkflowTrigger = { event: "record.created", entity: "customer" };
const entities = [{ name: "customer", label: "Klient", fields: [{ name: "name", label: "Nazwa", type: "text" as const }] }];

describe("workflow reference options", () => {
  it("lists only references available from the active trigger", () => {
    expect(workflowReferencesForStep(trigger, entities, [])).toEqual([
      "trigger.event",
      "trigger.entity",
      "trigger.record.id",
      "trigger.record.name",
    ]);
    expect(workflowReferencesForStep({ event: "manual" }, entities, [])).toEqual(["trigger.event"]);
    expect(workflowReferencesForStep({
      event: "manual",
      parameters: [{ name: "customer_name", label: "Nazwa klienta", type: "text" }],
    }, entities, [])).toEqual(["trigger.event", "trigger.params.customer_name"]);
    expect(workflowReferencesForStep({
      event: "webhook",
      webhook_id: "customer_created",
      parameters: [{ name: "customer_name", label: "Nazwa klienta", type: "text" }],
    }, entities, [])).toEqual(["trigger.event", "trigger.params.customer_name"]);
    expect(workflowReferencesForStep({
      event: "report.completed",
      page_id: "dashboard",
      report_id: "monthly_sales",
    }, entities, [])).toEqual([
      "trigger.event",
      "trigger.params.report_title",
      "trigger.params.report_text",
      "trigger.params.run_id",
      "trigger.params.scheduled_for",
      "trigger.params.generated_at",
      "trigger.params.recipient",
      "trigger.params.recipient_group",
    ]);
  });

  it("offers variables guaranteed by earlier steps across conditional paths", () => {
    const previous: WorkflowStep[] = [
      { type: "query_records", entity: "customer", variable: "customers", limit: 10 },
      {
        type: "branch",
        condition: { ref: "trigger.event", operator: "is_set" },
        then_steps: [{ type: "set_variable", name: "summary", value: "ok" }],
        else_steps: [{ type: "integration_call", integration: "sync", result_variable: "response" }],
      },
    ];

    expect(collectWorkflowVariableNames(previous)).toEqual(["customers"]);
    expect(workflowReferencesForStep({ event: "manual" }, entities, previous)).toEqual([
      "trigger.event",
      "variables.customers",
    ]);
  });

  it("propagates loop variables into nested steps and accepts only valid names", () => {
    const nested: WorkflowStep[] = [{
      type: "for_each",
      items: { ref: "variables.customers" },
      item_variable: "customer",
      steps: [{ type: "set_variable", name: "", value: null }],
    }];

    expect(collectWorkflowVariableNames(nested)).toEqual([]);
    expect(workflowReferencesForStep({ event: "manual" }, entities, [], ["customer"]).at(-1)).toBe("variables.customer");
    expect(variableNamesFromReferences(["variables.customer.name", "variables.customer", "trigger.event"])).toEqual(["customer"]);
  });

  it("offers scalar outputs while excluding record collections and integration responses", () => {
    const steps: WorkflowStep[] = [
      { type: "query_records", entity: "customer", variable: "customers", limit: 10 },
      { type: "set_variable", name: "customers_copy", value: { ref: "variables.customers" } },
      { type: "integration_call", integration: "sync", result_variable: "response" },
      { type: "set_variable", name: "response_copy", value: { ref: "variables.response" } },
      { type: "set_variable", name: "message", value: "Gotowe" },
    ];

    expect(collectWorkflowScalarOutputNames(steps)).toEqual(["message"]);
  });
});
