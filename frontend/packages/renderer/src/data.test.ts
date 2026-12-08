import { describe, expect, it } from "vitest";

import type { Entity } from "./blueprint";
import { aggregate, groupSum, nextTableSort, queryTableRecords, relationLookupQuery, RELATION_LOOKUP_PAGE_SIZE, SampleDataSource } from "./data";

const entities: Entity[] = [
  {
    name: "oferta",
    label: "Oferta",
    fields: [
      { name: "numer", label: "Numer", type: "text" },
      { name: "wartosc", label: "Wartość", type: "decimal" },
      { name: "stan", label: "Stan", type: "enum", options: ["szkic", "wyslana"] },
    ],
  },
];

describe("SampleDataSource", () => {
  it("generuje rekordy dla znanej encji", () => {
    const rows = new SampleDataSource(entities).list("oferta");
    expect(rows).toHaveLength(3);
    expect(typeof rows[0]?.["wartosc"]).toBe("number");
    expect(["szkic", "wyslana"]).toContain(rows[0]?.["stan"]);
  });

  it("zwraca pustą listę dla nieznanej encji", () => {
    expect(new SampleDataSource(entities).list("nie-ma")).toEqual([]);
  });
});

describe("aggregate", () => {
  const rows = [
    { id: 1, x: 10 },
    { id: 2, x: 20 },
    { id: 3, x: "nie liczba" },
  ];

  it("liczy rekordy", () => {
    expect(aggregate(rows, "count")).toBe(3);
  });

  it("sumuje i pomija wartości nieliczbowe", () => {
    expect(aggregate(rows, "sum", "x")).toBe(30);
    expect(aggregate(rows, "avg", "x")).toBe(15);
    expect(aggregate(rows, "min", "x")).toBe(10);
    expect(aggregate(rows, "max", "x")).toBe(20);
  });

  it("zwraca zero, gdy nie ma wartości liczbowych", () => {
    expect(aggregate([{ id: 1 }], "sum", "x")).toBe(0);
  });
});

describe("groupSum", () => {
  it("grupuje i sumuje", () => {
    const rows = [
      { id: 1, stan: "szkic", w: 100 },
      { id: 2, stan: "szkic", w: 50 },
      { id: 3, stan: "wyslana", w: 20 },
    ];
    expect(groupSum(rows, "stan", "w")).toEqual([
      { key: "szkic", value: 150 },
      { key: "wyslana", value: 20 },
    ]);
  });

  it("bez pola wartości liczy rekordy", () => {
    const rows = [
      { id: 1, stan: "szkic" },
      { id: 2, stan: "szkic" },
    ];
    expect(groupSum(rows, "stan")).toEqual([{ key: "szkic", value: 2 }]);
  });

  it("brakującą wartość grupuje jako kreskę", () => {
    expect(groupSum([{ id: 1 }], "stan")).toEqual([{ key: "—", value: 1 }]);
  });
});

describe("queryTableRecords", () => {
  const rows = [
    { id: 1, name: "Żuraw", status: "Aktywny", score: 8 },
    { id: 2, name: "Aster", status: "Nowy", score: 12 },
    { id: 3, name: "Bursztyn", status: "Aktywny", score: 4 },
  ];

  it("filters by configured field and search, then sorts without mutating source rows", () => {
    const result = queryTableRecords(rows, {
      columns: ["name", "status"],
      filterField: "status",
      filterOperator: "equals",
      filterValue: "aktywny",
      sortField: "score",
      sortOrder: "desc",
    }, "uraw");
    expect(result.map((row) => row.id)).toEqual([1]);
    expect(rows.map((row) => row.id)).toEqual([1, 2, 3]);
  });

  it("compares numeric equality filters as numbers, like the Runtime API", () => {
    const records = [{ id: 1, amount: 1 }, { id: 2, amount: 1.25 }, { id: 3, amount: 2 }];

    expect(queryTableRecords(records, {
      columns: ["amount"],
      filterField: "amount",
      filterOperator: "equals",
      filterValue: "1.00",
    }).map((record) => record.id)).toEqual([1]);
    expect(queryTableRecords(records, {
      columns: ["amount"],
      filterField: "amount",
      filterOperator: "equals",
      filterValue: "not-a-number",
    })).toEqual([]);
  });

  it("sorts numeric values in ascending or descending order", () => {
    const config = { columns: ["name"], sortField: "score", sortOrder: "asc" as const };
    expect(queryTableRecords(rows, config).map((row) => row.score)).toEqual([4, 8, 12]);
    expect(queryTableRecords(rows, { ...config, sortOrder: "desc" }).map((row) => row.score)).toEqual([12, 8, 4]);
  });
});

describe("nextTableSort", () => {
  it("starts a new column in ascending order and toggles the active column", () => {
    expect(nextTableSort({ field: "id", order: "asc" }, "name")).toEqual({ field: "name", order: "asc" });
    expect(nextTableSort({ field: "name", order: "asc" }, "name")).toEqual({ field: "name", order: "desc" });
    expect(nextTableSort({ field: "name", order: "desc" }, "name")).toEqual({ field: "name", order: "asc" });
  });
});

describe("relationLookupQuery", () => {
  it("searches the display field and requests a bounded page", () => {
    expect(relationLookupQuery("name", "  Żuraw  ", 2)).toEqual({
      columns: ["name"],
      search: "Żuraw",
      limit: RELATION_LOOKUP_PAGE_SIZE,
      offset: 50,
    });
  });

  it("keeps search disabled when the related entity has no display field", () => {
    expect(relationLookupQuery(undefined, "ignored", -1)).toEqual({
      columns: [], search: "", limit: 25, offset: 0,
    });
  });
});
