import type { AggregateComparisonQuery, AggregateComparisonResult, AggregateQuery, AggregateResult, DataPage, FormulaQuery, FormulaResult, DataRecord, DataSource, RecordHistoryPage, RecordTimelineDefinition, RecordTimelinePage, TableQuery } from "@business-studio/renderer";

export type RuntimeHeaders = () => Record<string, string>;

const XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const PDF_MEDIA_TYPE = "application/pdf";

async function responseError(response: Response): Promise<Error> {
  let detail = `Runtime API odpowiedziało ${response.status}.`;
  try {
    const body = await response.json() as { detail?: unknown };
    if (typeof body.detail === "string") detail = body.detail;
  } catch {
    // Keep the HTTP status message when the server does not return JSON.
  }
  return new Error(detail);
}

function validMetric(value: unknown): value is number | string {
  if (typeof value === "number") return Number.isFinite(value);
  if (typeof value !== "string" || value.length > 128) return false;
  const match = /^[+-]?\d+(?:\.\d*)?(?:[eE]([+-]?\d+))?$/.exec(value.trim());
  if (!match) return false;
  const exponent = Number(match[1] ?? 0);
  return Number.isSafeInteger(exponent) && Math.abs(exponent) <= 128;
}

function aggregateParameters(query: AggregateQuery): URLSearchParams {
  const parameters = new URLSearchParams({ aggregate: query.aggregate });
  if (query.valueField) parameters.set("value_field", query.valueField);
  if (query.groupBy) parameters.set("group_by", query.groupBy);
  if (query.groupBy && query.groupInterval && query.groupInterval !== "day") {
    parameters.set("group_interval", query.groupInterval);
  }
  if (query.seriesField) parameters.set("series_field", query.seriesField);
  if (query.sortBy) parameters.set("sort_by", query.sortBy);
  if (query.sortDirection) parameters.set("sort_direction", query.sortDirection);
  if (query.includeTotal) parameters.set("include_total", "true");
  if (query.limit !== undefined) parameters.set("limit", String(query.limit));
  for (const filter of query.filters ?? []) parameters.append("filter", JSON.stringify(filter));
  return parameters;
}

export class RuntimeDataSource implements DataSource {
  constructor(
    private readonly records: Record<string, DataRecord[]>,
    private readonly getHeaders: RuntimeHeaders,
    // Wrap the global so it is never invoked with the data source as `this` (Illegal invocation).
    private readonly fetcher: typeof fetch = (input, init) => globalThis.fetch(input, init),
  ) {}

  list(entity: string): DataRecord[] {
    return this.records[entity] ?? [];
  }

  queryPage = async (entity: string, query: TableQuery, signal?: AbortSignal): Promise<DataPage> => {
    const parameters = new URLSearchParams({
      limit: String(query.limit),
      offset: String(query.offset),
    });
    for (const filter of query.analyticsFilters ?? []) {
      parameters.append("filter", JSON.stringify(filter));
    }
    const search = query.search.trim();
    if (search) {
      parameters.set("search", search);
      for (const field of [...new Set(query.columns)]) parameters.append("search_field", field);
    }
    if (query.filterField && query.filterValue?.trim()) {
      parameters.set("filter_field", query.filterField);
      parameters.set("filter_operator", query.filterOperator ?? "contains");
      parameters.set("filter_value", query.filterValue.trim());
    }
    if (query.sortField) {
      parameters.set("sort_field", query.sortField);
      parameters.set("sort_order", query.sortOrder ?? "asc");
    }

    const response = await this.fetcher(
      `/api/runtime/${encodeURIComponent(entity)}?${parameters.toString()}`,
      { credentials: "same-origin", headers: this.getHeaders(), signal },
    );
    if (!response.ok) throw await responseError(response);
    const records = await response.json() as DataRecord[];
    if (!Array.isArray(records)) throw new Error("Runtime zwrócił nieprawidłową listę rekordów.");
    const totalHeader = response.headers.get("X-Total-Count");
    const parsedTotal = totalHeader === null ? Number.NaN : Number(totalHeader);
    const total = Number.isSafeInteger(parsedTotal) && parsedTotal >= 0 ? parsedTotal : records.length;
    return { records, total };
  };

