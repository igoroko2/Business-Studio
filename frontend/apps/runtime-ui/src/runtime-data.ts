import type { AggregateQuery, AggregateResult, DataPage, DataRecord, DataSource, RecordHistoryPage, TableQuery } from "@business-studio/renderer";

export type RuntimeHeaders = () => Record<string, string>;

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

export class RuntimeDataSource implements DataSource {
  constructor(
    private readonly records: Record<string, DataRecord[]>,
    private readonly getHeaders: RuntimeHeaders,
    private readonly fetcher: typeof fetch = fetch,
  ) {}

  list(entity: string): DataRecord[] {
    return this.records[entity] ?? [];
  }

  queryPage = async (entity: string, query: TableQuery, signal?: AbortSignal): Promise<DataPage> => {
    const parameters = new URLSearchParams({
      limit: String(query.limit),
      offset: String(query.offset),
    });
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
    const parameters = new URLSearchParams({ aggregate: query.aggregate });
    if (query.valueField) parameters.set("value_field", query.valueField);
    if (query.groupBy) parameters.set("group_by", query.groupBy);
    if (query.limit !== undefined) parameters.set("limit", String(query.limit));
    for (const filter of query.filters ?? []) {
      parameters.append("filter", JSON.stringify(filter));
    }
    const response = await this.fetcher(
      `/api/runtime/analytics/${encodeURIComponent(entity)}?${parameters.toString()}`,
      { credentials: "same-origin", headers: this.getHeaders(), signal },
    );
    if (!response.ok) throw await responseError(response);
    const result = await response.json() as Partial<AggregateResult>;
    const validValue = (value: unknown) =>
      (typeof value === "number" && Number.isFinite(value)) ||
      (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value)));
    if (!Array.isArray(result.groups) || result.groups.length > 100 ||
        !result.groups.every((group) => group && typeof group.key === "string" && validValue(group.value)) ||
        !(result.value === null || validValue(result.value)) || typeof result.truncated !== "boolean") {
      throw new Error("Runtime zwrócił nieprawidłowy wynik agregacji.");
    }
    return {
      value: result.value ?? null,
      groups: result.groups,
      truncated: result.truncated,
    } as AggregateResult;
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
