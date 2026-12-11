import { describe, expect, it, vi } from "vitest";

import { createReportScheduleApi } from "./report-schedules";

const schedule = {
  id: "schedule-1",
  report_id: "report_1",
  page_id: "dashboard",
  daily_time: "09:30",
  timezone: "Europe/Warsaw",
  global_date_period: "last_7_days",
  next_run_at: "2026-12-11T08:30:00+00:00",
  enabled: true,
  created_at: "2026-12-10T12:00:00+00:00",
};

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as Response;
}

describe("Runtime report schedule API", () => {
  it("loads schedules with same-origin credentials and the current role headers", async () => {
    const fetcher = vi.fn(async () => jsonResponse([schedule]));
    const api = createReportScheduleApi(fetcher, () => ({ "X-Preview-Role": "admin" }));

    await expect(api.list()).resolves.toEqual([schedule]);
    expect(fetcher).toHaveBeenCalledWith("/api/runtime/reports/schedules", {
      credentials: "same-origin",
      headers: { "X-Preview-Role": "admin" },
    });
  });

  it("creates a daily schedule with the page, report, local time, zone, and selected enum filter", async () => {
    const fetcher = vi.fn(async () => jsonResponse(schedule, 201));
    const api = createReportScheduleApi(fetcher, () => ({ Authorization: "Bearer test" }));

    await expect(api.create({
      page_id: "dashboard",
      report_id: "report_1",
      daily_time: "09:30",
      timezone: "Europe/Warsaw",
      global_select_value: "Aktywny",
      global_date_period: "last_7_days",
    })).resolves.toEqual(schedule);
    expect(fetcher).toHaveBeenCalledWith("/api/runtime/reports/schedules", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", Authorization: "Bearer test" },
      body: JSON.stringify({
        page_id: "dashboard",
        report_id: "report_1",
        daily_time: "09:30",
        timezone: "Europe/Warsaw",
        global_select_value: "Aktywny",
        global_date_period: "last_7_days",
      }),
    });
  });

  it("loads run history and safely encodes schedule identifiers", async () => {
    const run = {
      id: 12,
      schedule_id: "schedule/with space",
      report_id: "report_1",
      scheduled_for: "2026-12-10T08:30:00+00:00",
      status: "completed",
      attempts: 1,
      result: { title: "Daily report", groups: [] },
      last_error: null,
      created_at: "2026-12-10T08:30:01+00:00",
      finished_at: "2026-12-10T08:30:02+00:00",
    };
    const fetcher = vi.fn(async () => jsonResponse([run]));
    const api = createReportScheduleApi(fetcher, () => ({}));

    await expect(api.runs("schedule/with space")).resolves.toEqual([run]);
    expect(fetcher).toHaveBeenCalledWith(
      "/api/runtime/reports/schedules/schedule%2Fwith%20space/runs",
      { credentials: "same-origin", headers: {} },
    );
  });

  it("downloads an XLSX snapshot with same-origin credentials and role headers", async () => {
    const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      expect(String(input)).toBe(
        "/api/runtime/reports/schedules/schedule%2Fwith%20space/runs/12/export",
      );
      expect(init).toEqual({
        credentials: "same-origin",
        headers: { "X-Preview-Role": "owner" },
      });
      return new Response(new Blob(["xlsx-bytes"]), {
        status: 200,
        headers: { "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" },
      });
    });
    const api = createReportScheduleApi(fetcher, () => ({ "X-Preview-Role": "owner" }));

    await expect(api.exportRunXlsx("schedule/with space", 12)).resolves.toBeInstanceOf(Blob);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("rejects unsafe run IDs, API errors, and non-XLSX responses", async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ detail: "Migawka niedostępna." }), {
      status: 409,
      headers: { "Content-Type": "application/json" },
    }));
    const api = createReportScheduleApi(fetcher, () => ({}));

    await expect(api.exportRunXlsx("schedule-1", 0)).rejects.toThrow("identyfikator wykonania");
    expect(fetcher).not.toHaveBeenCalled();
    await expect(api.exportRunXlsx("schedule-1", 1)).rejects.toThrow("Migawka niedostępna.");

    const wrongType = createReportScheduleApi(
      vi.fn(async () => new Response("not xlsx", { status: 200, headers: { "Content-Type": "text/plain" } })),
      () => ({}),
    );
    await expect(wrongType.exportRunXlsx("schedule-1", 1)).rejects.toThrow("nieprawidłowy plik XLSX");
  });

  it("downloads a saved snapshot as a server-rendered PDF and rejects a non-PDF response", async () => {
    const fetcher = vi.fn(async (input: RequestInfo | URL) => {
      expect(String(input)).toBe("/api/runtime/reports/schedules/schedule-1/runs/7/export?format=pdf");
      return new Response(new Blob(["%PDF-1.4"]), { status: 200, headers: { "Content-Type": "application/pdf" } });
    });
    const api = createReportScheduleApi(fetcher, () => ({ "X-Preview-Role": "owner" }));
    await expect(api.exportRunPdf("schedule-1", 7)).resolves.toBeInstanceOf(Blob);
    expect(fetcher).toHaveBeenCalledTimes(1);
    await expect(api.exportRunPdf("schedule-1", -1)).rejects.toThrow("identyfikator wykonania");

    const xlsxInstead = createReportScheduleApi(
      vi.fn(async () => new Response("xlsx", {
        status: 200,
        headers: { "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" },
      })),
      () => ({}),
    );
    await expect(xlsxInstead.exportRunPdf("schedule-1", 1)).rejects.toThrow("nieprawidłowy plik PDF");
  });

  it("disables a schedule without discarding history", async () => {
    const fetcher = vi.fn(async () => ({ ok: true, status: 204 } as Response));
    const api = createReportScheduleApi(fetcher, () => ({ Authorization: "Bearer test" }));

    await expect(api.disable("schedule-1")).resolves.toBeUndefined();
    expect(fetcher).toHaveBeenCalledWith("/api/runtime/reports/schedules/schedule-1", {
      method: "DELETE",
      credentials: "same-origin",
      headers: { Authorization: "Bearer test" },
    });
  });

  it("surfaces API errors and rejects malformed response data", async () => {
    const failed = createReportScheduleApi(
      vi.fn(async () => jsonResponse({ detail: "Harmonogram jest niedostępny." }, 423)),
      () => ({}),
    );
    await expect(failed.list()).rejects.toThrow("Harmonogram jest niedostępny.");

    const malformed = createReportScheduleApi(vi.fn(async () => jsonResponse([{ id: "missing-fields" }])), () => ({}));
    await expect(malformed.list()).rejects.toThrow("nieprawidłową listę harmonogramów");

    const invalidPeriod = createReportScheduleApi(
      vi.fn(async () => jsonResponse([{ ...schedule, global_date_period: "forever" }])),
      () => ({}),
    );
    await expect(invalidPeriod.list()).rejects.toThrow("nieprawidłową listę harmonogramów");
  });
});
