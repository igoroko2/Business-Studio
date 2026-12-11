import { describe, expect, it } from "vitest";

import type { Entity } from "./blueprint";
import { aggregate, bucketRecordsByDateInterval, formatDateIntervalKey, buildRelationLookupRequests, dateIntervalKey, filterAnalyticsRecords, formatMetricValue, formatScaledDecimal, groupAggregate, groupStackedAggregate, groupSum, hasSupportedGlobalSelectFilterOptions, isGlobalRelationFilterValue, isFormulaOperator, isGlobalSelectFilterOption, localFormulaValue, nextTableSort, normalizeFormulaScale, queryTableRecords, relationLookupQuery, RELATION_LOOKUP_PAGE_SIZE, requiredRelationFilterIsMissing, SampleDataSource, tableFilterConfig, withGlobalDateRange, withGlobalSelectFilter, globalSelectFilterValueLabel, GLOBAL_BOOLEAN_FILTER_OPTIONS, type FormulaQuery } from "./data";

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

  it("generuje identyfikatory relacji zgodne z rekordami przykładowej encji docelowej", () => {
    const source = { name: "zadanie", label: "Zadanie", fields: [
      { name: "klient_id", label: "Klient", type: "relation" as const, target: "klient" },
    ] };
    const data = new SampleDataSource([
      source,
      { name: "klient", label: "Klient", fields: [{ name: "name", label: "Nazwa", type: "text" as const }] },
    ]);
    expect(data.list("zadanie").map((record) => record.klient_id)).toEqual([1, 2, 3]);
    expect(data.list("klient").map((record) => record.id)).toEqual([1, 2, 3]);
  });
});

describe("tableFilterConfig", () => {
  it("uses the selected related record with an exact match for interactive filters", () => {
    const relation = { name: "klient_id", label: "Klient", type: "relation" as const, target: "klient" };
    expect(tableFilterConfig(relation, "contains", "old-id", true, "42")).toEqual({
      filterOperator: "equals",
      filterValue: "42",
    });
    expect(tableFilterConfig(relation, "equals", "old-id", true, "")).toEqual({
      filterOperator: "equals",
      filterValue: "",
    });
  });

  it("preserves configured values when a relation filter is not interactive", () => {
    const relation = { name: "klient_id", label: "Klient", type: "relation" as const, target: "klient" };
    expect(tableFilterConfig(relation, "equals", 42, false, "")).toEqual({
      filterOperator: "equals",
      filterValue: "42",
    });
  });
});

