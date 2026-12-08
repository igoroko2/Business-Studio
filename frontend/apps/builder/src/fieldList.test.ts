import { describe, expect, it } from "vitest";

import type { EntityField } from "@business-studio/renderer";
import { findAvailableFields, moveSelectedField, searchEntityFields, toggleSelectedField } from "./fieldList";

const fields: EntityField[] = [
  { name: "nazwa", label: "Nazwa", type: "text" },
  { name: "wartosc", label: "Wartość", type: "decimal" },
  { name: "opiekun_id", label: "Opiekun", type: "relation", target: "pracownik" },
];

describe("wybór i kolejność pól w Inspectorze", () => {
  it("dodaje i usuwa pola bez duplikatów", () => {
    expect(toggleSelectedField(["nazwa"], "wartosc")).toEqual(["nazwa", "wartosc"]);
    expect(toggleSelectedField(["nazwa", "wartosc"], "nazwa")).toEqual(["wartosc"]);
  });

  it("zmienia kolejność wybranego pola i respektuje granice listy", () => {
    expect(moveSelectedField(["nazwa", "wartosc", "opiekun_id"], "opiekun_id", -1)).toEqual([
      "nazwa", "opiekun_id", "wartosc",
    ]);
    expect(moveSelectedField(["nazwa", "wartosc"], "nazwa", -1)).toEqual(["nazwa", "wartosc"]);
  });

  it("wyszukuje bez rozróżniania wielkości liter i znaków diakrytycznych", () => {
    expect(findAvailableFields(fields, ["nazwa"], "WARTOSC").map((field) => field.name)).toEqual([
      "wartosc",
    ]);
    expect(findAvailableFields(fields, [], "PRACOWNIK").map((field) => field.name)).toEqual([
      "opiekun_id",
    ]);
  });

  it("wyszukuje także aktualnie wybrane pole dla pojedynczego powiązania", () => {
    expect(searchEntityFields(fields, "wartosc").map((field) => field.name)).toEqual(["wartosc"]);
  });

  it("nie pokazuje już wybranych pól ponownie na liście dostępnych", () => {
    expect(findAvailableFields(fields, ["nazwa"], "").map((field) => field.name)).toEqual([
      "wartosc", "opiekun_id",
    ]);
  });
});
