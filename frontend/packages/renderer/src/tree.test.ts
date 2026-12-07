import { ComponentRegistry } from "@business-studio/components";
import { describe, expect, it } from "vitest";

import { checkTree } from "./tree";

function makeRegistry(): ComponentRegistry {
  const registry = new ComponentRegistry();
  registry.register({ type: "container", label: "Kontener", container: true, props: {} });
  registry.register({ type: "button", label: "Przycisk", container: false, props: {} });
  return registry;
}

describe("checkTree", () => {
  it("akceptuje poprawne drzewo", () => {
    const root = {
      id: "root",
      type: "container",
      children: [{ id: "b1", type: "button" }],
    };
    expect(checkTree(makeRegistry(), root)).toEqual([]);
  });

  it("zgłasza nieznany typ komponentu", () => {
    const root = { id: "root", type: "container", children: [{ id: "x", type: "nieznany" }] };
    const problems = checkTree(makeRegistry(), root);
    expect(problems).toHaveLength(1);
    expect(problems[0]?.nodeId).toBe("x");
  });

  it("zgłasza dzieci w komponencie, który nie jest kontenerem", () => {
    const root = { id: "b1", type: "button", children: [{ id: "b2", type: "button" }] };
    const problems = checkTree(makeRegistry(), root);
    expect(problems.map((p) => p.nodeId)).toEqual(["b1"]);
  });
});