describe("withGlobalSelectFilter", () => {
  const definitions = [{ id: "status-filter", entity: "oferta", field: "stan", kind: "enum" as const, options: ["szkic", "wyslana"] }];

  it("adds the selected enum value to the shared typed filters", () => {
    expect(withGlobalSelectFilter([], "oferta", "status-filter", "wyslana", definitions)).toEqual([
      { field: "stan", operator: "equals", value: "wyslana" },
    ]);
  });

  it("does not filter for an unselected value, a different entity, or an unknown enum option", () => {
    expect(withGlobalSelectFilter([], "oferta", "status-filter", undefined, definitions)).toEqual([]);
    expect(withGlobalSelectFilter([], "zadanie", "status-filter", "wyslana", definitions)).toEqual([]);
    expect(withGlobalSelectFilter([], "oferta", "status-filter", "archiwum", definitions)).toEqual([]);
  });

  it("preserves existing conditions and leaves an unbound component unchanged", () => {
    const existing = [{ field: "wartosc", operator: "gte" as const, value: "100" }];
    expect(withGlobalSelectFilter(existing, "oferta", "status-filter", "szkic", definitions)).toEqual([
      ...existing,
      { field: "stan", operator: "equals", value: "szkic" },
    ]);
    expect(withGlobalSelectFilter(existing, "oferta", undefined, "szkic", definitions)).toEqual(existing);
  });

  it("filters a yes/no field only by the canonical true or false values", () => {
    const yesNo = [{ id: "vip-filter", entity: "klient", field: "vip", kind: "boolean" as const, options: GLOBAL_BOOLEAN_FILTER_OPTIONS }];
    expect(withGlobalSelectFilter([], "klient", "vip-filter", "true", yesNo)).toEqual([
      { field: "vip", operator: "equals", value: "true" },
    ]);
    expect(withGlobalSelectFilter([], "klient", "vip-filter", "false", yesNo)).toEqual([
      { field: "vip", operator: "equals", value: "false" },
    ]);
    expect(withGlobalSelectFilter([], "klient", "vip-filter", "True", yesNo)).toEqual([]);
    expect(withGlobalSelectFilter([], "klient", "vip-filter", "1", yesNo)).toEqual([]);
    expect(globalSelectFilterValueLabel(yesNo[0], "true")).toBe("Tak");
    expect(globalSelectFilterValueLabel(yesNo[0], "false")).toBe("Nie");
    expect(globalSelectFilterValueLabel(definitions[0], "szkic")).toBe("szkic");
    expect(filterAnalyticsRecords(
      [{ id: 1, vip: true }, { id: 2, vip: false }, { id: 3, vip: null }],
      withGlobalSelectFilter([], "klient", "vip-filter", "false", yesNo),
    ).map((record) => record.id)).toEqual([2]);
  });

  it("filters a relation by a canonical positive record ID", () => {
    const relation = [{
      id: "customer-filter",
      entity: "oferta",
      field: "klient",
      kind: "relation" as const,
      targetEntity: "klient",
      targetDisplayField: "nazwa",
    }];
    expect(withGlobalSelectFilter([], "oferta", "customer-filter", "42", relation)).toEqual([
      { field: "klient", operator: "equals", value: "42" },
    ]);
    expect(withGlobalSelectFilter([], "oferta", "customer-filter", "01", relation)).toEqual([]);
    expect(withGlobalSelectFilter([], "oferta", "customer-filter", "0", relation)).toEqual([]);
    expect(withGlobalSelectFilter([], "oferta", "customer-filter", "9007199254740992", relation)).toEqual([]);
  });
});

describe("global relation filter IDs", () => {
  it("accepts only canonical positive safe integer IDs", () => {
    expect(isGlobalRelationFilterValue("1")).toBe(true);
    expect(isGlobalRelationFilterValue("9007199254740991")).toBe(true);
    expect(isGlobalRelationFilterValue("0")).toBe(false);
    expect(isGlobalRelationFilterValue("01")).toBe(false);
    expect(isGlobalRelationFilterValue("-1")).toBe(false);
    expect(isGlobalRelationFilterValue("9007199254740992")).toBe(false);
    expect(isGlobalRelationFilterValue("1.0")).toBe(false);
    expect(isGlobalRelationFilterValue(1)).toBe(false);
  });
});

describe("global enum filter option compatibility", () => {
  it("accepts only trimmed non-empty values within Runtime size limits", () => {
    expect(isGlobalSelectFilterOption("aktywny")).toBe(true);
    expect(isGlobalSelectFilterOption("")).toBe(false);
    expect(isGlobalSelectFilterOption("  ")).toBe(false);
    expect(isGlobalSelectFilterOption(" aktywny ")).toBe(false);
    expect(isGlobalSelectFilterOption("x".repeat(1001))).toBe(false);
  });

  it("requires a bounded, fully compatible option list", () => {
    expect(hasSupportedGlobalSelectFilterOptions(["nowy", "aktywny"])).toBe(true);
    expect(hasSupportedGlobalSelectFilterOptions([])).toBe(false);
    expect(hasSupportedGlobalSelectFilterOptions(["nowy", " "])).toBe(false);
    expect(hasSupportedGlobalSelectFilterOptions(Array.from({ length: 101 }, (_, index) => String(index)))).toBe(false);
  });
});

describe("requiredRelationFilterIsMissing", () => {
  const relation = { name: "contact_id", label: "Kontakt", type: "relation" as const, target: "contact" };

  it("blocks results until a required related record is selected", () => {
    expect(requiredRelationFilterIsMissing(relation, true, true, "  ")).toBe(true);
    expect(requiredRelationFilterIsMissing(relation, true, true, "42")).toBe(false);
  });

  it("does not alter optional or non-interactive filters", () => {
    expect(requiredRelationFilterIsMissing(relation, true, false, "")).toBe(false);
    expect(requiredRelationFilterIsMissing(relation, false, true, "")).toBe(false);
  });
});

