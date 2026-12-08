/**
 * Źródło danych dla Renderera.
 *
 * Renderer nie wie, skąd pochodzą rekordy. W Builderze dostaje przykładowe
 * dane (`SampleDataSource`), w aplikacji klienta — dane z API Runtime (etap 4).
 */

import type { Entity, EntityField } from "./blueprint";

export type DataRecord = Record<string, unknown> & { id: number | string };

export interface TableQueryConfig {
  columns: string[];
  filterField?: string;
  filterOperator?: "contains" | "equals";
  filterValue?: string;
  sortField?: string;
  sortOrder?: "asc" | "desc";
}

export interface TableQuery extends TableQueryConfig {
  search: string;
  limit: number;
  offset: number;
}

export interface DataPage {
  records: DataRecord[];
  total: number;
}

export const RELATION_LOOKUP_PAGE_SIZE = 25;

/** Build a bounded Runtime request for a searchable, permission-scoped relation picker. */
export function relationLookupQuery(displayField: string | undefined, search: string, page: number): TableQuery {
  const safePage = Number.isSafeInteger(page) && page > 0 ? page : 0;
  return {
    columns: displayField ? [displayField] : [],
    search: displayField ? search.trim().slice(0, 200) : "",
    limit: RELATION_LOOKUP_PAGE_SIZE,
    offset: safePage * RELATION_LOOKUP_PAGE_SIZE,
  };
}

export interface TableSort {
  field: string;
  order: "asc" | "desc";
}

/** Switch the selected column to ascending, then toggle its direction. */
export function nextTableSort(current: TableSort, field: string): TableSort {
  return {
    field,
    order: current.field === field && current.order === "asc" ? "desc" : "asc",
  };
}

export interface DataSource {
  list(entity: string): DataRecord[];
  /** Runtime may fetch a permission-scoped server page; Builder keeps local sample data. */
  queryPage?(entity: string, query: TableQuery, signal?: AbortSignal): Promise<DataPage>;
}

/** Localne filtrowanie i sortowanie bez SQL ani wykonywania kodu z Blueprintu. */
export function queryTableRecords(
  records: DataRecord[],
  config: TableQueryConfig,
  search = "",
): DataRecord[] {
  const searchTerm = search.trim().toLocaleLowerCase("pl-PL");
  const filterValue = config.filterValue?.trim().toLocaleLowerCase("pl-PL") ?? "";
  const filtered = records.filter((record) => {
    if (searchTerm && !config.columns.some((column) =>
      String(record[column] ?? "").toLocaleLowerCase("pl-PL").includes(searchTerm),
    )) return false;
    if (filterValue && config.filterField) {
      const rawActual = record[config.filterField];
      if (config.filterOperator === "equals" && typeof rawActual === "number") {
        const numericFilter = Number(filterValue);
        if (!Number.isFinite(numericFilter) || rawActual !== numericFilter) return false;
        return true;
      }
      const actual = String(rawActual ?? "").toLocaleLowerCase("pl-PL");
      if (config.filterOperator === "equals" ? actual !== filterValue : !actual.includes(filterValue)) return false;
    }
    return true;
  });
  if (!config.sortField) return filtered;
  const direction = config.sortOrder === "desc" ? -1 : 1;
  return [...filtered].sort((left, right) => {
    const a = left[config.sortField!];
    const b = right[config.sortField!];
    if (typeof a === "number" && typeof b === "number") return (a - b) * direction;
    return String(a ?? "").localeCompare(String(b ?? ""), "pl-PL", { numeric: true, sensitivity: "base" }) * direction;
  });
}

const SAMPLE_ROWS = 3;

function sampleValue(field: EntityField, row: number): unknown {
  switch (field.type) {
    case "integer":
      return (row + 1) * 10;
    case "decimal":
      return (row + 1) * 1250.5;
    case "boolean":
      return row % 2 === 0;
    case "date":
      return `2026-0${row + 1}-15`;
    case "datetime":
      return `2026-0${row + 1}-15 10:00`;
    case "email":
      return `kontakt${row + 1}@example.com`;
    case "phone":
      return `+48 600 000 00${row + 1}`;
    case "enum":
      return field.options?.[row % (field.options.length || 1)] ?? "";
    case "relation":
      return `→ ${field.target ?? ""} #${row + 1}`;
    case "long_text":
      return "Przykładowy dłuższy opis…";
    default:
      return `${field.label} ${row + 1}`;
  }
}

/** Generuje kilka przykładowych rekordów na podstawie modelu danych. */
export class SampleDataSource implements DataSource {
  private readonly entities: Map<string, Entity>;

  constructor(entities: Entity[]) {
    this.entities = new Map(entities.map((e) => [e.name, e]));
  }

  list(entity: string): DataRecord[] {
    const definition = this.entities.get(entity);
    if (!definition) return [];
    return Array.from({ length: SAMPLE_ROWS }, (_, row) => {
      const record: DataRecord = { id: row + 1 };
      for (const field of definition.fields) record[field.name] = sampleValue(field, row);
      return record;
    });
  }
}

export type Aggregate = "count" | "sum" | "avg" | "min" | "max";

/** Liczy agregat z listy rekordów. Wartości nieliczbowe są pomijane. */
export function aggregate(records: DataRecord[], kind: Aggregate, field?: string): number {
  if (kind === "count") return records.length;
  const values = records
    .map((r) => (field ? r[field] : undefined))
    .filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  if (values.length === 0) return 0;
  switch (kind) {
    case "sum":
      return values.reduce((a, b) => a + b, 0);
    case "avg":
      return values.reduce((a, b) => a + b, 0) / values.length;
    case "min":
      return Math.min(...values);
    case "max":
      return Math.max(...values);
  }
}

/** Grupuje rekordy po polu i sumuje wartość (lub liczy rekordy, gdy brak pola wartości). */
export function groupSum(
  records: DataRecord[],
  groupBy: string,
  valueField?: string,
): { key: string; value: number }[] {
  const groups = new Map<string, number>();
  for (const record of records) {
    const key = String(record[groupBy] ?? "—");
    const raw = valueField ? record[valueField] : 1;
    const value = typeof raw === "number" && Number.isFinite(raw) ? raw : 0;
    groups.set(key, (groups.get(key) ?? 0) + value);
  }
  return [...groups.entries()].map(([key, value]) => ({ key, value }));
}
