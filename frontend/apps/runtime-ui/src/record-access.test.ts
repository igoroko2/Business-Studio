import { describe, expect, it } from "vitest";

import { roleCanWriteRecords } from "./record-access";

describe("roleCanWriteRecords", () => {
  it("allows every write for administrators", () => {
    const admin = { name: "admin", label: "Administrator", admin: true, permissions: [] };
    expect(roleCanWriteRecords(admin, "klient", "create")).toBe(true);
    expect(roleCanWriteRecords(admin, "klient", "delete")).toBe(true);
  });

  it("follows the role's actions for the given entity only", () => {
    const role = {
      name: "rola_2",
      label: "Handlowiec",
      permissions: [
        { entity: "klient", actions: ["read" as const, "update" as const], scope: "own" as const },
        { entity: "oferta", actions: ["create" as const] },
      ],
    };
    expect(roleCanWriteRecords(role, "klient", "update")).toBe(true);
    expect(roleCanWriteRecords(role, "klient", "create")).toBe(false);
    expect(roleCanWriteRecords(role, "klient", "delete")).toBe(false);
    expect(roleCanWriteRecords(role, "oferta", "create")).toBe(true);
    expect(roleCanWriteRecords(role, "faktura", "create")).toBe(false);
  });
});
