import { describe, expect, it } from "vitest";

import type { Entity } from "@business-studio/renderer";
import { clearedEntityBindings, fieldOptionLabel, getEntityBindingDefaults, tableFilterFieldDefaults, tableFilterSupportsContains } from "./bindings";

const entity: Entity = {
  name: "klient",
  label: "Klient",
  fields: [
    { name: "nazwa", label: "Nazwa", type: "text" },
    { name: "status", label: "Status", type: "enum" },
    { name: "wartosc", label: "Wartość", type: "decimal" },
    { name: "opiekun", label: "Opiekun", type: "relation", target: "uzytkownik" },
    { name: "notatki", label: "Notatki", type: "long_text" },
    { name: "aktywny", label: "Aktywny", type: "boolean" },
    { name: "tagi", label: "Tagi", type: "tags" },
  ],
};

describe("powiązania danych", () => {
  it("pokazuje etykietę, nazwę techniczną, typ i cel relacji", () => {
    expect(fieldOptionLabel(entity.fields[3]!)).toBe("Opiekun · opiekun · Relacja → uzytkownik");
  });

  it("ustawia domyślne pola tabeli, formularza, wykresu i wskaźnika", () => {
    expect(getEntityBindingDefaults("table", entity)).toMatchObject({
      entity: "klient",
      columns: ["nazwa", "status", "wartosc", "opiekun", "notatki"],
      filter_field: "nazwa",
      filter_operator: "contains",
      filter_value: "",
      filter_interactive: false,
      global_date_field: undefined,
      global_filter_id: undefined,
    });
    expect(getEntityBindingDefaults("form", entity)).toMatchObject({
      entity: "klient",
      fields: entity.fields.map((field) => field.name),
    });
    expect(getEntityBindingDefaults("chart", entity)).toMatchObject({
      entity: "klient",
      group_by: "nazwa",
      value_field: "wartosc",
      aggregate: "sum",
      global_date_field: undefined,
      global_filter_id: undefined,
    });
    expect(getEntityBindingDefaults("report", entity)).toMatchObject({
      entity: "klient",
      group_by: "nazwa",
      value_field: "wartosc",
      aggregate: "sum",
      analytics_filters: [],
      global_date_field: undefined,
      global_filter_id: undefined,
    });
    expect(getEntityBindingDefaults("stat", entity)).toMatchObject({
      entity: "klient",
      value_field: "wartosc",
      global_date_field: undefined,
      global_filter_id: undefined,
    });
    expect(getEntityBindingDefaults("global_select_filter", entity)).toEqual({ entity: "klient", field: undefined });
    expect(getEntityBindingDefaults("stat", {
      ...entity,
      fields: [...entity.fields, { name: "utworzono", label: "Utworzono", type: "datetime" }],
    })).toMatchObject({ comparison_date_field: "utworzono" });
  });

  it("ustawia liczenie rekordów, gdy encja nie ma pól liczbowych", () => {
    expect(getEntityBindingDefaults("chart", {
      name: "statusy",
      label: "Statusy",
      fields: [{ name: "status", label: "Status", type: "text" }],
    })).toMatchObject({ aggregate: "count", value_field: undefined });
  });

  it("czyści wszystkie powiązania zależne od usuniętej encji", () => {
    expect(clearedEntityBindings("table")).toEqual({
      entity: undefined,
      columns: undefined,
      filter_field: undefined,
      filter_value: undefined,
      filter_interactive: false,
      sort_field: undefined,
      global_date_field: undefined,
      global_filter_id: undefined,
    });
    expect(clearedEntityBindings("chart")).toMatchObject({
      entity: undefined,
      group_by: undefined,
      value_field: undefined,
      aggregate: undefined,
    });
    expect(clearedEntityBindings("report")).toMatchObject({
      entity: undefined,
      group_by: undefined,
      value_field: undefined,
      aggregate: undefined,
      analytics_filters: [],
      global_date_field: undefined,
      global_filter_id: undefined,
    });
    expect(clearedEntityBindings("stat")).toMatchObject({
      entity: undefined,
      comparison_date_field: undefined,
      global_date_field: undefined,
      global_filter_id: undefined,
    });
    expect(clearedEntityBindings("global_select_filter")).toEqual({ entity: undefined, field: undefined });
  });

  it("resetuje wartość filtra i dopasowuje operator do typu pola", () => {
    expect(tableFilterFieldDefaults(entity.fields[0])).toEqual({
      filter_field: "nazwa",
      filter_operator: "contains",
      filter_value: "",
      filter_interactive: false,
    });
    expect(tableFilterFieldDefaults(entity.fields[2])).toEqual({
      filter_field: "wartosc",
      filter_operator: "equals",
      filter_value: "",
      filter_interactive: false,
    });
    expect(tableFilterFieldDefaults(entity.fields[3])).toEqual({
      filter_field: "opiekun",
      filter_operator: "equals",
      filter_value: "",
      filter_interactive: true,
    });
    expect(tableFilterFieldDefaults(entity.fields[6])).toEqual({
      filter_field: "tagi",
      filter_operator: "contains",
      filter_value: "",
      filter_interactive: false,
    });
    expect(tableFilterFieldDefaults(undefined)).toEqual({
      filter_field: undefined,
      filter_operator: "contains",
      filter_value: "",
      filter_interactive: false,
    });
  });

  it("pozwala używać contains dla pól tekstowych", () => {
    expect(tableFilterSupportsContains(entity.fields[0])).toBe(true);
    expect(tableFilterSupportsContains(entity.fields[2])).toBe(false);
    expect(tableFilterSupportsContains(entity.fields[6])).toBe(true);
    expect(tableFilterSupportsContains(undefined)).toBe(true);
  });
});
