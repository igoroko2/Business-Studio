import { describe, expect, it } from "vitest";

import {
  DEFAULT_BUILDER_PREFERENCES,
  loadBuilderPreferences,
  saveBuilderPreferences,
} from "./preferences";

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
    clear: () => values.clear(),
    key: (index) => [...values.keys()][index] ?? null,
    get length() { return values.size; },
  };
}

describe("Builder preferences", () => {
  it("returns usable defaults when there is no saved layout", () => {
    expect(loadBuilderPreferences(memoryStorage())).toEqual(DEFAULT_BUILDER_PREFERENCES);
  });

  it("persists theme, active tool and panel layout", () => {
    const storage = memoryStorage();
    const preferences = {
      ...DEFAULT_BUILDER_PREFERENCES,
      mode: "workflows" as const,
      theme: "dark" as const,
      leftPanelWidth: 340,
      inspectorWidth: 390,
      leftPanelCollapsed: true,
      snapToGrid: false,
      viewport: "mobile" as const,
    };
    saveBuilderPreferences(preferences, storage);
    expect(loadBuilderPreferences(storage)).toEqual(preferences);
  });

  it("defaults unknown viewport sizes to desktop", () => {
    const storage = memoryStorage();
    storage.setItem("business-studio.builder-preferences.v1", JSON.stringify({ viewport: "watch" }));
    expect(loadBuilderPreferences(storage).viewport).toBe("desktop");
  });

  it("restores the permissions tool", () => {
    const storage = memoryStorage();
    saveBuilderPreferences({ ...DEFAULT_BUILDER_PREFERENCES, mode: "permissions" }, storage);
    expect(loadBuilderPreferences(storage).mode).toBe("permissions");
  });

  it("restores the client theme designer", () => {
    const storage = memoryStorage();
    saveBuilderPreferences({ ...DEFAULT_BUILDER_PREFERENCES, mode: "theme" }, storage);
    expect(loadBuilderPreferences(storage).mode).toBe("theme");
  });

  it("restores the module catalog tool", () => {
    const storage = memoryStorage();
    saveBuilderPreferences({ ...DEFAULT_BUILDER_PREFERENCES, mode: "modules" }, storage);
    expect(loadBuilderPreferences(storage).mode).toBe("modules");
  });

  it("restores the release manager", () => {
    const storage = memoryStorage();
    saveBuilderPreferences({ ...DEFAULT_BUILDER_PREFERENCES, mode: "releases" }, storage);
    expect(loadBuilderPreferences(storage).mode).toBe("releases");
  });

  it("restores the connections tool", () => {
    const storage = memoryStorage();
    saveBuilderPreferences({ ...DEFAULT_BUILDER_PREFERENCES, mode: "connections" }, storage);
    expect(loadBuilderPreferences(storage).mode).toBe("connections");
  });

  it("clamps invalid panel widths and falls back on malformed stored data", () => {
    const storage = memoryStorage();
    storage.setItem("business-studio.builder-preferences.v1", JSON.stringify({
      leftPanelWidth: 900,
      inspectorWidth: -30,
      canvasZoom: 200,
      theme: "sepia",
      mode: "future-tool",
    }));
    expect(loadBuilderPreferences(storage)).toMatchObject({
      leftPanelWidth: 460,
      inspectorWidth: 240,
      canvasZoom: 150,
      theme: "light",
      mode: "pages",
    });
    storage.setItem("business-studio.builder-preferences.v1", "{");
    expect(loadBuilderPreferences(storage)).toEqual(DEFAULT_BUILDER_PREFERENCES);
  });
});
