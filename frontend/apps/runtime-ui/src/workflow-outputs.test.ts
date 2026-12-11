import { describe, expect, it } from "vitest";

import { parseWorkflowOutputs } from "./workflow-outputs";
import type { Workflow } from "@business-studio/renderer";

describe("parseWorkflowOutputs", () => {
  it("accepts bounded scalar values and rejects objects, arrays, invalid names, and oversized text", () => {
    expect(parseWorkflowOutputs({
      message: "Gotowe",
      total: 12,
      enabled: false,
      empty: null,
      object: { private: "data" },
      records: [{ id: 1 }],
      "Bad-Name": "invalid",
      too_long: "x".repeat(5_001),
      not_finite: Number.POSITIVE_INFINITY,
    })).toEqual({
      message: "Gotowe",
      total: 12,
      enabled: false,
      empty: null,
    });
  });

  it("returns an empty result for malformed response data", () => {
    expect(parseWorkflowOutputs(null)).toEqual({});
    expect(parseWorkflowOutputs([])).toEqual({});
    expect(parseWorkflowOutputs("not an object")).toEqual({});
  });

  it("accepts canonical UTC datetime outputs and rejects malformed timestamps", () => {
    const workflow: Workflow = {
      id: "set_appointment",
      name: "Ustaw termin",
      trigger: { event: "manual" },
      steps: [{ type: "set_variable", name: "appointment", value: "2024-02-29T10:15:30Z" }],
      outputs: [{ name: "appointment", label: "Termin", value_type: "datetime" }],
    };
    expect(parseWorkflowOutputs({ appointment: "2024-02-29T10:15:30Z" }, workflow)).toEqual({
      appointment: "2024-02-29T10:15:30Z",
    });
    for (const invalid of [
      "2024-02-30T10:15:30Z",
      "2024-01-01T24:00:00Z",
      "2024-01-01T10:15:30.000Z",
      "2024-01-01T10:15:30+02:00",
      "2024-01-01T10:15:30",
    ]) {
      expect(parseWorkflowOutputs({ appointment: invalid }, workflow)).toEqual({});
    }
  });

  it("projects record collections to fields declared by the workflow", () => {
    const workflow: Workflow = {
      id: "list_customers",
      name: "Lista klientów",
      trigger: { event: "manual" },
      steps: [{ type: "query_records", entity: "customers", variable: "customers" }],
      outputs: [{ name: "customers", label: "Klienci", value_type: "records", entity: "customers", fields: ["name", "amount"] }],
    };
    expect(parseWorkflowOutputs({
      customers: {
        records: [
          { id: 1, name: "Acme", amount: 125.5, private_note: "do not show" },
          { id: 2, name: "Northwind", amount: null },
        ],
        truncated: false,
      },
      undeclared: { records: [{ id: 3 }], truncated: false },
    }, workflow)).toEqual({
      customers: {
        records: [
          { id: 1, name: "Acme", amount: 125.5 },
          { id: 2, name: "Northwind", amount: null },
        ],
        truncated: false,
      },
    });
  });

  it("bounds and drops malformed record rows while marking the collection truncated", () => {
    const workflow: Workflow = {
      id: "list_customers",
      name: "Lista klientów",
      trigger: { event: "manual" },
      steps: [{ type: "query_records", entity: "customers", variable: "customers" }],
      outputs: [{ name: "customers", label: "Klienci", value_type: "records", entity: "customers", fields: ["name"] }],
    };
    expect(parseWorkflowOutputs({
      customers: {
        records: [
          { id: 1, name: "x".repeat(1_001) },
          { id: 0, name: "invalid" },
          { id: 2, name: "valid" },
        ],
        truncated: false,
      },
    }, workflow)).toEqual({
      customers: { records: [{ id: 2, name: "valid" }], truncated: true },
    });
  });
});
