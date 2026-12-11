import { describe, expect, it } from "vitest";

import type { Entity, EntityField, ViewNode, Workflow, WorkflowParameter } from "./blueprint";
import { formFieldWorkflowOutputs, initialFormFieldValue, formRelationWorkflowDefaultCandidates, formWorkflowValueIsCompatible, mergeUntouchedFormValues, retainFormWorkflowDefaults, resolveFormWorkflowDefaults, resolveFormWorkflowRelationDefaults, resolveWorkflowFormInputs, workflowFormInputOptions } from "./formBindings";

const workflows: Workflow[] = [
  {
    id: "defaults",
    name: "Defaults",
    trigger: { event: "manual" },
    steps: [],
    outputs: [
      { name: "text", label: "Text" },
      { name: "number", label: "Number", value_type: "number" },
      { name: "boolean", label: "Boolean", value_type: "boolean" },
      { name: "date", label: "Date", value_type: "date" },
      { name: "datetime", label: "Date and time", value_type: "datetime" },
    ],
  },
  {
    id: "disabled",
    name: "Disabled",
    enabled: false,
    trigger: { event: "manual" },
    steps: [],
    outputs: [{ name: "text", label: "Text" }],
  },
  {
    id: "scheduled",
    name: "Scheduled",
    trigger: { event: "scheduled" },
    steps: [],
    outputs: [{ name: "text", label: "Text" }],
  },
];

