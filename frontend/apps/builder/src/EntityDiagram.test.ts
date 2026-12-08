import { describe, expect, it } from "vitest";

import { layoutEntities } from "./EntityDiagram";

describe("entity relationship diagram layout", () => {
  it("places entities in a two-column diagram with enough height", () => {
    const entities = Array.from({ length: 5 }, (_, index) => ({
      name: `entity_${index}`,
      label: `Entity ${index}`,
      fields: [{ name: "name", label: "Name", type: "text" as const }],
    }));
    const layout = layoutEntities(entities);
    expect(layout.width).toBe(520);
    expect(layout.height).toBeGreaterThan(layout.nodes[4]!.y);
    expect(layout.nodes[0]!.column).toBe(0);
    expect(layout.nodes[1]!.column).toBe(1);
    expect(layout.nodes[2]!.y).toBe(layout.nodes[0]!.y + 142);
  });

  it("uses a minimum readable canvas when the model is empty", () => {
    expect(layoutEntities([])).toMatchObject({ width: 520, height: 108, nodes: [] });
  });
});
