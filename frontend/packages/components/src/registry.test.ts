import { describe, expect, it } from "vitest";

import { createBuiltinRegistry } from "./builtin";
import { ComponentRegistry, type ComponentDefinition } from "./registry";

const button: ComponentDefinition = {
  type: "button",
  label: "Przycisk",
  container: false,
  props: {
    text: { type: "string", label: "Tekst", default: "Zapisz" },
  },
};

describe("ComponentRegistry", () => {
  it("rejestruje i zwraca komponent", () => {
    const registry = new ComponentRegistry();
    registry.register(button);
    expect(registry.has("button")).toBe(true);
    expect(registry.get("button")).toEqual(button);
  });

  it("zwraca undefined dla nieznanego typu", () => {
    const registry = new ComponentRegistry();
    expect(registry.get("nie-ma")).toBeUndefined();
  });

  it("odrzuca podwójną rejestrację", () => {
    const registry = new ComponentRegistry();
    registry.register(button);
    expect(() => registry.register(button)).toThrow();
  });

  it("odrzuca enum bez listy options", () => {
    const registry = new ComponentRegistry();
    expect(() =>
      registry.register({
        type: "x",
        label: "X",
        container: false,
        props: { kind: { type: "enum", label: "Rodzaj" } },
      }),
    ).toThrow();
  });

  it("zwraca wartości domyślne właściwości", () => {
    const registry = new ComponentRegistry();
    registry.register(button);
    expect(registry.defaultProps("button")).toEqual({ text: "Zapisz" });
    expect(registry.defaultProps("nie-ma")).toEqual({});
  });
});

describe("wbudowany katalog", () => {
  it("zawiera podstawowe komponenty", () => {
    const registry = createBuiltinRegistry();
    for (const type of ["page", "container", "card", "text", "button", "table", "form", "chart", "stat"]) {
      expect(registry.has(type), type).toBe(true);
    }
  });

  it("oznacza kontenery", () => {
    const registry = createBuiltinRegistry();
    expect(registry.get("card")?.container).toBe(true);
    expect(registry.get("table")?.container).toBe(false);
  });
});
