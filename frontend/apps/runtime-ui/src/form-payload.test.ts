import { describe, expect, it } from "vitest";

import { runtimeFormPayload } from "./form-payload";
import type { Entity } from "@business-studio/renderer";

const entity: Entity = {
  name: "appointment",
  label: "Termin",
  fields: [
    { name: "title", label: "Tytuł", type: "text" },
    { name: "starts_at", label: "Rozpoczęcie", type: "datetime" },
  ],
};

describe("runtimeFormPayload", () => {
  it("serializes local datetime form values as UTC instants and omits empty values", () => {
    const localDateTime = "2024-02-29T10:15:30";
    expect(runtimeFormPayload(entity, { title: "Test", starts_at: localDateTime, empty: "" })).toEqual({
      title: "Test",
      starts_at: new Date(localDateTime).toISOString(),
    });
  });

  it("rejects malformed datetime form values before sending them", () => {
    for (const invalid of ["not-a-date", "2024-02-31T10:15:30"]) {
      expect(() => runtimeFormPayload(entity, { starts_at: invalid })).toThrow(
        "Pole „Rozpoczęcie” ma niepoprawną datę i godzinę.",
      );
    }
  });
});