  queryAggregate = async (
    entity: string,
    query: AggregateQuery,
    signal?: AbortSignal,
  ): Promise<AggregateResult> => {
    const parameters = aggregateParameters(query);
    const response = await this.fetcher(
      `/api/runtime/analytics/${encodeURIComponent(entity)}?${parameters.toString()}`,
      { credentials: "same-origin", headers: this.getHeaders(), signal },
    );
    if (!response.ok) throw await responseError(response);
    const result = await response.json() as Partial<AggregateResult>;
    if (!Array.isArray(result.groups) || result.groups.length > 100 ||
        !result.groups.every((group) => group && typeof group.key === "string" && validMetric(group.value) &&
          (group.series_key === undefined || typeof group.series_key === "string")) ||
        !(result.value === null || validMetric(result.value)) || typeof result.truncated !== "boolean" ||
        (result.total !== undefined && !(result.total === null || validMetric(result.total)))) {
      throw new Error("Runtime zwrócił nieprawidłowy wynik agregacji.");
    }
    return {
      value: result.value ?? null,
      groups: result.groups,
      truncated: result.truncated,
      ...(result.total !== undefined ? { total: result.total } : {}),
    } as AggregateResult;
  };

  exportAggregateXlsx = async (
    entity: string,
    query: AggregateQuery,
    signal?: AbortSignal,
  ): Promise<Blob> => this.exportAggregateFile(entity, query, "xlsx", signal);

  /** Server-rendered PDF of the same bounded, permission-scoped grouped report as the XLSX export. */
  exportAggregatePdf = async (
    entity: string,
    query: AggregateQuery,
    signal?: AbortSignal,
  ): Promise<Blob> => this.exportAggregateFile(entity, query, "pdf", signal);

  private exportAggregateFile = async (
    entity: string,
    query: AggregateQuery,
    format: "xlsx" | "pdf",
    signal?: AbortSignal,
  ): Promise<Blob> => {
    const parameters = aggregateParameters(query);
    // XLSX is the endpoint default; keep its URL unchanged and name only the PDF format.
    if (format === "pdf") parameters.set("format", "pdf");
    const response = await this.fetcher(
      `/api/runtime/analytics/${encodeURIComponent(entity)}/export?${parameters.toString()}`,
      { credentials: "same-origin", headers: this.getHeaders(), signal },
    );
    if (!response.ok) throw await responseError(response);
    const mediaType = format === "pdf" ? PDF_MEDIA_TYPE : XLSX_MEDIA_TYPE;
    if (response.headers.get("Content-Type")?.toLowerCase().split(";")[0]?.trim() !== mediaType) {
      throw new Error(`Runtime zwrócił nieprawidłowy plik ${format.toUpperCase()}.`);
    }
    return response.blob();
  };

  queryComparison = async (
    entity: string,
    query: AggregateComparisonQuery,
    signal?: AbortSignal,
  ): Promise<AggregateComparisonResult> => {
    const parameters = new URLSearchParams({
      aggregate: query.aggregate,
      date_field: query.dateField,
      window_days: String(query.windowDays),
      timezone: query.timezone,
    });
    if (query.valueField) parameters.set("value_field", query.valueField);
    for (const filter of query.filters ?? []) parameters.append("filter", JSON.stringify(filter));
    const response = await this.fetcher(
      `/api/runtime/analytics/${encodeURIComponent(entity)}/comparison?${parameters.toString()}`,
      { credentials: "same-origin", headers: this.getHeaders(), signal },
    );
    if (!response.ok) throw await responseError(response);
    const result = await response.json() as Partial<AggregateComparisonResult>;
    if (!validMetric(result.current) || !validMetric(result.previous) || !validMetric(result.change) ||
        !(result.change_percent === null || validMetric(result.change_percent))) {
      throw new Error("Runtime zwrócił nieprawidłowy wynik porównania okresów.");
    }
    return result as AggregateComparisonResult;
  };

