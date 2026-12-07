import { describe, expect, it } from "vitest";

import type { Entity } from "./blueprint";
import { aggregate, groupSum, SampleDataSource } from "./data";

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
