import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { installConfiguration, ModuleCatalogPanel, PreservedCustomizationList } from "./ModuleCatalogPanel";
import type { ModuleCatalogEntry, ModuleManifest } from "./modules";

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
  it("explains exactly which client customizations survive a module upgrade", () => {
    const markup = renderToStaticMarkup(
      <PreservedCustomizationList changes={{
        pages: ["contacts"],
        entities: [{
          name: "contact",
          custom_fields: ["notes"],
          customized_field_labels: ["name"],
          customized_properties: ["label"],
          field_order_preserved: true,
        }],
      }} />,
    );

    expect(markup).toContain("Zachowane dostosowania klienta");
    expect(markup).toContain("zmiany manifestu na tej stronie nie zostaną zastosowane");
    expect(markup).toContain("pola własne: notes");
    expect(markup).toContain("etykiety pól: name");
    expect(markup).toContain("nazwa encji");
    expect(markup).toContain("kolejność pól");
  });

  it("explains how trusted manifests are added to an empty catalog", () => {
    const markup = renderToStaticMarkup(
      <ModuleCatalogPanel initialCatalog={{ runtime_version: "0.2.0", modules: [] }} />,
    );

    expect(markup).toContain("Brak gotowych modułów");
    expect(markup).toContain("Katalog nie pokazuje przykładowych atrap");
    expect(markup).toContain("Dodaj zaufany manifest modułu");
  });

  it("shows verified manifest details and requires a saved project before installation", () => {
    const markup = renderToStaticMarkup(
      <ModuleCatalogPanel initialCatalog={{ runtime_version: "0.2.0", modules: [manifest] }} />,
    );

    expect(markup).toContain("CRM dla firmy usługowej");
    expect(markup).toContain("business.crm");
    expect(markup).toContain("Sprawdź plan");
    expect(markup).toContain("Otwórz lub utwórz zapisany projekt");
    expect(markup).not.toContain("Dodaj moduł do projektu");
  });

  it("shows installation scope without promising client-data or production changes", () => {
    const markup = renderToStaticMarkup(
      <ModuleCatalogPanel
        initialCatalog={{ runtime_version: "0.2.0", modules: [manifest] }}
        activeProject={{ id: "project-1", name: "CRM klienta", revision: 3 }}
        canInstall
        onInstall={async () => true}
      />,
    );

    expect(markup).toContain("rewizja 3");
    expect(markup).toContain("Instalacja tworzy nową rewizję szkicu.");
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

  it("offers an upgrade only for the newest version newer than the project pin", () => {
    const newer: ModuleCatalogEntry = {
      ...manifest,
      manifest: { ...manifest.manifest, version: "1.1.0" },
    };
    const markup = renderToStaticMarkup(
      <ModuleCatalogPanel
        initialCatalog={{ runtime_version: "0.2.0", modules: [manifest, newer] }}
        activeProject={{ id: "project-1", name: "CRM klienta", revision: 3 }}
        installedModules={[{
          id: "business.crm",
          version: "1.0.0",
          manifest_sha256: "a".repeat(64),
          configuration: {},
        }]}
        canInstall
        onInstall={async () => true}
        onUpgrade={async () => undefined}
      />,
    );

    expect(markup).toContain("Aktualizuj z 1.0.0");
    expect(markup).toContain("1.1.0");
  });

  it("offers configuration for an installed module with declared settings", () => {
    const configurable = {
      ...manifest,
      manifest: {
        ...manifest.manifest,
        configuration: {
          region: {
            type: "enum" as const,
            label: "Region",
            required: true,
            default: null,
            options: ["pl", "eu"],
            min: null,
            max: null,
            max_length: null,
          },
        },
      },
    };
    const markup = renderToStaticMarkup(
      <ModuleCatalogPanel
        initialCatalog={{ runtime_version: "0.2.0", modules: [configurable] }}
        activeProject={{ id: "project-1", name: "CRM klienta", revision: 3 }}
        installedModules={[{
          id: "business.crm",
          version: "1.0.0",
          manifest_sha256: "a".repeat(64),
          configuration: { region: "pl" },
        }]}
        canInstall
        onConfigure={async () => undefined}
      />,
    );

    expect(markup).toContain("Konfiguruj moduł");
  });

  it("shows Runtime activation controls for an installed pinned module", () => {
    const markup = renderToStaticMarkup(
      <ModuleCatalogPanel
        initialCatalog={{ runtime_version: "0.2.0", modules: [manifest] }}
        activeProject={{ id: "project-1", name: "CRM klienta", revision: 3 }}
        installedModules={[{
          id: "business.crm",
          version: "1.0.0",
          manifest_sha256: "a".repeat(64),
          configuration: {},
          contributions: { entities: ["client"], pages: [], roles: [], workflows: [] },
        }]}
        canInstall
        onActivation={async () => undefined}
      />,
    );

    expect(markup).toContain("Runtime: moduł aktywny");
    expect(markup).toContain("Wyłącz moduł");
  });

  it("offers data-preserving detachment for an active installed module", () => {
    const markup = renderToStaticMarkup(
      <ModuleCatalogPanel
        initialCatalog={{ runtime_version: "0.2.0", modules: [manifest] }}
        activeProject={{ id: "project-1", name: "CRM klienta", revision: 3 }}
        installedModules={[{
          id: "business.crm",
          version: "1.0.0",
          manifest_sha256: "a".repeat(64),
          configuration: {},
          contributions: { entities: ["client"], pages: [], roles: [], workflows: [] },
        }]}
        onDetach={async () => undefined}
      />,
    );

    expect(markup).toContain("Odłącz moduł");
  });
});

