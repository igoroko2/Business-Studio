import { afterEach, describe, expect, it, vi } from "vitest";

import {
  fetchModuleInstallPlan,
  filterModuleCatalog,
  type ModuleCatalogEntry,
} from "./modules";

const modules: ModuleCatalogEntry[] = [
  {
    manifest: {
      manifest_version: 1,
      id: "business.crm",
      version: "1.2.0",
      name: "CRM Łódź",
      description: "Kontakty i szanse sprzedaży",
      category: "sales",
      icon: "users",
      compatibility: { min_version: "0.2.0", max_version: null },
      dependencies: [],
      configuration: {},
      api_resources: [],
      required_capabilities: [],
      exports: { entities: [], pages: [], roles: [], workflows: [] },
    },
    installable: true,
    unavailable_reason: null,
  },
  {
    manifest: {
      manifest_version: 1,
      id: "business.inventory",
      version: "1.0.0",
      name: "Magazyn",
      description: "Produkty i stany magazynowe",
      category: "operations",
      icon: "inventory",
      compatibility: { min_version: "0.2.0", max_version: null },
      dependencies: [],
      configuration: {},
      api_resources: [],
      required_capabilities: [],
      exports: { entities: [], pages: [], roles: [], workflows: [] },
    },
    installable: false,
    unavailable_reason: "Niezgodny Runtime",
  },
];

afterEach(() => vi.unstubAllGlobals());

describe("module catalog helpers", () => {
  it("searches Polish text without diacritics and filters by category", () => {
    expect(filterModuleCatalog(modules, "lodz", "all")).toHaveLength(1);
    expect(filterModuleCatalog(modules, "stany", "operations")[0]?.manifest.id)
      .toBe("business.inventory");
    expect(filterModuleCatalog(modules, "crm", "operations")).toEqual([]);
  });

  it("encodes module identifiers and versions when requesting a plan", async () => {
    const fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        module_id: "business.crm",
        version: "1.0.0+build.2",
        install_order: [{ id: "business.crm", version: "1.0.0+build.2" }],
        changes_data: false,
      }),
    });
    vi.stubGlobal("fetch", fetch);

    const plan = await fetchModuleInstallPlan("business.crm", "1.0.0+build.2");

    expect(fetch).toHaveBeenCalledWith(
      "/api/modules/business.crm/1.0.0%2Bbuild.2/install-plan",
      expect.objectContaining({ signal: undefined }),
    );
    expect(plan.changes_data).toBe(false);
  });

  it("shows server errors returned while checking a plan", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: false,
      status: 409,
      json: async () => ({ detail: "Konflikt wersji zależności." }),
    }));

    await expect(fetchModuleInstallPlan("business.crm", "1.0.0"))
      .rejects.toThrow("Konflikt wersji zależności.");
  });
});
