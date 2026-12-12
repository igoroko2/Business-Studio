import { describe, expect, it } from "vitest";

import type { EntityField } from "./blueprint";
import {
  compareDecimalStrings,
  REPORT_NUMBER_FILTER_TYPES,
  REPORT_TEXT_FILTER_TYPES,
  reportReaderField,
  reportReaderFilters,
  reportReaderSummary,
} from "./reportReaderFilters";

const name: EntityField = { name: "nazwa", label: "Nazwa", type: "text" };
const amount: EntityField = { name: "kwota", label: "Kwota", type: "decimal" };
const count: EntityField = { name: "sztuki", label: "Sztuki", type: "integer" };
const date: EntityField = { name: "data", label: "Data", type: "date" };

describe("report reader filters (#261)", () => {
  it("resolves only declared fields of a supported type", () => {
    const fields = [name, amount, count, date];
    expect(reportReaderField(fields, "nazwa", REPORT_TEXT_FILTER_TYPES)).toBe(name);
    expect(reportReaderField(fields, "kwota", REPORT_TEXT_FILTER_TYPES)).toBeUndefined();
    expect(reportReaderField(fields, "data", REPORT_NUMBER_FILTER_TYPES)).toBeUndefined();
    expect(reportReaderField(fields, "brak", REPORT_NUMBER_FILTER_TYPES)).toBeUndefined();
    expect(reportReaderField(fields, undefined, REPORT_NUMBER_FILTER_TYPES)).toBeUndefined();
  });

  it("turns values into contains, gte and lte filters and skips empty ones", () => {
    expect(reportReaderFilters(name, amount, { text: "  abc ", min: "10", max: "20.5" })).toEqual({
      filters: [
        { field: "nazwa", operator: "contains", value: "abc" },
        { field: "kwota", operator: "gte", value: "10" },
        { field: "kwota", operator: "lte", value: "20.5" },
      ],
      applied: { text: "abc", min: "10", max: "20.5" },
    });
    expect(reportReaderFilters(name, amount, { text: "   ", min: "", max: "5" })).toEqual({
      filters: [{ field: "kwota", operator: "lte", value: "5" }],
      applied: { max: "5" },
    });
    expect(reportReaderFilters(undefined, undefined, { text: "abc", min: "1", max: "2" })).toEqual({ filters: [], applied: {} });
  });

  it("accepts equal bounds and refuses min above max, exponents and fractions for integers", () => {
    expect(reportReaderFilters(undefined, amount, { text: "", min: "7", max: "7.0" }).error).toBeUndefined();
    expect(reportReaderFilters(undefined, amount, { text: "", min: "8", max: "7" })).toMatchObject({ filters: [], error: expect.stringContaining("„od”") });
    expect(reportReaderFilters(undefined, amount, { text: "", min: "1e3", max: "" })).toMatchObject({ filters: [], error: expect.stringContaining("wykładniczej") });
    expect(reportReaderFilters(undefined, count, { text: "", min: "1.5", max: "" })).toMatchObject({ filters: [], error: expect.stringContaining("całkowitymi") });
    expect(reportReaderFilters(name, undefined, { text: "x".repeat(201), min: "", max: "" }).error).toContain("200");
  });

  it("compares long decimals exactly", () => {
    expect(compareDecimalStrings("99999999999999.9999", "99999999999999.9998")).toBe(1);
    expect(compareDecimalStrings("-5", "3")).toBe(-1);
    expect(compareDecimalStrings("-5", "-3")).toBe(-1);
    expect(compareDecimalStrings("007.50", "7.5")).toBe(0);
    expect(compareDecimalStrings("-0", "0")).toBe(0);
    expect(compareDecimalStrings("10", "9.99")).toBe(1);
  });

  it("summarises applied values for the schedule note", () => {
    expect(reportReaderSummary("Nazwa", "Kwota", { text: "abc", min: "10" })).toBe("Nazwa zawiera „abc”; Kwota od 10");
    expect(reportReaderSummary("Nazwa", "Kwota", { max: "20" })).toBe("Kwota do 20");
    expect(reportReaderSummary("Nazwa", "Kwota", {})).toBe("");
  });
});