describe("buildRelationLookupRequests", () => {
  it("collects only safe related IDs from the visible page and groups them by target", () => {
    const models: Entity[] = [
      { name: "customer", label: "Klient", display_field: "name", fields: [{ name: "name", label: "Nazwa", type: "text" }] },
      { name: "task", label: "Zadanie", fields: [
        { name: "customer_id", label: "Klient", type: "relation", target: "customer" },
        { name: "billing_customer_id", label: "Płatnik", type: "relation", target: "customer" },
      ] },
    ];
    const requests = buildRelationLookupRequests(models[1], models, ["customer_id", "billing_customer_id"], [
      { id: 1, customer_id: 7, billing_customer_id: "8" },
      { id: 2, customer_id: 7, billing_customer_id: "invalid" },
      { id: 3, customer_id: -1, billing_customer_id: Number.MAX_SAFE_INTEGER + 1 },
    ]);

    expect(requests).toEqual([{
      targetEntity: "customer",
      displayField: "name",
      relationFields: ["customer_id", "billing_customer_id"],
      recordIds: [7, 8],
    }]);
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

describe("groupAggregate", () => {
  const rows = [
    { id: 1, status: "open", amount: 10 },
    { id: 2, status: "open", amount: 20 },
    { id: 3, status: "closed", amount: 4 },
    { id: 4, status: "closed", amount: Number.NaN },
  ];

  it("calculates count, average, minimum and maximum by group", () => {
    expect(groupAggregate(rows, "status", "count", "amount")).toEqual([
      { key: "open", value: 2 }, { key: "closed", value: 2 },
    ]);
    expect(groupAggregate(rows, "status", "avg", "amount")).toEqual([
      { key: "open", value: 15 }, { key: "closed", value: 4 },
    ]);
    expect(groupAggregate(rows, "status", "min", "amount")).toEqual([
      { key: "open", value: 10 }, { key: "closed", value: 4 },
    ]);
    expect(groupAggregate(rows, "status", "max", "amount")).toEqual([
      { key: "open", value: 20 }, { key: "closed", value: 4 },
    ]);
  });

  it("returns zero when a numeric aggregation has no finite values", () => {
    expect(groupAggregate([{ id: 1, status: "open", amount: Number.POSITIVE_INFINITY }], "status", "sum", "amount"))
      .toEqual([{ key: "open", value: 0 }]);
  });
});

describe("groupStackedAggregate", () => {
  it("aggregates sample data by category and series", () => {
    const rows = [
      { id: 1, month: "Sty", status: "Nowa", amount: 10 },
      { id: 2, month: "Sty", status: "Nowa", amount: 5 },
      { id: 3, month: "Sty", status: "Aktywna", amount: 8 },
      { id: 4, month: "Lut", status: "Aktywna", amount: 6 },
    ];
    expect(groupStackedAggregate(rows, "month", "status", "sum", "amount")).toEqual([
      { key: "Sty", series_key: "Nowa", value: 15 },
      { key: "Sty", series_key: "Aktywna", value: 8 },
      { key: "Lut", series_key: "Aktywna", value: 6 },
    ]);
    expect(groupStackedAggregate(rows, "month", "status", "count")).toEqual([
      { key: "Sty", series_key: "Nowa", value: 2 },
      { key: "Sty", series_key: "Aktywna", value: 1 },
      { key: "Lut", series_key: "Aktywna", value: 1 },
    ]);
  });
});

describe("filterAnalyticsRecords", () => {
  const rows = [
    { id: 1, status: "Open", amount: 10.25, due_on: "2026-03-01" },
    { id: 2, status: "open", amount: 20.25, due_on: "2026-06-30" },
    { id: 3, status: "Closed", amount: 4, due_on: "2026-07-01" },
  ];

  it("combines case-insensitive, numeric and ISO date filters without mutating records", () => {
    expect(filterAnalyticsRecords(rows, [
      { field: "status", operator: "equals", value: "OPEN" },
      { field: "amount", operator: "gte", value: "15.00" },
      { field: "due_on", operator: "lte", value: "2026-06-30" },
    ])).toEqual([rows[1]]);
    expect(rows).toHaveLength(3);
  });

  it("matches text contains filters and treats blank criteria as non-matching", () => {
    expect(filterAnalyticsRecords(rows, [{ field: "status", operator: "contains", value: "pen" }]))
      .toEqual([rows[0], rows[1]]);
    expect(filterAnalyticsRecords(rows, [{ field: "status", operator: "contains", value: " " }]))
      .toEqual([]);
  });

  it("compares datetime values by instant when ISO offsets differ", () => {
    const records = [
      { id: 1, occurred_at: "2026-03-01T10:00:00+02:00" },
      { id: 2, occurred_at: "2026-03-01T09:30:00Z" },
    ];
    expect(filterAnalyticsRecords(records, [
      { field: "occurred_at", operator: "gte", value: "2026-03-01T08:30:00Z" },
    ])).toEqual([records[1]]);
    expect(filterAnalyticsRecords(records, [
      { field: "occurred_at", operator: "lt", value: "2026-03-01T08:30:00Z" },
    ])).toEqual([records[0]]);
  });
});

describe("withGlobalDateRange", () => {
  it("adds inclusive date bounds to a copy of the component filters", () => {
    const filters = [{ field: "status", operator: "equals" as const, value: "open" }];
    expect(withGlobalDateRange(filters, "created_at", { start: "2026-01-01", end: "2026-01-31" })).toEqual([
      ...filters,
      { field: "created_at", operator: "gte", value: "2026-01-01" },
      { field: "created_at", operator: "lte", value: "2026-01-31" },
    ]);
    expect(withGlobalDateRange(filters, "created_at", { start: "2026-01-01", end: "" })).toEqual([
      ...filters,
      { field: "created_at", operator: "gte", value: "2026-01-01" },
    ]);
    expect(filters).toEqual([{ field: "status", operator: "equals", value: "open" }]);
    expect(withGlobalDateRange(filters, undefined, { start: "2026-01-01", end: "2026-01-31" })).toEqual(filters);
  });

  it("filters Builder table sample rows with the shared date range", () => {
    const records = [
      { id: 1, created_on: "2026-03-01" },
      { id: 2, created_on: "2026-03-31" },
      { id: 3, created_on: "2026-04-01" },
    ];
    const filters = withGlobalDateRange([], "created_on", { start: "2026-03-01", end: "2026-03-31" });

    expect(queryTableRecords(filterAnalyticsRecords(records, filters), { columns: ["created_on"] }))
      .toEqual(records.slice(0, 2));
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

describe("precyzyjne formatowanie metryk", () => {
  it("groups large decimal values by locale and rounds half up to two places", () => {
    expect(formatMetricValue("12345678901234.5000", { fixedFractionForNonInteger: true }))
      .toBe("12\u00a0345\u00a0678\u00a0901\u00a0234,50");
    expect(formatMetricValue("1.005", { fixedFractionForNonInteger: true, locale: "en-US" })).toBe("1.01");
    expect(formatMetricValue("-1.005", { fixedFractionForNonInteger: true, locale: "en-US" })).toBe("-1.01");
    expect(formatMetricValue("9007199254740993.25", { fixedFractionForNonInteger: true }))
      .toBe("9\u00a0007\u00a0199\u00a0254\u00a0740\u00a0993,25");
  });

  it("formats counts without decimal places and percentages with two digits", () => {
    expect(formatMetricValue("40.0000", { fixedFractionForNonInteger: true })).toBe("40");
    expect(formatMetricValue("12.5", { minimumFractionDigits: 2, locale: "en-US" })).toBe("12.50");
    expect(formatMetricValue("1e2")).toBe("100");
    expect(formatMetricValue("Infinity")).toBe("—");
  });

  it("formats currency with the configured locale and ISO currency code", () => {
    expect(formatMetricValue("12345.6", { currency: "PLN", fixedFractionForNonInteger: true }))
      .toBe("12\u00a0345,60\u00a0PLN");
    expect(formatMetricValue("12345.6", { currency: "EUR", fixedFractionForNonInteger: true, locale: "en-GB" }))
      .toBe("12,345.60\u00a0EUR");
    expect(formatMetricValue("12345", { currency: "USD" })).toBe("12\u00a0345\u00a0USD");
  });
});

describe("computed metric helpers", () => {
  it("formats a server decimal with exactly the configured scale, half-up, without floats", () => {
    expect(formatScaledDecimal("62.5", 2)).toBe("62,50");
    expect(formatScaledDecimal("1234567.005", 2)).toBe("1\u00a0234\u00a0567,01");
    expect(formatScaledDecimal("-0.004", 2)).toBe("0,00");
    expect(formatScaledDecimal("12345678901234567890.123456789", 6, "en-US")).toBe("12,345,678,901,234,567,890.123457");
    expect(formatScaledDecimal("7", 0)).toBe("7");
    expect(formatScaledDecimal("abc", 2)).toBe("—");
  });

  it("previews every operator locally and refuses a zero divisor", () => {
    const records = [{ id: 1, amount: 30 }, { id: 2, amount: 10 }];
    const query = (operator: FormulaQuery["operator"]): FormulaQuery => ({
      operator,
      left: { aggregate: "sum", field: "amount" },
      right: { aggregate: "count" },
      scale: 2,
    });
    expect(localFormulaValue(records, query("add"))).toEqual({ value: "42.00", undefinedReason: null });
    expect(localFormulaValue(records, query("subtract"))).toEqual({ value: "38.00", undefinedReason: null });
    expect(localFormulaValue(records, query("multiply"))).toEqual({ value: "80.00", undefinedReason: null });
    expect(localFormulaValue(records, query("divide"))).toEqual({ value: "20.00", undefinedReason: null });
    expect(localFormulaValue(records, query("percent"))).toEqual({ value: "2000.00", undefinedReason: null });
    expect(localFormulaValue([], query("divide"))).toEqual({ value: null, undefinedReason: "division_by_zero" });
  });

  it("accepts only the closed operator set and a 0-10 scale", () => {
    expect(isFormulaOperator("percent")).toBe(true);
    expect(isFormulaOperator("pow")).toBe(false);
    expect(normalizeFormulaScale(10)).toBe(10);
    expect(normalizeFormulaScale(11)).toBe(2);
    expect(normalizeFormulaScale(1.5)).toBe(2);
  });
});

describe("date interval grouping", () => {
  it("builds the same bucket keys as the Runtime API", () => {
    expect(dateIntervalKey("2026-03-14", "day")).toBe("2026-03-14");
    expect(dateIntervalKey("2026-03-14", "month")).toBe("2026-03");
    expect(dateIntervalKey("2026-03-31", "quarter")).toBe("2026-Q1");
    expect(dateIntervalKey("2026-04-01", "quarter")).toBe("2026-Q2");
    expect(dateIntervalKey("2026-12-31", "quarter")).toBe("2026-Q4");
    expect(dateIntervalKey("2026-12-31", "year")).toBe("2026");
    expect(dateIntervalKey("bad", "month")).toBeUndefined();
    expect(dateIntervalKey(null, "month")).toBeUndefined();
  });

  it("labels interval buckets in Polish and leaves unknown keys unchanged", () => {
    expect(formatDateIntervalKey("2026-03", "month")).toBe("mar 2026");
    expect(formatDateIntervalKey("2026-10", "month")).toBe("paź 2026");
    expect(formatDateIntervalKey("2026-Q1", "quarter")).toBe("I kw. 2026");
    expect(formatDateIntervalKey("2026-Q4", "quarter")).toBe("IV kw. 2026");
    expect(formatDateIntervalKey("2026", "year")).toBe("2026");
    expect(formatDateIntervalKey("2026-03-14", "day")).toBe("2026-03-14");
    expect(formatDateIntervalKey("—", "month")).toBe("—");
    expect(formatDateIntervalKey("2026-13", "month")).toBe("2026-13");
  });

  it("buckets local preview records before grouping", () => {
    const records = [
      { id: 1, data: "2026-01-05", kwota: 10 },
      { id: 2, data: "2026-02-20", kwota: 5 },
      { id: 3, data: "2026-04-01", kwota: 7 },
    ];
    expect(groupAggregate(bucketRecordsByDateInterval(records, "data", "quarter"), "data", "sum", "kwota"))
      .toEqual([{ key: "2026-Q1", value: 15 }, { key: "2026-Q2", value: 7 }]);
    expect(bucketRecordsByDateInterval(records, "data", "day")).toBe(records);
  });
});
