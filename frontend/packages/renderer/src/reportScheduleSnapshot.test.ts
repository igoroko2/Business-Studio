import { describe, expect, it } from "vitest";

import { normalizeReportScheduleSnapshot } from "./reportScheduleSnapshot";

describe("scheduled report snapshots", () => {
  it("preserves saved labels, exact decimal strings, series, and total", () => {
    expect(normalizeReportScheduleSnapshot({
      title: "Sprzedaż",
      group_label: "Miesiąc",
      series_label: "Status",
      aggregate_label: "Suma",
      groups: [
        { key: "2026-12", series_key: "Nowe", value: "12345678901234567890.1234" },
        { key: "2026-12", series_key: "Zamknięte", value: 12 },
      ],
      total: "12345678901234567902.1234",
    })).toEqual({
      title: "Sprzedaż",
      groupLabel: "Miesiąc",
      seriesLabel: "Status",
      aggregateLabel: "Suma",
      groups: [
        { key: "2026-12", series_key: "Nowe", value: "12345678901234567890.1234" },
        { key: "2026-12", series_key: "Zamknięte", value: 12 },
      ],
      total: "12345678901234567902.1234",
    });
  });

  it("keeps older snapshots readable with generic labels and null group values", () => {
    expect(normalizeReportScheduleSnapshot({
      title: "Raport historyczny",
      groups: [{ key: "Brak wartości", value: null }],
      truncated: false,
    })).toEqual({
      title: "Raport historyczny",
      groupLabel: "Grupa",
      aggregateLabel: "Wartość",
      groups: [{ key: "Brak wartości", value: "—" }],
    });
  });

  it("rejects malformed or oversized snapshots before presenting them", () => {
    expect(normalizeReportScheduleSnapshot({ title: "Bad", groups: [{ key: "x", value: Infinity }] })).toBeNull();
    expect(normalizeReportScheduleSnapshot({ title: "Bad", groups: [{ key: 3, value: 1 }] })).toBeNull();
    expect(normalizeReportScheduleSnapshot({ title: "Bad", groups: Array.from({ length: 101 }, (_, index) => ({ key: String(index), value: index })) })).toBeNull();
    expect(normalizeReportScheduleSnapshot({ groups: [] })).toBeNull();
  });
});
