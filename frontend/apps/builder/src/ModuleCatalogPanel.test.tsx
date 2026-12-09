import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ModuleCatalogPanel } from "./ModuleCatalogPanel";
import type { ModuleCatalogEntry } from "./modules";

const manifest: ModuleCatalogEntry = {
  manifest: {
    manifest_version: 1,
    id: "business.crm",
    version: "1.0.0",
    name: "CRM dla firmy usługowej",
    description: "Klienci, kontakty i zadania.",
    category: "sales",
    icon: "users",
    compatibility: { min_version: "0.2.0", max_version: null },
    dependencies: [],
    configuration: {},
    api_resources: [],
    required_capabilities: [],
    exports: { entities: [{ name: "client" }], pages: [], roles: [], workflows: [] },
  },
  installable: true,
  unavailable_reason: null,
};

describe("ModuleCatalogPanel", () => {
  it("explains why an empty trusted catalog has no ready-made modules", () => {
    const markup = renderToStaticMarkup(
      <ModuleCatalogPanel initialCatalog={{ runtime_version: "0.2.0", modules: [] }} />,
    );

    expect(markup).toContain("Brak gotowych modułów");
    expect(markup).toContain("Pierwszym modułem referencyjnym będzie CRM");
    expect(markup).toContain("Katalog nie pokazuje przykładowych atrap");
  });

  it("shows verified manifest details and only a read-only plan action", () => {
    const markup = renderToStaticMarkup(
      <ModuleCatalogPanel initialCatalog={{ runtime_version: "0.2.0", modules: [manifest] }} />,
    );

    expect(markup).toContain("CRM dla firmy usługowej");
    expect(markup).toContain("business.crm");
    expect(markup).toContain("Sprawdź plan");
    expect(markup).toContain("Instalacja modułów do projektu będzie dostępna");
    expect(markup).not.toContain(">Instaluj</button>");
  });

  it("clearly explains when Runtime compatibility blocks a module", () => {
    const unavailable = {
      ...manifest,
      installable: false,
      unavailable_reason: "Wymaga nowszego Runtime.",
    };
    const markup = renderToStaticMarkup(
      <ModuleCatalogPanel initialCatalog={{ runtime_version: "0.2.0", modules: [unavailable] }} />,
    );

    expect(markup).toContain("Wymaga nowszego Runtime.");
    expect(markup).toContain('disabled=""');
  });
});
