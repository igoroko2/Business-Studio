import { describe, expect, it } from "vitest";

import type { Blueprint } from "@business-studio/renderer";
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

const consumers: Pick<Blueprint, "pages" | "roles" | "workflows"> = {
  pages: [{
    id: "customers",
    title: "Klienci",
    path: "/klienci",
    root: {
      id: "page-root",
      type: "page",
      children: [{ id: "customers-table", type: "table", props: { entity: "klient", columns: ["nazwa"] } }],
    },
  }],
  roles: [{
    name: "operator",
    label: "Operator",
    permissions: [{ entity: "klient", actions: ["read"] }],
  }],
  workflows: [{
    id: "customer-update",
    name: "Aktualizacja klienta",
    trigger: { event: "record.updated", entity: "klient" },
    condition: { ref: "trigger.record.nazwa", operator: "is_set" },
    steps: [
      { type: "query_records", entity: "klient", variable: "customers" },
      {
        type: "update_record",
        entity: "klient",
        record_id: "1",
        values: { nazwa: { ref: "trigger.record.nazwa" } },
      },
    ],
  }],
};

const queryLoopConsumers: Pick<Blueprint, "pages" | "roles" | "workflows"> = {
  pages: [],
  roles: [],
  workflows: [{
    id: "customer-report",
    name: "Raport klientów",
    trigger: { event: "record.updated", entity: "zlecenie" },
    steps: [
      { type: "query_records", entity: "klient", variable: "customers" },
      { type: "set_variable", name: "customers_copy", value: { ref: "variables.customers" } },
      {
        type: "for_each",
        items: { ref: "variables.customers_copy" },
        item_variable: "customer",
        steps: [{
          type: "set_variable",
          name: "customer_name",
          value: { ref: "variables.customer.nazwa" },
        }],
      },
    ],
  }],
};

describe("schema removal safeguards", () => {
  it("blocks removing an entity while other entities reference it", () => {
    const plan = planEntityRemoval("klient", [client, order], [client, order]);

    expect(plan.canConfirm).toBe(false);
    expect(plan.blockerTitle).toContain("odwołania");
    expect(plan.references).toContain("Zlecenie · relacja Klient");
    expect(plan.summary).toContain("nie kasuje automatycznie");
  });

  it("blocks entity removal when pages, roles, or workflows still use it", () => {
    const plan = planEntityRemoval("klient", [client, order], [client, order], consumers);

    expect(plan.canConfirm).toBe(false);
    expect(plan.references).toContain("Strona Klienci · komponent table (customers-table)");
    expect(plan.references).toContain("Rola Operator · uprawnienia do encji");
    expect(plan.references).toContain("Workflow Aktualizacja klienta · wyzwalacz");
    expect(plan.references).toContain("Aktualizacja klienta · kroki[0] · query_records");
  });

  it("blocks field removal while a page binding or workflow refers to it", () => {
    const plan = planFieldRemoval("klient", 0, [client], [client], consumers);

    expect(plan.canConfirm).toBe(false);
    expect(plan.references).toContain("Strona Klienci · table (customers-table) · columns");
    expect(plan.references).toContain("Workflow Aktualizacja klienta · warunek → trigger.record.nazwa");
    expect(plan.references).toContain("Workflow Aktualizacja klienta · kroki[1].values.nazwa");
    expect(plan.references).toContain("Workflow Aktualizacja klienta · kroki[1].values → trigger.record.nazwa");
  });

  it("blocks field removal when a table uses it for filtering or sorting", () => {
    const tableConsumers: Pick<Blueprint, "pages" | "roles" | "workflows"> = {
      pages: [{
        id: "orders",
        title: "Zlecenia",
        path: "/zlecenia",
        root: {
          id: "orders-root",
          type: "page",
          children: [{
            id: "orders-table",
            type: "table",
            props: { entity: "klient", filter_field: "email", sort_field: "email" },
          }],
        },
      }],
      roles: [],
      workflows: [],
    };
    const plan = planFieldRemoval("klient", 1, [client], [client], tableConsumers);

    expect(plan.canConfirm).toBe(false);
    expect(plan.references).toContain("Strona Zlecenia · table (orders-table) · filter_field");
    expect(plan.references).toContain("Strona Zlecenia · table (orders-table) · sort_field");
  });

  it("keeps workflow parameter source fields visible to the schema deletion guard", () => {
    const bindingConsumers: Pick<Blueprint, "pages" | "roles" | "workflows"> = {
      pages: [{
        id: "customer-page",
        title: "Klienci",
        path: "/klienci",
        root: {
          id: "customer-page-root",
          type: "page",
          children: [
            { id: "customer-form", type: "form", props: { entity: "klient", fields: [] } },
            {
              id: "run-workflow",
              type: "button",
              props: {
                workflow_bindings: {
                  customer_name: { form_id: "customer-form", field: "email" },
                },
              },
            },
          ],
        },
      }],
      roles: [],
      workflows: [],
    };

    const plan = planFieldRemoval("klient", 1, [client], [client], bindingConsumers);

    expect(plan.canConfirm).toBe(false);
    expect(plan.references).toContain(
      "Strona Klienci · button (run-workflow) · workflow_bindings.customer_name",
    );
  });

  it("follows query and loop variables to find workflow field references", () => {
    const plan = planFieldRemoval("klient", 0, [client, order], [client, order], queryLoopConsumers);
    expect(plan.canConfirm).toBe(false);
    expect(plan.references).toContain(
      "Workflow Raport klientów · kroki[2].steps[0].value → variables.customer.nazwa",
    );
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
