import { describe, expect, it } from "vitest";

import { planEntityRemoval, planFieldRemoval, removeFieldAt } from "./schemaRemoval";

const client = {
  name: "klient",
  label: "Klient",
  fields: [
    { name: "nazwa", label: "Nazwa", type: "text" as const, required: true },
    { name: "email", label: "E-mail", type: "email" as const },
  ],
  display_field: "nazwa",
};
const firstClientField = client.fields[0]!;

const order = {
  name: "zlecenie",
  label: "Zlecenie",
  fields: [
    { name: "opis", label: "Opis", type: "text" as const },
    { name: "klient_id", label: "Klient", type: "relation" as const, target: "klient" },
  ],
};

describe("schema removal safeguards", () => {
  it("blocks removing an entity while other entities reference it", () => {
    const plan = planEntityRemoval("klient", [client, order], [client, order]);

    expect(plan.canConfirm).toBe(false);
    expect(plan.blockerTitle).toContain("pola relacyjne");
    expect(plan.references).toEqual(["Zlecenie · Klient"]);
    expect(plan.summary).toContain("nie kasuje automatycznie");
  });

  it("explains that removing a field does not delete database data and keeps a display field valid", () => {
    const plan = planFieldRemoval("klient", 0, [client], [client]);
    const updated = removeFieldAt(client, 0);

    expect(plan.canConfirm).toBe(true);
    expect(plan.summary).toContain("nie kasuje automatycznie danych");
    expect(updated.fields.map((field) => field.name)).toEqual(["email"]);
    expect(updated.display_field).toBe("email");
  });

  it("prevents deleting the last field and leaves invalid requests unchanged", () => {
    const lastFieldEntity = { ...client, fields: [firstClientField] };
    const plan = planFieldRemoval("klient", 0, [lastFieldEntity], []);

    expect(plan.canConfirm).toBe(false);
    expect(plan.references).toEqual(["Encja musi zawierać co najmniej jedno pole."]);
    expect(removeFieldAt(lastFieldEntity, 0)).toBe(lastFieldEntity);
    expect(removeFieldAt(client, -1)).toBe(client);
  });
});
