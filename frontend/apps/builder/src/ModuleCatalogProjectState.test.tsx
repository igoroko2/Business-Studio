import { beforeEach, describe, expect, it, vi } from "vitest";

const hooks = vi.hoisted(() => ({
  useEffect: vi.fn(),
  useMemo: vi.fn(),
  useState: vi.fn(),
}));

vi.mock("react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react")>();
  return {
    ...actual,
    useEffect: hooks.useEffect,
    useMemo: hooks.useMemo,
    useState: hooks.useState,
  };
});

import { ModuleCatalogPanel } from "./ModuleCatalogPanel";

describe("ModuleCatalogPanel project state boundary", () => {
  beforeEach(() => {
    hooks.useEffect.mockImplementation(() => undefined);
    hooks.useMemo.mockImplementation((factory) => factory());
    hooks.useState.mockImplementation((initialValue) => [initialValue, vi.fn()]);
  });

  it("keys the stateful panel to the active project when switching projects", () => {
    const catalog = { runtime_version: "0.2.0", modules: [] };
    const projectA = ModuleCatalogPanel({
      initialCatalog: catalog,
      activeProject: { id: "project-a", name: "Projekt A", revision: 1 },
    });
    const projectB = ModuleCatalogPanel({
      initialCatalog: catalog,
      activeProject: { id: "project-b", name: "Projekt B", revision: 4 },
    });
    const noProject = ModuleCatalogPanel({ initialCatalog: catalog, activeProject: null });

    expect(projectA.type).toBe(projectB.type);
    expect(projectA.key).toBe("project:project-a");
    expect(projectB.key).toBe("project:project-b");
    expect(projectA.key).not.toBe(projectB.key);
    expect(noProject.key).toBe("project:none");
  });
});