describe("installConfiguration", () => {
  const field = (label: string, required: boolean, type: "text" | "integer" = "text") => ({
    type, label, required, default: null, options: [], min: null, max: null, max_length: null,
  });
  const manifest = (id: string, configuration: ModuleManifest["configuration"]) => ({
    manifest_version: 1, id, version: "1.0.0", name: id, description: "", category: "testing", icon: "",
    compatibility: { min_version: "0.2.0", max_version: null }, dependencies: [], configuration,
    api_resources: [], required_capabilities: [], exports: { entities: [], pages: [], roles: [], workflows: [] },
  }) as unknown as ModuleManifest;
  const base = manifest("e2e.base", { company: field("Nazwa działu", true) });
  const addon = manifest("e2e.addon", { days: field("Dni", false, "integer") });
  const plan = { install_order: [{ id: "e2e.base", version: "1.0.0" }, { id: "e2e.addon", version: "1.0.0" }] };

  it("skips a dependency already pinned in the project, even with a required setting", () => {
    expect(installConfiguration(plan, [base, addon], [{ id: "e2e.base" }], { "e2e.addon": { days: "5" } }))
      .toEqual({ "e2e.addon": { days: 5 } });
  });

  it("reports a missing required setting of a new module by its label", () => {
    expect(() => installConfiguration(plan, [base, addon], [], {})).toThrow("Uzupełnij wymagane ustawienie: Nazwa działu.");
  });

  it("keeps the default of an untouched required setting but refuses one the user cleared (#255)", () => {
    const titled = manifest("e2e.titled", { title: { ...field("Nagłówek", true), default: "Pulpit" } });
    const single = { install_order: [{ id: "e2e.titled", version: "1.0.0" }] };
    expect(installConfiguration(single, [titled], [], {})).toEqual({});
    expect(installConfiguration(single, [titled], [], { "e2e.titled": { title: "Serwis" } }))
      .toEqual({ "e2e.titled": { title: "Serwis" } });
    expect(() => installConfiguration(single, [titled], [], { "e2e.titled": { title: "" } }))
      .toThrow("Uzupełnij wymagane ustawienie: Nagłówek.");
  });
});
