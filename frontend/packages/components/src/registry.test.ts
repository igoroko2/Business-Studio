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

  it("sprawdza granice właściwości liczbowych", () => {
    const registry = new ComponentRegistry();
    expect(() => registry.register({
      type: "x",
      label: "X",
      container: false,
      props: { size: { type: "number", label: "Rozmiar", min: 1, max: 4, default: 5 } },
    })).toThrow("wartość domyślna jest poza zakresem");
  });

  it("sprawdza ograniczenia typów pól i odrzuca błędne metadane", () => {
    const registry = new ComponentRegistry();
    registry.register({
      type: "chart",
      label: "Wykres",
      container: false,
      props: { value_field: { type: "field", label: "Wartość", field_types: ["integer", "decimal"] } },
    });
    expect(registry.get("chart")?.props.value_field?.field_types).toEqual(["integer", "decimal"]);
    expect(() => registry.register({
      type: "bad",
      label: "Błędny",
      container: false,
      props: { value_field: { type: "field", label: "Wartość", field_types: [{ invalid: true }] as unknown as string[] } },
    })).toThrow("field_types");
  });
});

describe("wbudowany katalog", () => {
  it("zawiera podstawowe komponenty", () => {
    const registry = createBuiltinRegistry();
    for (const type of ["page", "container", "card", "text", "button", "table", "form", "chart", "report", "stat", "date_filter", "global_select_filter"]) {
      expect(registry.has(type), type).toBe(true);
    }
  });

  it("oznacza kontenery", () => {
    const registry = createBuiltinRegistry();
    expect(registry.get("card")?.container).toBe(true);
    expect(registry.get("table")?.container).toBe(false);
  });

  it("udostępnia właściwości działania i grupy z rejestru", () => {
    const registry = createBuiltinRegistry();
    expect(registry.get("button")?.props["workflow_id"]?.type).toBe("workflow");
    expect(registry.get("button")?.props["workflow_bindings"]?.type).toBe("workflow_bindings");
    expect(registry.get("form")?.props["workflow_defaults"]?.type).toBe("workflow_defaults");
    expect(registry.get("table")?.props["filter_field"]?.group).toBe("Dane");
    expect(registry.get("table")?.props["filter_required"]?.type).toBe("boolean");
    expect(registry.get("chart")?.props["value_field"]?.field_types).toEqual(["integer", "decimal"]);
    expect(registry.get("chart")?.props["kind"]?.options).toEqual(["bar", "line", "area", "pie", "donut", "progress", "stacked", "funnel", "combo"]);
    expect(registry.get("chart")?.props["target_value"]).toMatchObject({ default: 100, min: 0.000001, max: 1000000000000 });
    expect(registry.get("chart")?.props["aggregate"]?.options).toEqual(["count", "sum", "avg", "min", "max"]);
    expect(registry.get("chart")?.props["analytics_filters"]?.type).toBe("analytics_filters");
    expect(registry.get("chart")?.props["number_format"]?.options).toEqual(["number", "currency"]);
    expect(registry.get("chart")?.props["number_format"]?.group).toBe("Wygląd");
    expect(registry.get("chart")?.props["number_locale"]?.default).toBe("pl-PL");
    expect(registry.get("report")?.props["currency_code"]?.options).toEqual(["PLN", "EUR", "USD", "GBP"]);
    // A new bar chart must not carry a combo-only line metric that blocks validation.
    expect(registry.defaultProps("chart")).not.toHaveProperty("line_aggregate");
    expect(registry.get("stat")?.props["number_format"]?.default).toBe("number");
    expect(registry.get("stat")?.props["analytics_filters"]?.type).toBe("analytics_filters");
    expect(registry.get("stat")?.props["comparison_enabled"]?.default).toBe(false);
    expect(registry.get("stat")?.props["comparison_date_field"]?.field_types).toEqual(["date", "datetime"]);
    expect(registry.get("chart")?.props["global_date_field"]?.field_types).toEqual(["date"]);
    expect(registry.get("stat")?.props["global_date_field"]?.field_types).toEqual(["date"]);
    expect(registry.get("table")?.props["global_date_field"]?.field_types).toEqual(["date"]);
    expect(registry.get("table")?.props["global_filter_id"]?.group).toBe("Dane");
    expect(registry.get("chart")?.props["global_filter_id"]?.group).toBe("Dane");
    expect(registry.get("report")?.props["group_by"]?.field_types).toEqual(["text", "integer", "boolean", "date", "email", "phone", "enum"]);
    expect(registry.get("report")?.props["series_field"]?.field_types).toEqual(["text", "integer", "boolean", "date", "email", "phone", "enum"]);
    expect(registry.get("report")?.props["sort_by"]).toMatchObject({ default: "group", options: ["group", "value"] });
    expect(registry.get("report")?.props["sort_direction"]).toMatchObject({ default: "asc", options: ["asc", "desc"] });
    expect(registry.get("report")?.props["show_total"]).toMatchObject({ type: "boolean", default: false });
    expect(registry.get("report")?.props["analytics_filters"]?.type).toBe("analytics_filters");
    expect(registry.get("report")?.props["aggregate"]?.default).toBe("count");
    expect(registry.get("stat")?.props["global_filter_id"]?.group).toBe("Dane");
    expect(registry.get("date_filter")?.container).toBe(false);
    expect(registry.get("global_select_filter")?.container).toBe(false);
    expect(registry.get("global_select_filter")?.props["field"]?.field_types).toEqual(["enum", "boolean", "relation"]);
  });
});
