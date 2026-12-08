import { describe, expect, it } from "vitest";

import { compareModelSchemas } from "./schemaChanges";

const entity = {
  name: "customer",
  label: "Klient",
  fields: [
    { name: "name", label: "Nazwa", type: "text" as const, required: false },
    { name: "status", label: "Status", type: "enum" as const, options: ["new", "active"] },
  ],
};

describe("schema change review", () => {
  it("flags destructive and incompatible changes while allowing safe optional columns", () => {
    const changes = compareModelSchemas([entity], [{
      ...entity,
      fields: [
        { name: "name", label: "Nazwa", type: "integer", required: true },
        { name: "status", label: "Status", type: "enum", options: ["new", "active", "closed"] },
        { name: "note", label: "Notatka", type: "text" },
      ],
    }]);
    expect(changes).toHaveLength(3);
    expect(changes.map((change) => change.severity)).toEqual(["warning", "warning", "warning"]);
  });

  it("explains removed entities and added tables without claiming to inspect the database", () => {
    const changes = compareModelSchemas([entity], [{
      name: "order",
      label: "Zamówienie",
      fields: [{ name: "number", label: "Numer", type: "text" }],
    }]);
    expect(changes).toHaveLength(2);
    expect(changes[0]?.message).toContain("tabela i dane nie są automatycznie usuwane");
    expect(changes[1]?.severity).toBe("info");
  });
});
