import { describe, expect, it } from "vitest";
import { normalizeReportScheduleSnapshot } from "@business-studio/renderer";

import { buildGroupedReportCsv, buildGroupedReportPrintHtml, groupedReportFilename } from "./report-export";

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

  it("exports both grouped dimensions in CSV and print views", () => {
    const report = {
      title: "Sprzedaż według działu i statusu",
      groupLabel: "Dział",
      seriesLabel: "Status",
      aggregateLabel: "Suma",
      groups: [
        { key: "Serwis", series_key: "Nowe", value: "120.50" },
        { key: "Serwis", series_key: "W toku", value: "35.00" },
      ],
    };

    expect(buildGroupedReportCsv(report)).toContain('"Dział","Status","Suma"\r\n"Serwis","Nowe","120.50"');
    const html = buildGroupedReportPrintHtml(report);
    expect(html).toContain('<th scope="col">Dział</th><th scope="col">Status</th><th scope="col">Suma</th>');
    expect(html).toContain('<th scope="row">Serwis</th><td>Nowe</td><td>120.50</td>');
  });

  it("includes the server-computed grand total in CSV and print output", () => {
    const report = {
      title: "Sprzedaż",
      groupLabel: "Dział",
      seriesLabel: "Status",
      aggregateLabel: "Suma",
      groups: [{ key: "Serwis", series_key: "Nowe", value: "120.50" }],
      total: "120.50",
    };

    expect(buildGroupedReportCsv(report)).toContain('"Serwis","Nowe","120.50"\r\n"Ogółem","","120.50"');
    expect(buildGroupedReportPrintHtml(report)).toContain('<tfoot><tr class="report-total"><th scope="row">Ogółem</th><td></td><td>120.50</td></tr></tfoot>');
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

  it("creates a printable HTML view with all report text escaped", () => {
    const html = buildGroupedReportPrintHtml({
      title: "<script>alert(1)</script>",
      groupLabel: "<Status>",
      aggregateLabel: "Suma & średnia",
      groups: [{ key: "<img src=x onerror=alert(1)>", value: "<svg onload=alert(1)>" }],
    });

    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).toContain("&lt;Status&gt;");
    expect(html).toContain("Suma &amp; średnia");
    expect(html).toContain("&lt;img src=x onerror=alert(1)&gt;");
    expect(html).toContain("&lt;svg onload=alert(1)&gt;");
    expect(html).toContain("Drukuj / Zapisz jako PDF");
    expect(html).not.toContain("<script>");
  });

  it("exports a validated scheduled snapshot with spreadsheet-safe labels", () => {
    const snapshot = normalizeReportScheduleSnapshot({
      title: "Historia",
      group_label: "Klient",
      aggregate_label: "Suma",
      groups: [
        { key: "=HYPERLINK(\"https://example.invalid\")", value: "12345678901234567890.1234" },
      ],
      total: "12345678901234567890.1234",
    });

    expect(snapshot).not.toBeNull();
    expect(buildGroupedReportCsv(snapshot!)).toContain(
      `"Klient","Suma"\r\n"'=HYPERLINK(""https://example.invalid"")","12345678901234567890.1234"`,
    );
    expect(buildGroupedReportCsv(snapshot!)).toContain('"Ogółem","12345678901234567890.1234"');
  });

  it("prints the validated historical snapshot and its generation time without executing a new query", () => {
    const snapshot = normalizeReportScheduleSnapshot({
      title: "Historia <sprzedaży>",
      generated_at: "2026-12-10T11:00:00+00:00",
      group_label: "Klient",
      aggregate_label: "Suma",
      groups: [{ key: "<Klient>", value: "12345678901234567890.1234" }],
      total: "12345678901234567890.1234",
    });

    expect(snapshot).not.toBeNull();
    const html = buildGroupedReportPrintHtml(snapshot!);
    expect(html).toContain("Historia &lt;sprzedaży&gt;");
    expect(html).toContain("Wygenerowano: 2026-12-10T11:00:00+00:00");
    expect(html).toContain("&lt;Klient&gt;");
    expect(html).toContain("12345678901234567890.1234");
    expect(html).toContain("Ogółem");
    expect(html).toContain("Drukuj / Zapisz jako PDF");
  });
});
