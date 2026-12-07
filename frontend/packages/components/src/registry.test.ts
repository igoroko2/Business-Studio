import { describe, expect, it } from "vitest";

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

  it("listuje zarejestrowane komponenty", () => {
    const registry = new ComponentRegistry();
    registry.register(button);
    registry.register({ ...button, type: "container", container: true });
    expect(registry.list().map((c) => c.type)).toEqual(["button", "container"]);
  });
});
