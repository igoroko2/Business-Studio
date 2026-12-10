import { describe, expect, it } from "vitest";

import { buildGroupedReportCsv, groupedReportFilename } from "./report-export";

describe("grouped report CSV export", () => {
  it("preserves exact decimal text, quotes CSV values, and includes a UTF-8 BOM", () => {
    const csv = buildGroupedReportCsv({
      title: "Sprzedaż miesięczna",
      groupLabel: "Miesiąc, rok",
      aggregateLabel: "Suma \"PLN\"",
      groups: [
        { key: "Sty\n2026", value: "12345678901234567890.1234" },
        { key: "Lut", value: -12.5 },
      ],
    });

    expect(csv).toBe('\uFEFF"Miesiąc, rok","Suma ""PLN"""\r\n"Sty\n2026","12345678901234567890.1234"\r\n"Lut","-12.5"\r\n');
  });

  it("neutralizes formula-like labels while keeping valid negative metrics numeric", () => {
    const csv = buildGroupedReportCsv({
      title: "Test",
      groupLabel: "=FORMULA()",
      aggregateLabel: "Wartość",
      groups: [
        { key: "@SUM(A1:A2)", value: "-12345678901234567890.25" },
        { key: "\t=HYPERLINK(\"https://example.invalid\")", value: 0 },
      ],
    });

    expect(csv).toContain("\"'=FORMULA()\"");
    expect(csv).toContain("\"'@SUM(A1:A2)\",\"-12345678901234567890.25\"");
    expect(csv).toContain("\"'\t=HYPERLINK(\"\"https://example.invalid\"\")\",\"0\"");
  });

  it("uses a bounded, filesystem-safe filename", () => {
    expect(groupedReportFilename("Sprzedaż miesięczna / 2026")).toBe("Sprzedaz-miesieczna-2026.csv");
    expect(groupedReportFilename("!!!")).toBe("raport.csv");
    expect(groupedReportFilename("a".repeat(100))).toBe(`${"a".repeat(80)}.csv`);
  });

  it("rejects non-finite numeric values", () => {
    expect(() => buildGroupedReportCsv({
      title: "Test",
      groupLabel: "Status",
      aggregateLabel: "Suma",
      groups: [{ key: "open", value: Number.POSITIVE_INFINITY }],
    })).toThrow("nieprawidłową wartość liczbową");
  });
});