describe("form workflow defaults", () => {
  it("offers only enabled manual outputs matching field type", () => {
    const textField: EntityField = { name: "name", label: "Name", type: "text" };
    expect(formFieldWorkflowOutputs(textField, workflows).map(({ workflow, output }) => [workflow.id, output.name]))
      .toEqual([["defaults", "text"]]);
    expect(formFieldWorkflowOutputs({ name: "amount", label: "Amount", type: "decimal" }, workflows)
      .map(({ output }) => output.name)).toEqual(["number"]);
    expect(formFieldWorkflowOutputs({ name: "active", label: "Active", type: "boolean" }, workflows)
      .map(({ output }) => output.name)).toEqual(["boolean"]);
    expect(formFieldWorkflowOutputs({ name: "started", label: "Started", type: "date" }, workflows)
      .map(({ output }) => output.name)).toEqual(["date"]);
    expect(formFieldWorkflowOutputs({ name: "appointment_at", label: "Appointment", type: "datetime" }, workflows)
      .map(({ output }) => output.name)).toEqual(["datetime"]);
    expect(formFieldWorkflowOutputs({ name: "status", label: "Status", type: "enum", options: ["new"] }, workflows)
      .map(({ output }) => output.name)).toEqual(["text"]);
    expect(formFieldWorkflowOutputs({ name: "company_id", label: "Company", type: "relation", target: "company" }, workflows)
      .map(({ output }) => output.name)).toEqual(["text", "number"]);
  });

  it("rejects values outside the entity field constraints", () => {
    expect(formWorkflowValueIsCompatible({ name: "name", label: "Name", type: "text", max_length: 5 }, "abcdef"))
      .toBe(false);
    expect(formWorkflowValueIsCompatible({ name: "amount", label: "Amount", type: "integer", min: 0 }, 1.5))
      .toBe(false);
    expect(formWorkflowValueIsCompatible({ name: "amount", label: "Amount", type: "decimal", min: 0, max: 10 }, 11))
      .toBe(false);
    expect(formWorkflowValueIsCompatible({ name: "active", label: "Active", type: "boolean" }, "true"))
      .toBe(false);
    const statusField: EntityField = { name: "status", label: "Status", type: "enum", options: ["new", "active"] };
    expect(formWorkflowValueIsCompatible(statusField, "active")).toBe(true);
    expect(formWorkflowValueIsCompatible(statusField, "archived")).toBe(false);
    expect(formWorkflowValueIsCompatible({ ...statusField, options: undefined }, "active")).toBe(false);
    const dateField: EntityField = { name: "started", label: "Started", type: "date" };
    expect(formWorkflowValueIsCompatible(dateField, "2024-02-29")).toBe(true);
    expect(formWorkflowValueIsCompatible(dateField, "2025-02-29")).toBe(false);
    expect(formWorkflowValueIsCompatible(dateField, "2024-02-29T00:00:00Z")).toBe(false);
    const dateTimeField: EntityField = { name: "appointment_at", label: "Appointment", type: "datetime" };
    expect(formWorkflowValueIsCompatible(dateTimeField, "2024-02-29T10:15:30Z")).toBe(true);
    expect(formWorkflowValueIsCompatible(dateTimeField, "2024-02-29T12:15:30+02:00")).toBe(false);
    expect(formWorkflowValueIsCompatible(dateTimeField, "2025-02-29T10:15:30Z")).toBe(false);
    expect(formWorkflowValueIsCompatible(dateTimeField, "2024-02-29T24:15:30Z")).toBe(false);
    expect(formWorkflowValueIsCompatible(dateTimeField, "2024-02-29T10:15:30")).toBe(false);
  });

  it("resolves only selected fields with compatible values from the current session", () => {
    const entity = {
      name: "client",
      label: "Client",
      fields: [
        { name: "name", label: "Name", type: "text" as const },
        { name: "amount", label: "Amount", type: "integer" as const },
        { name: "started", label: "Started", type: "date" as const },
        { name: "appointment_at", label: "Appointment", type: "datetime" as const },
        { name: "status", label: "Status", type: "enum" as const, options: ["new", "active"] },
      ],
    };
    const bindings = {
      name: { workflow_id: "defaults", output: "text" },
      amount: { workflow_id: "defaults", output: "number" },
      started: { workflow_id: "defaults", output: "date" },
      appointment_at: { workflow_id: "defaults", output: "datetime" },
      status: { workflow_id: "defaults", output: "text" },
      stale: { workflow_id: "defaults", output: "text" },
    };
    const defaults = resolveFormWorkflowDefaults(["name", "amount", "started", "appointment_at", "status"], entity, bindings, {
      defaults: { text: "Ada", number: 2.5, date: "2024-02-29", datetime: "2024-02-29T10:15:30Z" },
    });
    expect(defaults).toEqual({
      name: "Ada",
      started: "2024-02-29",
      appointment_at: expect.any(String),
    });
    expect(new Date(String(defaults.appointment_at)).toISOString()).toBe("2024-02-29T10:15:30.000Z");
    expect(resolveFormWorkflowDefaults(["status"], entity, bindings, {
      defaults: { text: "active" },
    })).toEqual({ status: "active" });
    expect(resolveFormWorkflowDefaults(["name"], entity, bindings, undefined)).toEqual({});
  });

  it("parses only canonical positive IDs from declared manual workflow outputs", () => {
    const entity: Entity = {
      name: "customer",
      label: "Customer",
      fields: [
        { name: "valid_text", label: "Valid text", type: "relation", target: "company" },
        { name: "valid_number", label: "Valid number", type: "relation", target: "company" },
        { name: "bad_text", label: "Bad text", type: "relation", target: "company" },
        { name: "bad_number", label: "Bad number", type: "relation", target: "company" },
      ],
    };
    const relationWorkflow: Workflow = {
      id: "relation-defaults",
      name: "Relation defaults",
      trigger: { event: "manual" },
      steps: [],
      outputs: [
        { name: "text_id", label: "Text ID" },
        { name: "number_id", label: "Number ID", value_type: "number" },
        { name: "bad_text_id", label: "Bad text ID" },
        { name: "bad_number_id", label: "Bad number ID", value_type: "number" },
      ],
    };
    const bindings = {
      valid_text: { workflow_id: relationWorkflow.id, output: "text_id" },
      valid_number: { workflow_id: relationWorkflow.id, output: "number_id" },
      bad_text: { workflow_id: relationWorkflow.id, output: "bad_text_id" },
      bad_number: { workflow_id: relationWorkflow.id, output: "bad_number_id" },
    };

    expect(formRelationWorkflowDefaultCandidates(
      Object.keys(bindings),
      entity,
      bindings,
      { [relationWorkflow.id]: { text_id: "42", number_id: 43, bad_text_id: "042", bad_number_id: 1.5 } },
      [relationWorkflow],
    )).toEqual([
      { fieldName: "valid_text", targetEntity: "company", recordId: 42 },
      { fieldName: "valid_number", targetEntity: "company", recordId: 43 },
    ]);
  });

  it("applies only records returned by the permission-scoped Runtime resolver", async () => {
    const candidates = [
      { fieldName: "visible_company", targetEntity: "company", recordId: 4 },
      { fieldName: "private_company", targetEntity: "company", recordId: 8 },
    ];
    const resolveRecords = async (target: string, ids: Array<number | string>) => {
      expect(target).toBe("company");
      expect(ids).toEqual([4, 8]);
      return [{ id: 4, name: "Visible Company" }];
    };

    await expect(resolveFormWorkflowRelationDefaults(candidates, resolveRecords)).resolves.toEqual({
      values: { visible_company: 4 },
      records: { visible_company: { id: 4, name: "Visible Company" } },
    });
  });

  it("updates untouched fields without replacing values the user has edited", () => {
    const entity = {
      name: "client",
      label: "Client",
      fields: [
        { name: "name", label: "Name", type: "text" as const, default: "Default" },
        { name: "amount", label: "Amount", type: "decimal" as const },
      ],
    };
    const current = { name: "User value", amount: "" };
    expect(mergeUntouchedFormValues(
      current,
      ["name", "amount"],
      new Set(["name"]),
      entity,
      { name: "Workflow value", amount: 12.5 },
    )).toEqual({ name: "User value", amount: 12.5 });
    expect(mergeUntouchedFormValues(current, ["name", "amount"], new Set(["name", "amount"]), entity, {}))
      .toBe(current);
  });

  it("removes defaults for fields removed from the form", () => {
    const bindings = {
      name: { workflow_id: "defaults", output: "text" },
      amount: { workflow_id: "defaults", output: "number" },
    };
    expect(retainFormWorkflowDefaults(bindings, ["name"])).toEqual({ name: bindings.name });
    expect(retainFormWorkflowDefaults({ invalid: true }, [])).toEqual({});
  });
});

