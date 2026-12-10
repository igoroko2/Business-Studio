import { describe, expect, it } from "vitest";

import { previewRoleOptions } from "./preview-roles";

describe("previewRoleOptions", () => {
  it("shows display names and keeps identifiers as values", () => {
    expect(previewRoleOptions([
      { name: "admin", label: "Administrator", admin: true },
      { name: "rola_2", label: "Przeglądający" },
    ])).toEqual([
      { value: "admin", label: "Administrator" },
      { value: "rola_2", label: "Przeglądający" },
    ]);
  });

  it("adds the identifier when a display name is empty or shared", () => {
    expect(previewRoleOptions([
      { name: "rola_2", label: "Nowa rola" },
      { name: "rola_3", label: " Nowa rola " },
      { name: "rola_4", label: "  " },
    ])).toEqual([
      { value: "rola_2", label: "Nowa rola (rola_2)" },
      { value: "rola_3", label: "Nowa rola (rola_3)" },
      { value: "rola_4", label: "rola_4" },
    ]);
  });
});
