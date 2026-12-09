import { describe, expect, it } from "vitest";

import type { Entity, Role } from "@business-studio/renderer";
import {
  defaultImportMapping,
  importFileFormat,
  importColumns,
  importMappingIsUsable,
  transferCapabilities,
} from "./data-transfer";

const entity: Entity = {
  name: "customer",
  label: "Klient",
  label_plural: "Klienci",
  fields: [
    { name: "name", label: "Nazwa", type: "text", required: true, unique: false },
    { name: "email", label: "E-mail", type: "email", required: false, unique: true },
  ],
};

describe("Runtime data transfer helpers", () => {
  it("parses quoted CSV headers and strips a UTF-8 BOM", () => {
    expect(importColumns('\uFEFF"Full, legal name",email\r\n', "csv")).toEqual([
      "Full, legal name",
      "email",
    ]);
  });

  it("reads JSON field names across records and rejects malformed rows", () => {
    expect(importColumns('[{"name":"A"},{"email":"a@example.com"}]', "json")).toEqual([
      "name",
      "email",
    ]);
    expect(() => importColumns('[1]', "json")).toThrow("obiektem");
  });

  it("maps exact field names and rejects duplicate targets", () => {
    expect(defaultImportMapping(["name", "email", "unknown"], entity)).toEqual({
      name: "name",
      email: "email",
      unknown: "",
    });
    expect(importMappingIsUsable({ a: "name", b: "email" })).toBe(true);
    expect(importMappingIsUsable({ a: "name", b: "name" })).toBe(false);
  });

  it("accepts only CSV and JSON files within the request size limit", () => {
    expect(importFileFormat("customers.CSV", 1024)).toBe("csv");
    expect(importFileFormat("customers.json", 1024)).toBe("json");
    expect(importFileFormat("customers.xlsx", 1024)).toBe("xlsx");
    expect(() => importFileFormat("customers.xlsm", 1024)).toThrow("CSV lub JSON");
    expect(() => importFileFormat("customers.csv", 2 * 1024 * 1024 + 1)).toThrow("2 MiB");
  });

  it("shows only operations allowed by the active role", () => {
    const owner: Role = {
      name: "owner",
      label: "Właściciel",
      admin: false,
      pages: [],
      permissions: [{ entity: "customer", actions: ["read"], scope: "own" }],
    };
    expect(transferCapabilities(owner, entity)).toEqual({ canExport: true, canImport: false });
  });
});
