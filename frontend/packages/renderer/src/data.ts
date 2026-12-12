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
  analyticsFilters?: AnalyticsFilter[];
  filterField?: string;
  filterOperator?: "contains" | "equals";
  filterValue?: string;
  sortField?: string;
  sortOrder?: "asc" | "desc";
}

/** Use a runtime-selected related record only for an explicitly interactive relation filter. */
export function tableFilterConfig(
  field: EntityField | undefined,
  operator: "contains" | "equals",
  configuredValue: unknown,
  interactive: boolean,
  selectedValue: string,
): Pick<TableQueryConfig, "filterOperator" | "filterValue"> {
  if (interactive && field?.type === "relation") {
    return { filterOperator: "equals", filterValue: selectedValue };
  }
  return { filterOperator: operator, filterValue: String(configuredValue ?? "") };
}

/** A required interactive relation filter must never fall back to an unfiltered list. */
export function requiredRelationFilterIsMissing(
  field: EntityField | undefined,
  interactive: boolean,
  required: boolean,
  selectedValue: string,
): boolean {
  return required && interactive && field?.type === "relation" && !selectedValue.trim();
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

export interface RecordHistoryEntry {
  id: number;
  event: "created" | "updated" | "deleted";
  actor_user_id: string | null;
  actor_role: string;
  occurred_at: string;
  changed_fields: string[];
  before_values: Record<string, unknown> | null;
  after_values: Record<string, unknown> | null;
  snapshot_complete: boolean;
}

export interface RecordHistoryPage {
  entries: RecordHistoryEntry[];
  total: number;
}

export function historyEventLabel(event: string): string {
  if (event === "created") return "Utworzono rekord";
  if (event === "updated") return "Zmieniono rekord";
  if (event === "deleted") return "Usunięto rekord";
  return "Zdarzenie rekordu";
}

export interface RecordTimelineDefinition {
  entity: string;
  relatedEntity: string;
  relationField: string;
  label: string;
  relatedLabel: string;
}

export type RecordTimelineEntry = {
  id: number;
  occurred_at: string;
} & (
  | { source: "history"; event: RecordHistoryEntry["event"]; label: null }
  | { source: "related"; event: null; label: string | null }
);

export interface RecordTimelinePage {
  entries: RecordTimelineEntry[];
  next_cursor: string | null;
}

export interface RelationLookupRequest {
  targetEntity: string;
  displayField: string;
  relationFields: string[];
  recordIds: number[];
}

/** Collect only related record IDs visible on the current table page. */
export function buildRelationLookupRequests(
  source: Entity | undefined,
  entities: Entity[],
  columns: string[],
  rows: DataRecord[],
): RelationLookupRequest[] {
  if (!source || rows.length === 0) return [];
  const targets = new Map<string, { displayField: string; relationFields: Set<string>; recordIds: Set<number> }>();
  for (const column of columns) {
    const field = source.fields.find((item) => item.name === column);
    if (field?.type !== "relation" || !field.target) continue;
    const target = entities.find((item) => item.name === field.target);
    const displayField = target?.display_field ?? target?.fields.find((item) => item.type !== "relation")?.name;
    if (!displayField) continue;
    const request = targets.get(field.target) ?? {
      displayField,
      relationFields: new Set<string>(),
      recordIds: new Set<number>(),
    };
    request.relationFields.add(field.name);
    for (const row of rows) {
      const rawId = row[field.name];
      const id = typeof rawId === "number"
        ? rawId
        : typeof rawId === "string" && /^\d+$/.test(rawId)
          ? Number(rawId)
          : Number.NaN;
      if (Number.isSafeInteger(id) && id > 0) request.recordIds.add(id);
    }
    targets.set(field.target, request);
  }
  return [...targets].map(([targetEntity, request]) => ({
    targetEntity,
    displayField: request.displayField,
    relationFields: [...request.relationFields],
    recordIds: [...request.recordIds].slice(0, 200),
  })).filter((request) => request.recordIds.length > 0);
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
  /** Runtime computes metrics on the server over the full permission-scoped dataset. */
  queryAggregate?(entity: string, query: AggregateQuery, signal?: AbortSignal): Promise<AggregateResult>;
  /** Runtime compares adjacent periods using the same READ/own-scoped analytics contract. */
  queryComparison?(entity: string, query: AggregateComparisonQuery, signal?: AbortSignal): Promise<AggregateComparisonResult>;
  /** Runtime combines two aggregates of one entity on the server (one SQL snapshot). */
  queryFormula?(entity: string, query: FormulaQuery, signal?: AbortSignal): Promise<FormulaResult>;
  /** Resolve a bounded set of related records through the same permission-scoped Runtime API. */
  resolveRecords?(entity: string, ids: Array<number | string>, signal?: AbortSignal): Promise<DataRecord[]>;
  /** Runtime combines a record's audit events with one declared relation. */
  timeline?(
    definition: RecordTimelineDefinition,
    recordId: DataRecord["id"],
    cursor: string | null,
    signal?: AbortSignal,
  ): Promise<RecordTimelinePage>;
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
    case "tags":
      return row === 0 ? ["Nowy klient"] : ["Aktywny", `Segment ${row}`];
    case "relation":
      return row + 1;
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

export type AnalyticsFilterOperator = "equals" | "contains" | "gt" | "gte" | "lt" | "lte";

export interface AnalyticsFilter {
  field: string;
  operator: AnalyticsFilterOperator;
  /** Values are serialized as text and validated against the Blueprint field type by Runtime. */
  value: string;
}

export interface GlobalDateRange {
  start: string;
  end: string;
}

export interface GlobalSelectFilterDefinition {
  id: string;
  entity: string;
  field: string;
  kind: "enum" | "relation" | "boolean";
  options?: readonly string[];
  targetEntity?: string;
  targetDisplayField?: string;
}

export const GLOBAL_SELECT_FILTER_MAX_OPTIONS = 100;

/** Values must survive the Runtime analytics filter's trim and size checks unchanged. */
export function isGlobalSelectFilterOption(value: unknown): value is string {
  return typeof value === "string"
    && value.length > 0
    && value.length <= 1000
    && value.trim() === value;
}

export function hasSupportedGlobalSelectFilterOptions(options: unknown): options is string[] {
  return Array.isArray(options)
    && options.length > 0
    && options.length <= GLOBAL_SELECT_FILTER_MAX_OPTIONS
    && options.every(isGlobalSelectFilterOption);
}

/** A relation choice is a canonical, positive safe integer record id. */
export function isGlobalRelationFilterValue(value: unknown): value is string {
  if (typeof value !== "string" || !/^[1-9]\d{0,15}$/.test(value)) return false;
  const recordId = Number(value);
  return Number.isSafeInteger(recordId) && recordId > 0;
}

export function isGlobalSelectFilterValue(
  definition: GlobalSelectFilterDefinition,
  value: unknown,
): value is string {
  if (typeof value !== "string") return false;
  if (definition.kind === "enum") return definition.options?.includes(value) ?? false;
  if (definition.kind === "boolean") return value === "true" || value === "false";
  return isGlobalRelationFilterValue(value);
}

export const GLOBAL_BOOLEAN_FILTER_OPTIONS = ["true", "false"] as const;

/** Reader label for a selected page filter value; a yes/no field shows "Tak" or "Nie". */
export function globalSelectFilterValueLabel(definition: GlobalSelectFilterDefinition | undefined, value: string): string {
  if (definition?.kind === "boolean") return value === "true" ? "Tak" : value === "false" ? "Nie" : value;
  return value;
}

/** Adds one selected, page-scoped enum, yes/no or related-record ID to typed filters. */
export function withGlobalSelectFilter(
  filters: readonly AnalyticsFilter[],
  entity: string,
  filterId: string | undefined,
  selectedValue: string | undefined,
  definitions: readonly GlobalSelectFilterDefinition[],
): AnalyticsFilter[] {
  const definition = filterId
    ? definitions.find((item) => item.id === filterId && item.entity === entity)
    : undefined;
  if (!definition || !isGlobalSelectFilterValue(definition, selectedValue)) return [...filters];
  return [...filters, { field: definition.field, operator: "equals", value: selectedValue }];
}

/** Adds the page-wide inclusive date bounds to a component's existing filters. */
export function withGlobalDateRange(
  filters: readonly AnalyticsFilter[],
  field: string | undefined,
  range: GlobalDateRange | undefined,
): AnalyticsFilter[] {
  if (!field || !range) return [...filters];
  const result = [...filters];
  if (range.start) result.push({ field, operator: "gte", value: range.start });
  if (range.end) result.push({ field, operator: "lte", value: range.end });
  return result;
}

/** Local, typed sample filtering for Builder Canvas; Runtime repeats this on the server. */
export function filterAnalyticsRecords(
  records: DataRecord[],
  filters: readonly AnalyticsFilter[],
): DataRecord[] {
  if (filters.length === 0) return records;
  return records.filter((record) => filters.every(({ field, operator, value }) => {
    const actual = record[field];
    if (actual === null || actual === undefined || value.trim() === "") return false;
    if (operator === "contains") {
      return String(actual).toLocaleLowerCase().includes(value.trim().toLocaleLowerCase());
    }
    if (operator === "equals") {
      return String(actual).toLocaleLowerCase() === value.trim().toLocaleLowerCase();
    }
    if (typeof actual === "number") {
      const expected = Number(value);
      if (!Number.isFinite(expected)) return false;
      if (operator === "gt") return actual > expected;
      if (operator === "gte") return actual >= expected;
      if (operator === "lt") return actual < expected;
      return actual <= expected;
    }
    if (typeof actual !== "string") return false;
    const actualTimestamp = Date.parse(actual);
    const expectedTimestamp = Date.parse(value);
    if (Number.isFinite(actualTimestamp) && Number.isFinite(expectedTimestamp)) {
      if (operator === "gt") return actualTimestamp > expectedTimestamp;
      if (operator === "gte") return actualTimestamp >= expectedTimestamp;
      if (operator === "lt") return actualTimestamp < expectedTimestamp;
      return actualTimestamp <= expectedTimestamp;
    }
    if (operator === "gt") return actual > value;
    if (operator === "gte") return actual >= value;
    if (operator === "lt") return actual < value;
    return actual <= value;
  }));
}

export type DateGroupInterval = "day" | "month" | "quarter" | "year";

export const DATE_GROUP_INTERVALS: readonly DateGroupInterval[] = ["day", "month", "quarter", "year"];

export function isDateGroupInterval(value: unknown): value is DateGroupInterval {
  return typeof value === "string" && (DATE_GROUP_INTERVALS as readonly string[]).includes(value);
}

/** Same bucket keys as the Runtime API: "2026-03-14", "2026-03", "2026-Q1", "2026". */
export function dateIntervalKey(value: unknown, interval: DateGroupInterval): string | undefined {
  if (typeof value !== "string") return undefined;
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (!match) return undefined;
  const [, year, month, day] = match;
  switch (interval) {
    case "day": return `${year}-${month}-${day}`;
    case "month": return `${year}-${month}`;
    case "quarter": return `${year}-Q${Math.floor((Number(month) - 1) / 3) + 1}`;
    case "year": return year;
  }
}

const POLISH_MONTHS = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"];
const ROMAN_QUARTERS = ["I", "II", "III", "IV"];

/** Polish display label for a bucket key: "2026-03" → "mar 2026", "2026-Q1" → "I kw. 2026". */
export function formatDateIntervalKey(key: string, interval: DateGroupInterval): string {
  if (interval === "month") {
    const match = /^(\d{4})-(\d{2})$/.exec(key);
    const month = match ? POLISH_MONTHS[Number(match[2]) - 1] : undefined;
    return match && month ? `${month} ${match[1]}` : key;
  }
  if (interval === "quarter") {
    const match = /^(\d{4})-Q([1-4])$/.exec(key);
    return match ? `${ROMAN_QUARTERS[Number(match[2]) - 1]} kw. ${match[1]}` : key;
  }
  return key;
}

/** Builder preview: replace a date field with its interval bucket before local grouping. */
export function bucketRecordsByDateInterval(
  records: DataRecord[],
  field: string,
  interval: DateGroupInterval,
): DataRecord[] {
  if (interval === "day") return records;
  return records.map((record) => {
    const key = dateIntervalKey(record[field], interval);
    return key === undefined ? record : { ...record, [field]: key };
  });
}

export interface AggregateQuery {
  aggregate: Aggregate;
  valueField?: string;
  groupBy?: string;
  /** Buckets a date group field on the server; omitted for "day". */
  groupInterval?: DateGroupInterval;
  seriesField?: string;
  sortBy?: "group" | "value";
  sortDirection?: "asc" | "desc";
  includeTotal?: boolean;
  limit?: number;
  filters?: AnalyticsFilter[];
}

export interface AggregateGroup {
  key: string;
  value: number | string;
  series_key?: string;
}

export interface AggregateResult {
  value: number | string | null;
  groups: AggregateGroup[];
  truncated: boolean;
  total?: number | string | null;
}

export interface AggregateComparisonQuery {
  aggregate: Aggregate;
  valueField?: string;
  dateField: string;
  windowDays: number;
  timezone: string;
  filters?: AnalyticsFilter[];
}

export interface AggregateComparisonResult {
  current: number | string;
  previous: number | string;
  change: number | string;
  change_percent: number | string | null;
}

export type FormulaOperator = "add" | "subtract" | "multiply" | "divide" | "percent";

export const FORMULA_OPERATORS: readonly FormulaOperator[] = ["add", "subtract", "multiply", "divide", "percent"];
export const FORMULA_MAX_SCALE = 10;

export interface FormulaOperand {
  aggregate: Aggregate;
  field?: string;
}

/** Mirrors GET /api/runtime/analytics/{entity}/formula: enum operators and Blueprint fields only. */
export interface FormulaQuery {
  operator: FormulaOperator;
  left: FormulaOperand;
  right: FormulaOperand;
  scale: number;
  filters?: AnalyticsFilter[];
}

export interface FormulaResult {
  /** Decimal text, or null when the result is undefined (e.g. division by zero). */
  value: string | null;
  undefinedReason: "division_by_zero" | null;
}

export function isFormulaOperator(value: unknown): value is FormulaOperator {
  return typeof value === "string" && (FORMULA_OPERATORS as readonly string[]).includes(value);
}

export function normalizeFormulaScale(value: unknown): number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= FORMULA_MAX_SCALE ? value : 2;
}

/**
 * Builder preview of a computed metric over local sample records. Runtime never uses it:
 * there the server computes both aggregates in one snapshot with exact decimals.
 */
export function localFormulaValue(records: DataRecord[], query: FormulaQuery): FormulaResult {
  const left = aggregate(records, query.left.aggregate, query.left.field);
  const right = aggregate(records, query.right.aggregate, query.right.field);
  let result: number;
  switch (query.operator) {
    case "add": result = left + right; break;
    case "subtract": result = left - right; break;
    case "multiply": result = left * right; break;
    case "divide":
    case "percent":
      if (right === 0) return { value: null, undefinedReason: "division_by_zero" };
      result = query.operator === "percent" ? (left / right) * 100 : left / right;
      break;
  }
  if (!Number.isFinite(result)) return { value: null, undefinedReason: null };
  return { value: result.toFixed(normalizeFormulaScale(query.scale)), undefinedReason: null };
}

/**
 * Formats a decimal string with exactly `scale` fraction digits (half-up), without
 * passing through floating point, so a server result like "62.50" stays "62,50".
 */
export function formatScaledDecimal(
  value: string,
  scale: number,
  locale: MetricFormatOptions["locale"] = "pl-PL",
): string {
  const match = /^([+-]?)(\d{1,128})(?:\.(\d{0,256}))?$/.exec(value.trim());
  if (!match) return "—";
  const digits = normalizeFormulaScale(scale);
  const fractionText = match[3] ?? "";
  let scaled = BigInt(`${match[2]}${fractionText.padEnd(digits, "0").slice(0, digits)}` || "0");
  if ((fractionText[digits] ?? "0") >= "5") scaled += 1n;
  const divisor = 10n ** BigInt(digits);
  const integer = scaled / divisor;
  const fraction = digits > 0 ? String(scaled % divisor).padStart(digits, "0") : "";
  const negative = match[1] === "-" && scaled !== 0n;
  let grouped: string;
  let separator: string;
  try {
    grouped = new Intl.NumberFormat(locale, { useGrouping: true, maximumFractionDigits: 0 }).format(integer);
    separator = new Intl.NumberFormat(locale).formatToParts(1.1).find((part) => part.type === "decimal")?.value ?? ",";
  } catch {
    grouped = integer.toString();
    separator = ",";
  }
  return `${negative ? "-" : ""}${grouped}${fraction ? `${separator}${fraction}` : ""}`;
}

export interface MetricFormatOptions {
  minimumFractionDigits?: 0 | 2;
  fixedFractionForNonInteger?: boolean;
  locale?: "pl-PL" | "en-GB" | "en-US";
  /** Supported ISO 4217 currencies used by the Builder's metric controls. */
  currency?: "PLN" | "EUR" | "USD" | "GBP";
}

/** Format a bounded decimal string without passing through imprecise JS Number arithmetic. */
export function formatMetricValue(
  value: number | string | null,
  options: MetricFormatOptions = {},
): string {
  if (typeof value === "number" && !Number.isFinite(value)) return "—";
  const raw = value === null ? "0" : String(value).trim();
  if (raw.length === 0 || raw.length > 128) return "—";
  const match = /^([+-]?)(\d+)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(raw);
  if (!match) return "—";

  const sign = match[1] === "-" ? "-" : "";
  let integerText = match[2] ?? "0";
  let fractionText = match[3] ?? "";
  const exponent = Number(match[4] ?? 0);
  if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 128) return "—";
  if (match[4] !== undefined && exponent !== 0) {
    const digits = integerText + fractionText;
    const decimalPosition = integerText.length + exponent;
    if (decimalPosition <= 0) {
      fractionText = `${"0".repeat(-decimalPosition)}${digits}`;
      integerText = "0";
    } else if (decimalPosition >= digits.length) {
      integerText = `${digits}${"0".repeat(decimalPosition - digits.length)}`;
      fractionText = "";
    } else {
      integerText = digits.slice(0, decimalPosition);
      fractionText = digits.slice(decimalPosition);
    }
  }
  if (integerText.length > 128 || fractionText.length > 256) return "—";
  const hasInputFraction = /[1-9]/.test(fractionText);

  let integer: bigint;
  try {
    integer = BigInt(integerText);
  } catch {
    return "—";
  }
  let cents = Number((fractionText + "00").slice(0, 2));
  if ((fractionText[2] ?? "0") >= "5") cents += 1;
  if (cents >= 100) {
    integer += 1n;
    cents = 0;
  }
  const hasFraction = cents !== 0;
  const fraction = String(cents).padStart(2, "0");
  const showFraction = options.minimumFractionDigits === 2 ||
    ((hasFraction || hasInputFraction) && options.fixedFractionForNonInteger !== false);
  const negative = sign === "-" && (integer !== 0n || cents !== 0);
  const locale = options.locale ?? "pl-PL";
  let localizedInteger: string;
  let decimalSeparator: string;
  try {
    localizedInteger = new Intl.NumberFormat(locale, {
      useGrouping: true,
      maximumFractionDigits: 0,
    }).format(negative ? -integer : integer);
    decimalSeparator = new Intl.NumberFormat(locale)
      .formatToParts(1.1)
      .find((part) => part.type === "decimal")?.value ?? ".";
  } catch {
    localizedInteger = new Intl.NumberFormat("pl-PL", {
      useGrouping: true,
      maximumFractionDigits: 0,
    }).format(negative ? -integer : integer);
    decimalSeparator = ",";
  }
  const renderedFraction = showFraction ? fraction : hasFraction ? fraction.replace(/0+$/, "") : "";
  const formatted = `${localizedInteger}${renderedFraction ? `${decimalSeparator}${renderedFraction}` : ""}`;
  return options.currency ? `${formatted}\u00a0${options.currency}` : formatted;
}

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

