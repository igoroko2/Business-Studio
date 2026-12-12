import type { CreateReportScheduleInput, ReportDatePeriod, ReportSchedule, ReportScheduleRun } from "@business-studio/renderer";

type Fetcher = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;
const XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const PDF_MEDIA_TYPE = "application/pdf";
const REPORT_DATE_PERIODS = new Set<ReportDatePeriod>([
  "today", "yesterday", "last_7_days", "last_30_days", "this_month", "previous_month",
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function optionalNumberBound(value: unknown): boolean {
  return value === undefined || value === null || (typeof value === "string" && value.length <= 40);
}

function parseSchedules(value: unknown): ReportSchedule[] {
  if (!Array.isArray(value) || value.some((item) =>
    !isRecord(item) || typeof item.id !== "string" || typeof item.report_id !== "string" ||
    typeof item.page_id !== "string" || typeof item.daily_time !== "string" ||
    typeof item.timezone !== "string" || typeof item.next_run_at !== "string" ||
    typeof item.enabled !== "boolean" || typeof item.created_at !== "string" ||
    !(item.global_select_filter_value === undefined || item.global_select_filter_value === null ||
      (typeof item.global_select_filter_value === "string" && item.global_select_filter_value.length <= 1000)) ||
    !(item.global_date_period === undefined || item.global_date_period === null ||
      (typeof item.global_date_period === "string" && REPORT_DATE_PERIODS.has(item.global_date_period as ReportDatePeriod))) ||
    !(item.global_text_value === undefined ||
      (typeof item.global_text_value === "string" && item.global_text_value.length <= 200)) ||
    !optionalNumberBound(item.global_number_min) || !optionalNumberBound(item.global_number_max),
  )) throw new Error("Runtime zwrócił nieprawidłową listę harmonogramów.");
  return value as ReportSchedule[];
}

function parseRuns(value: unknown): ReportScheduleRun[] {
  const statuses = new Set(["pending", "running", "completed", "failed"]);
  if (!Array.isArray(value) || value.some((item) =>
    !isRecord(item) || !Number.isSafeInteger(item.id) || typeof item.schedule_id !== "string" ||
    typeof item.report_id !== "string" || typeof item.scheduled_for !== "string" ||
    typeof item.status !== "string" || !statuses.has(item.status) ||
    !Number.isSafeInteger(item.attempts) ||
    !(item.result === null || isRecord(item.result)) ||
    !(item.last_error === null || typeof item.last_error === "string") ||
    typeof item.created_at !== "string" ||
    !(item.finished_at === null || typeof item.finished_at === "string"),
  )) throw new Error("Runtime zwrócił nieprawidłową historię harmonogramu.");
  return value as ReportScheduleRun[];
}

async function responseError(response: Response): Promise<Error> {
  let detail = `Runtime API odpowiedziało ${response.status}.`;
  try {
    const body = await response.json() as { detail?: unknown };
    if (typeof body.detail === "string") detail = body.detail;
  } catch {
    // Keep the HTTP status when the server does not return a JSON body.
  }
  return new Error(detail);
}

export function createReportScheduleApi(fetcher: Fetcher, getHeaders: () => Record<string, string>) {
  const exportRun = async (scheduleId: string, runId: number, format: "xlsx" | "pdf"): Promise<Blob> => {
    if (!Number.isSafeInteger(runId) || runId <= 0) {
      throw new Error("Nieprawidłowy identyfikator wykonania raportu.");
    }
    // XLSX is the endpoint default; keep its URL unchanged and name only the PDF format.
    const query = format === "pdf" ? "?format=pdf" : "";
    const response = await fetcher(
      `/api/runtime/reports/schedules/${encodeURIComponent(scheduleId)}/runs/${runId}/export${query}`,
      { credentials: "same-origin", headers: getHeaders() },
    );
    if (!response.ok) throw await responseError(response);
    const mediaType = format === "pdf" ? PDF_MEDIA_TYPE : XLSX_MEDIA_TYPE;
    if (response.headers.get("Content-Type")?.toLowerCase().split(";")[0]?.trim() !== mediaType) {
      throw new Error(`Runtime zwrócił nieprawidłowy plik ${format.toUpperCase()}.`);
    }
    return response.blob();
  };

  return {
    async list(): Promise<ReportSchedule[]> {
      const response = await fetcher("/api/runtime/reports/schedules", {
        credentials: "same-origin",
        headers: getHeaders(),
      });
      if (!response.ok) throw await responseError(response);
      return parseSchedules(await response.json() as unknown);
    },

    async create(input: CreateReportScheduleInput): Promise<ReportSchedule> {
      const response = await fetcher("/api/runtime/reports/schedules", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", ...getHeaders() },
        body: JSON.stringify(input),
      });
      if (!response.ok) throw await responseError(response);
      const created = parseSchedules([await response.json() as unknown])[0];
      if (!created) throw new Error("Runtime nie zwrócił utworzonego harmonogramu.");
      return created;
    },

    async runs(scheduleId: string): Promise<ReportScheduleRun[]> {
      const response = await fetcher(`/api/runtime/reports/schedules/${encodeURIComponent(scheduleId)}/runs`, {
        credentials: "same-origin",
        headers: getHeaders(),
      });
      if (!response.ok) throw await responseError(response);
      return parseRuns(await response.json() as unknown);
    },

    async exportRunXlsx(scheduleId: string, runId: number): Promise<Blob> {
      return exportRun(scheduleId, runId, "xlsx");
    },

    /** Server-rendered PDF of a saved snapshot; it never re-queries current data. */
    async exportRunPdf(scheduleId: string, runId: number): Promise<Blob> {
      return exportRun(scheduleId, runId, "pdf");
    },

    async disable(scheduleId: string): Promise<void> {
      const response = await fetcher(`/api/runtime/reports/schedules/${encodeURIComponent(scheduleId)}`, {
        method: "DELETE",
        credentials: "same-origin",
        headers: getHeaders(),
      });
      if (!response.ok) throw await responseError(response);
    },
  };
}
