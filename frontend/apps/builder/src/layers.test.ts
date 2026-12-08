import { describe, expect, it } from "vitest";

import { isLayerLocked, loadLayerState, omitHiddenLayers, saveLayerState } from "./layers";

const root = {
  id: "root", type: "page", children: [
    { id: "panel", type: "container", children: [{ id: "field", type: "text" }] },
    { id: "footer", type: "text" },
  ],
};

function memoryStorage() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
  };
}

describe("Builder layer preferences", () => {
  it("round-trips layer state per project and page", () => {
    const storage = memoryStorage();
    saveLayerState("project 1", "home", { hiddenIds: ["footer"], lockedIds: ["panel"] }, storage);
    expect(loadLayerState("project 1", "home", storage)).toEqual({
      hiddenIds: ["footer"], lockedIds: ["panel"],
    });
    expect(loadLayerState("project 2", "home", storage)).toEqual({ hiddenIds: [], lockedIds: [] });
  });

  it("treats a locked container as locking its descendants", () => {
    expect(isLayerLocked(root, "field", new Set(["panel"]))).toBe(true);
    expect(isLayerLocked(root, "footer", new Set(["panel"]))).toBe(false);
  });

  it("omits hidden nodes from the editor tree without mutating the Blueprint", () => {
    const filtered = omitHiddenLayers(root, new Set(["panel"]));
    expect(filtered.children?.map((node) => node.id)).toEqual(["footer"]);
    expect(root.children).toHaveLength(2);
  });
});