/** Grupuje rekordy i oblicza wybraną agregację dla wartości liczbowych. */
export function groupAggregate(
  records: DataRecord[],
  groupBy: string,
  kind: Aggregate,
  valueField?: string,
): { key: string; value: number }[] {
  const groups = new Map<string, { count: number; numericCount: number; sum: number; min: number; max: number }>();
  for (const record of records) {
    const key = String(record[groupBy] ?? "—");
    let group = groups.get(key);
    if (!group) {
      group = { count: 0, numericCount: 0, sum: 0, min: Number.POSITIVE_INFINITY, max: Number.NEGATIVE_INFINITY };
      groups.set(key, group);
    }
    group.count += 1;
    if (kind === "count") continue;
    const raw = valueField ? record[valueField] : undefined;
    if (typeof raw !== "number" || !Number.isFinite(raw)) continue;
    group.numericCount += 1;
    group.sum += raw;
    group.min = Math.min(group.min, raw);
    group.max = Math.max(group.max, raw);
  }
  return [...groups.entries()].map(([key, group]) => {
    if (kind === "count") return { key, value: group.count };
    if (group.numericCount === 0) return { key, value: 0 };
    switch (kind) {
      case "sum": return { key, value: group.sum };
      case "avg": return { key, value: group.sum / group.numericCount };
      case "min": return { key, value: group.min };
      case "max": return { key, value: group.max };
    }
  });
}

/** Groups sample records by category and series for Builder previews. */
export function groupStackedAggregate(
  records: DataRecord[],
  groupBy: string,
  seriesField: string,
  kind: Aggregate,
  valueField?: string,
): { key: string; series_key: string; value: number }[] {
  const groups = new Map<string, Map<string, DataRecord[]>>();
  for (const record of records) {
    const key = String(record[groupBy] ?? "—");
    const seriesKey = String(record[seriesField] ?? "—");
    let series = groups.get(key);
    if (!series) {
      series = new Map();
      groups.set(key, series);
    }
    const items = series.get(seriesKey) ?? [];
    items.push(record);
    series.set(seriesKey, items);
  }
  return [...groups.entries()].flatMap(([key, series]) =>
    [...series.entries()].map(([series_key, items]) => ({
      key,
      series_key,
      value: aggregate(items, kind, valueField),
    })),
  );
}

/** Zgodność wsteczna: brak pola wartości oznacza liczenie rekordów, w innym razie sumę. */
export function groupSum(
  records: DataRecord[],
  groupBy: string,
  valueField?: string,
): { key: string; value: number }[] {
  return groupAggregate(records, groupBy, valueField ? "sum" : "count", valueField);
}