describe("workflow input bindings", () => {
  const entity: Entity = {
    name: "customer",
    label: "Klient",
    fields: [
      { name: "name", label: "Nazwa", type: "text" },
      { name: "amount", label: "Kwota", type: "decimal" },
      { name: "active", label: "Aktywny", type: "boolean" },
      { name: "start_date", label: "Data", type: "date" },
      { name: "company_id", label: "Firma", type: "relation", target: "company" },
    ],
  };
  const companyEntity: Entity = {
    name: "company",
    label: "Firma",
    fields: [{ name: "name", label: "Nazwa", type: "text" }],
  };
  const root: ViewNode = {
    id: "page",
    type: "page",
    children: [{
      id: "customer-form",
      type: "form",
      props: { entity: "customer", fields: ["name", "amount", "active", "start_date", "company_id"] },
    }],
  };

  it("offers only fields selected in same-page forms with a compatible type", () => {
    expect(workflowFormInputOptions(root, [entity, companyEntity], "text").map(({ formId, field }) => [formId, field.name]))
      .toEqual([["customer-form", "name"], ["customer-form", "company_id"]]);
    expect(workflowFormInputOptions(root, [entity, companyEntity], "text")[1]?.fieldLabel)
      .toBe("Firma — ID rekordu Firma");
    expect(workflowFormInputOptions(root, [entity], "text").map(({ field }) => field.name))
      .toEqual(["name"]);
    expect(workflowFormInputOptions(root, [entity], "number").map(({ field }) => field.name)).toEqual(["amount"]);
    expect(workflowFormInputOptions(root, [entity], "boolean").map(({ field }) => field.name)).toEqual(["active"]);
    expect(workflowFormInputOptions(root, [entity], "date").map(({ field }) => field.name)).toEqual(["start_date"]);
    expect(workflowFormInputOptions(undefined, [entity], "text")).toEqual([]);
  });

  it("resolves bound inputs, preserves false values, and reports missing required values", () => {
    const parameters: WorkflowParameter[] = [
      { name: "customer_name", label: "Klient", type: "text" },
      { name: "company_id", label: "Firma", type: "text" },
      { name: "active", label: "Aktywny", type: "boolean" },
      { name: "optional", label: "Notatka", type: "text", required: false },
    ];
    const bindings = {
      customer_name: { form_id: "customer-form", field: "name" },
      company_id: { form_id: "customer-form", field: "company_id" },
      active: { form_id: "customer-form", field: "active" },
      optional: { form_id: "customer-form", field: "note" },
    };

    expect(resolveWorkflowFormInputs(parameters, bindings, {
      "customer-form": { name: "Acme", company_id: "company-record-uuid", active: false, note: "" },
    })).toEqual({ values: { customer_name: "Acme", company_id: "company-record-uuid", active: false }, missingRequired: [] });
    expect(resolveWorkflowFormInputs(parameters, bindings, {
      "customer-form": { name: "", active: "false" },
    })).toEqual({ values: {}, missingRequired: ["Klient", "Firma", "Aktywny"] });
  });
});

describe("initialFormFieldValue", () => {
  it("starts an unchecked yes/no field as false, so it is saved and filtered as Nie", () => {
    expect(initialFormFieldValue({ name: "paid", label: "Opłacone", type: "boolean" })).toBe(false);
    expect(initialFormFieldValue({ name: "paid", label: "Opłacone", type: "boolean", default: true })).toBe(true);
    expect(initialFormFieldValue({ name: "name", label: "Nazwa", type: "text" })).toBe("");
  });
});
