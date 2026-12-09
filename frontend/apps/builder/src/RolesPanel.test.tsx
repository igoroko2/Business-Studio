import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Entity, Role } from "@business-studio/renderer";

import { RolesPanel } from "./RolesPanel";

const entities: Entity[] = [{ name: "klienci", label: "Klienci", fields: [] }];
const admin: Role = { name: "admin", label: "Administrator", admin: true, pages: null };

function render(scope: "all" | "own") {
  const staff: Role = {
    name: "pracownik",
    label: "Pracownik",
    permissions: [{ entity: "klienci", actions: ["read", "create"], scope }],
    pages: null,
  };
  return renderToStaticMarkup(
    <RolesPanel roles={[admin, staff]} entities={entities} pages={[]} workflows={[]} onChange={() => undefined} />,
  );
}

describe("RolesPanel own scope notice", () => {
  it("explains that current deployment tokens do not identify individual users", () => {
    const markup = render("own");

    expect(markup).toContain("Zakres filtruje rekordy po polu <code>created_by</code>.");
    expect(markup).toContain("nie zapewnia to identyfikacji poszczególnych osób.");
  });

  it("shows no identity warning for all-record access", () => {
    expect(render("all")).not.toContain("nie zapewnia to identyfikacji poszczególnych osób.");
  });
});