  queryFormula = async (
    entity: string,
    query: FormulaQuery,
    signal?: AbortSignal,
  ): Promise<FormulaResult> => {
    const parameters = new URLSearchParams({
      operator: query.operator,
      left_aggregate: query.left.aggregate,
      right_aggregate: query.right.aggregate,
      scale: String(query.scale),
    });
    if (query.left.aggregate !== "count" && query.left.field) parameters.set("left_field", query.left.field);
    if (query.right.aggregate !== "count" && query.right.field) parameters.set("right_field", query.right.field);
    for (const filter of query.filters ?? []) parameters.append("filter", JSON.stringify(filter));
    const response = await this.fetcher(
      `/api/runtime/analytics/${encodeURIComponent(entity)}/formula?${parameters.toString()}`,
      { credentials: "same-origin", headers: this.getHeaders(), signal },
    );
    if (!response.ok) throw await responseError(response);
    const result = await response.json() as { value?: unknown; undefined_reason?: unknown };
    const value = result.value;
    const reason = result.undefined_reason ?? null;
    if (!(value === null || (typeof value === "string" && /^-?\d{1,128}(?:\.\d{1,256})?$/.test(value))) ||
        !(reason === null || reason === "division_by_zero")) {
      throw new Error("Runtime zwrócił nieprawidłowy wynik metryki wyliczanej.");
    }
    return { value, undefinedReason: reason };
  };

  resolveRecords = async (entity: string, ids: Array<number | string>, signal?: AbortSignal): Promise<DataRecord[]> => {
    const recordIds = [...new Set(ids.map(Number).filter((id) => Number.isSafeInteger(id) && id > 0))].slice(0, 200);
    if (recordIds.length === 0) return [];
    const parameters = new URLSearchParams({ limit: String(recordIds.length), offset: "0" });
    recordIds.forEach((id) => parameters.append("record_id", String(id)));
    const response = await this.fetcher(
      `/api/runtime/${encodeURIComponent(entity)}?${parameters.toString()}`,
      { credentials: "same-origin", headers: this.getHeaders(), signal },
    );
    if (!response.ok) throw await responseError(response);
    const records = await response.json() as DataRecord[];
    if (!Array.isArray(records)) throw new Error("Runtime zwrócił nieprawidłową listę rekordów.");
    return records;
  };

  timeline = async (
    definition: RecordTimelineDefinition,
    recordId: DataRecord["id"],
    cursor: string | null,
    signal?: AbortSignal,
  ): Promise<RecordTimelinePage> => {
    const parameters = new URLSearchParams({
      related_entity: definition.relatedEntity,
      relation_field: definition.relationField,
    });
    if (cursor) parameters.set("cursor", cursor);
    const path = `/api/runtime/${encodeURIComponent(definition.entity)}/${encodeURIComponent(String(recordId))}/timeline`;
    const response = await this.fetcher(`${path}?${parameters.toString()}`, {
      credentials: "same-origin", headers: this.getHeaders(), signal,
    });
    if (!response.ok) throw await responseError(response);
    const page = await response.json() as RecordTimelinePage;
    if (!Array.isArray(page.entries) || !(page.next_cursor === null || typeof page.next_cursor === "string")) {
      throw new Error("Runtime zwrócił nieprawidłową oś czasu.");
    }
    return page;
  };

  history = async (
    entity: string,
    recordId: number | string,
    limit: number,
    offset: number,
    signal?: AbortSignal,
  ): Promise<RecordHistoryPage> => {
    const parameters = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    const response = await this.fetcher(
      `/api/runtime/${encodeURIComponent(entity)}/${encodeURIComponent(String(recordId))}/history?${parameters.toString()}`,
      { credentials: "same-origin", headers: this.getHeaders(), signal },
    );
    if (!response.ok) throw await responseError(response);
    const entries = await response.json() as RecordHistoryPage["entries"];
    if (!Array.isArray(entries)) throw new Error("Runtime zwrócił nieprawidłową historię rekordu.");
    const header = response.headers.get("X-Total-Count");
    const parsedTotal = header === null ? Number.NaN : Number(header);
    const total = Number.isSafeInteger(parsedTotal) && parsedTotal >= 0 ? parsedTotal : entries.length;
    return { entries, total };
  };
}
