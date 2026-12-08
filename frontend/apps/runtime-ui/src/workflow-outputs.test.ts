import { describe, expect, it } from "vitest";

import { parseWorkflowOutputs } from "./workflow-outputs";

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
});
