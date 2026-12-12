/**
 * Renderer — zamienia drzewo komponentów z Blueprintu na interfejs React.
 *
 * Ten sam Renderer działa w Canvas Buildera i w aplikacji klienta
 * (docs/ARCHITEKTURA.md, punkt 3). Różni je tylko `DataSource` i to,
 * czy węzły są klikalne (tryb edycji).
 */

import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type FormEvent, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";

import { RecordTimeline } from "./RecordTimeline";
import type { Entity, EntityField, ResponsiveLayout, ResponsiveSettings, ViewNode, Workflow, WorkflowOutputValue, WorkflowParameter, WorkflowRecordCollectionValue } from "./blueprint";
import { aggregate, GLOBAL_BOOLEAN_FILTER_OPTIONS, globalSelectFilterValueLabel, bucketRecordsByDateInterval, formatDateIntervalKey, buildRelationLookupRequests, isDateGroupInterval, formatScaledDecimal, isFormulaOperator, localFormulaValue, normalizeFormulaScale, filterAnalyticsRecords, formatMetricValue, groupAggregate, groupStackedAggregate, hasSupportedGlobalSelectFilterOptions, isGlobalSelectFilterValue, nextTableSort, queryTableRecords, relationLookupQuery, RELATION_LOOKUP_PAGE_SIZE, requiredRelationFilterIsMissing, tableFilterConfig, withGlobalDateRange, withGlobalSelectFilter, type Aggregate, type AggregateComparisonQuery, type AggregateComparisonResult, type AggregateGroup, type AggregateQuery, type AggregateResult, type AnalyticsFilter, type FormulaQuery, type FormulaResult, type DataPage, type DataRecord, type DataSource, type GlobalDateRange, type GlobalSelectFilterDefinition, type MetricFormatOptions, type RecordHistoryPage } from "./data";
import { formRelationWorkflowDefaultCandidates, initialFormFieldValue, mergeUntouchedFormValues, resolveFormWorkflowDefaults, resolveFormWorkflowRelationDefaults, resolveWorkflowFormInputs, type WorkflowInputBindings } from "./formBindings";
import { EMPTY_REPORT_READER_VALUES, REPORT_NUMBER_FILTER_TYPES, REPORT_TEXT_FILTER_MAX_LENGTH, REPORT_TEXT_FILTER_TYPES, reportReaderField, reportReaderFilters, reportReaderSummary, type ReportReaderValues } from "./reportReaderFilters";
import { normalizeReportScheduleSnapshot } from "./reportScheduleSnapshot";
import { historyEventLabel, type RecordTimelineDefinition } from "./data";

const EMPTY_COLUMNS: string[] = [];
const EMPTY_RECORDS: DataRecord[] = [];
const EMPTY_TAGS: string[] = [];
const EMPTY_ANALYTICS_FILTERS: AnalyticsFilter[] = [];
const EMPTY_GLOBAL_SELECT_FILTERS: GlobalSelectFilterDefinition[] = [];

export type RecordWriteAction = "create" | "update" | "delete";
type NodeDimensions = Pick<ResponsiveLayout, "width_percent" | "min_height">;

function canWrite(ctx: RenderContext, entity: string, action: RecordWriteAction): boolean {
  return ctx.canWriteRecords?.(entity, action) ?? true;
}

export interface RenderContext {
  data: DataSource;
  entities: Entity[];
  workflows?: Workflow[];
  /** Response-only values from explicit admin-run workflow outputs; never loaded from run history. */
  workflowOutputs?: Record<string, Record<string, WorkflowOutputValue>>;
  /** Current unsaved values of forms on the rendered page, scoped to this RenderView. */
  formValues?: Record<string, Record<string, unknown>>;
  onFormValuesChange?: (formId: string, values: Record<string, unknown>) => void;
  /** One date range shared by analytics components on the current rendered page. */
  globalDateRange?: GlobalDateRange;
  onGlobalDateRangeChange?: (range: GlobalDateRange) => void;
  /** Enum selectors defined on the current rendered page. */
  globalSelectFilters?: readonly GlobalSelectFilterDefinition[];
  globalSelectValues?: Record<string, string>;
  onGlobalSelectFilterChange?: (selectionKey: string, value: string | undefined) => void;
  /** Tryb edycji: węzły można zaznaczać (Canvas). W aplikacji klienta wyłączony. */
  editing?: boolean;
  /** Runtime udostępnia interakcje i zapis; Canvas pozostaje podglądem projektu. */
  mode?: "builder" | "runtime";
  onUpdate?: (entity: string, recordId: number | string, values: Record<string, unknown>) => void | Promise<void>;
  onDelete?: (entity: string, recordId: number | string) => void | Promise<void>;
  onHistory?: (entity: string, recordId: number | string, limit: number, offset: number, signal?: AbortSignal) => Promise<RecordHistoryPage>;
  recordTimeline?: RecordTimelineDefinition;
  selectedId?: string;
  selectedIds?: string[];
  snapToGrid?: boolean;
  resizeBreakpoint?: keyof ResponsiveSettings;
  onSelect?: (id: string, additive?: boolean) => void;
  canDropComponent?: (parentId: string) => boolean;
  onDropComponent?: (componentType: string, parentId: string) => void;
  onResizeNode?: (nodeId: string, dimensions: NodeDimensions) => void;
  onSubmit?: (entity: string, values: Record<string, unknown>) => void | Promise<void>;
  /**
   * Runtime hint from the active role: hide write controls the role cannot use. The API
   * still enforces permissions; when omitted every write control stays available.
   */
  canWriteRecords?: (entity: string, action: RecordWriteAction) => boolean;
  onAction?: (workflowId: string, parameters?: Record<string, unknown>) => void | Promise<void>;
  /** Runtime may export only the bounded, permission-scoped result already shown in a grouped report. */
  canExportGroupedReport?: (entity: string) => boolean;
  onExportGroupedReport?: (report: GroupedReportOutputData) => void;
  onPrintGroupedReport?: (report: GroupedReportOutputData) => void;
  onExportGroupedReportXlsx?: (report: GroupedReportActionData) => void | Promise<void>;
  /** Server-rendered PDF of the same bounded, permission-scoped report query. */
  onExportGroupedReportPdf?: (report: GroupedReportActionData) => void | Promise<void>;
  /** Runtime-only report schedule operations. Builder never receives these callbacks. */
  reportSchedulePageId?: string;
  onListReportSchedules?: () => Promise<ReportSchedule[]>;
  onCreateReportSchedule?: (input: CreateReportScheduleInput) => Promise<ReportSchedule>;
  onListReportScheduleRuns?: (scheduleId: string) => Promise<ReportScheduleRun[]>;
  onDisableReportSchedule?: (scheduleId: string) => Promise<void>;
  onExportReportScheduleRun?: (report: GroupedReportOutputData) => void;
  onPrintReportScheduleRun?: (report: GroupedReportOutputData) => void;
  onExportReportScheduleRunXlsx?: (scheduleId: string, runId: number) => Promise<void>;
  onExportReportScheduleRunPdf?: (scheduleId: string, runId: number) => Promise<void>;
}

/**
 * Snapshot downloads (CSV, XLSX, PDF) follow the same rule as the live report export: only a role
 * that may export the report's entity sees them. The Runtime API still checks every request.
 */
export function snapshotExportCallbacks(
  ctx: Pick<RenderContext, "canExportGroupedReport" | "onExportReportScheduleRun" |
    "onExportReportScheduleRunXlsx" | "onExportReportScheduleRunPdf">,
  entity: string,
): {
  onExportRun?: RenderContext["onExportReportScheduleRun"];
  onExportRunXlsx?: RenderContext["onExportReportScheduleRunXlsx"];
  onExportRunPdf?: RenderContext["onExportReportScheduleRunPdf"];
} {
  if (!entity || !ctx.canExportGroupedReport?.(entity)) return {};
  return {
    onExportRun: ctx.onExportReportScheduleRun,
    onExportRunXlsx: ctx.onExportReportScheduleRunXlsx,
    onExportRunPdf: ctx.onExportReportScheduleRunPdf,
  };
}

export interface GroupedReportOutputData {
  title: string;
  groupLabel: string;
  seriesLabel?: string;
  aggregateLabel: string;
  groups: AggregateResult["groups"];
  total?: number | string | null;
  generatedAt?: string;
}

export interface GroupedReportActionData extends GroupedReportOutputData {
  entity: string;
  query: AggregateQuery;
}

export const REPORT_DATE_PERIOD_OPTIONS = [
  { value: "today", label: "Dzisiaj" },
  { value: "yesterday", label: "Wczoraj" },
  { value: "last_7_days", label: "Ostatnie 7 dni (z dziś)" },
  { value: "last_30_days", label: "Ostatnie 30 dni (z dziś)" },
  { value: "this_month", label: "Bieżący miesiąc (do dnia wykonania)" },
  { value: "previous_month", label: "Poprzedni miesiąc" },
] as const;

export type ReportDatePeriod = typeof REPORT_DATE_PERIOD_OPTIONS[number]["value"];

export interface ReportSchedule {
  id: string;
  report_id: string;
  page_id: string;
  daily_time: string;
  timezone: string;
  next_run_at: string;
  enabled: boolean;
  created_at: string;
  global_select_filter_value?: string | null;
  global_date_period?: ReportDatePeriod | null;
  global_text_value?: string;
  global_number_min?: string | null;
  global_number_max?: string | null;
}

export interface ReportScheduleRun {
  id: number;
  schedule_id: string;
  report_id: string;
  scheduled_for: string;
  status: "pending" | "running" | "completed" | "failed";
  attempts: number;
  result: Record<string, unknown> | null;
  last_error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface CreateReportScheduleInput {
  page_id: string;
  report_id: string;
  daily_time: string;
  timezone: string;
  global_select_value?: string | null;
  global_date_period?: ReportDatePeriod | null;
  global_text_value?: string;
  global_number_min?: string;
  global_number_max?: string;
}

function prop<T>(node: ViewNode, name: string, fallback: T): T {
  const value = node.props?.[name];
  return (value === undefined ? fallback : value) as T;
}

function metricFormatOptions(node: ViewNode): MetricFormatOptions {
  const format = prop<string>(node, "number_format", "number");
  return {
    locale: prop<MetricFormatOptions["locale"]>(node, "number_locale", "pl-PL"),
    ...(format === "currency"
      ? { currency: prop<MetricFormatOptions["currency"]>(node, "currency_code", "PLN") }
      : {}),
  };
}

function boundedNumber(node: ViewNode, name: string, fallback: number, min: number, max: number): number {
  const value = node.props?.[name];
  return typeof value === "number" && Number.isFinite(value)
    ? Math.max(min, Math.min(max, value))
    : fallback;
}

function workflowRecordCollection(value: WorkflowOutputValue | undefined): WorkflowRecordCollectionValue | undefined {
  if (!value || typeof value !== "object" || !("records" in value) || !Array.isArray(value.records) ||
      typeof value.truncated !== "boolean" || value.records.length > 100) return undefined;
  const records = value.records.filter((record) =>
    Boolean(record) && typeof record === "object" && Number.isSafeInteger(record.id) && record.id > 0 &&
    Object.values(record).every((cell) => cell === null || typeof cell === "string" || typeof cell === "boolean" ||
      (typeof cell === "number" && Number.isFinite(cell))),
  );
  if (records.length !== value.records.length) return undefined;
  return value;
}

export function snapCanvasDimension(value: number, step: number, min: number, max: number, snap: boolean): number {
  const rounded = snap ? Math.round(value / step) * step : Math.round(value);
  return Math.max(min, Math.min(max, rounded));
}

function entityLabel(ctx: RenderContext, name: string): string {
  return ctx.entities.find((e) => e.name === name)?.label ?? name;
}

function fieldLabel(ctx: RenderContext, entityName: string, fieldName: string): string {
  const entity = ctx.entities.find((e) => e.name === entityName);
  return entity?.fields.find((f) => f.name === fieldName)?.label ?? fieldName;
}

function renderLeaf(node: ViewNode, ctx: RenderContext): ReactNode {
  switch (node.type) {
    case "text": {
      const variant = prop<string>(node, "variant", "body");
      let content = prop(node, "content", "");
      if (prop<string>(node, "content_source", "static") === "workflow_output") {
        const workflowId = node.props?.workflow_id;
        const outputName = node.props?.workflow_output;
        const output = typeof workflowId === "string" && typeof outputName === "string"
          ? ctx.workflowOutputs?.[workflowId]?.[outputName]
          : undefined;
        content = output === undefined || output === null || typeof output === "object"
          ? (ctx.mode === "builder" ? "Wynik pojawi się po uruchomieniu workflow." : "—")
          : String(output);
      }
      if (variant === "heading") return <h2>{content}</h2>;
      if (variant === "caption") return <small>{content}</small>;
      return <p>{content}</p>;
    }
    case "button":
      return <ButtonView node={node} ctx={ctx} />;
    case "table":
      return <TableView node={node} ctx={ctx} />;
    case "form":
      return <FormView node={node} ctx={ctx} />;
    case "stat":
      return <StatView node={node} ctx={ctx} />;
    case "chart":
      return <ChartView node={node} ctx={ctx} />;
    case "report":
      return <ReportView node={node} ctx={ctx} />;
    case "date_filter":
      return <DateRangeFilterView node={node} ctx={ctx} />;
    case "global_select_filter":
      return <GlobalSelectFilterView node={node} ctx={ctx} />;
    default:
      return <div data-unknown={node.type}>Nieznany komponent: {node.type}</div>;
  }
}

const EMPTY_GLOBAL_DATE_RANGE: GlobalDateRange = { start: "", end: "" };

function DateRangeFilterView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const range = ctx.globalDateRange ?? EMPTY_GLOBAL_DATE_RANGE;
  const label = prop(node, "label", "Zakres dat");
  const invalidRange = Boolean(range.start && range.end && range.start > range.end);
  const update = (patch: Partial<GlobalDateRange>) => {
    ctx.onGlobalDateRangeChange?.({ ...range, ...patch });
  };

  return (
    <fieldset className="bs-date-filter" aria-label={label}>
      <legend>{label}</legend>
      <label>
        <span>Od</span>
        <input
          type="date"
          aria-label={`${label}: od`}
          value={range.start}
          max={range.end || undefined}
          onChange={(event) => update({ start: event.target.value })}
        />
      </label>
      <label>
        <span>Do</span>
        <input
          type="date"
          aria-label={`${label}: do`}
          value={range.end}
          min={range.start || undefined}
          onChange={(event) => update({ end: event.target.value })}
        />
      </label>
      <button
        type="button"
        disabled={!range.start && !range.end}
        onClick={() => ctx.onGlobalDateRangeChange?.(EMPTY_GLOBAL_DATE_RANGE)}
      >
        Wyczyść zakres
      </button>
      {invalidRange && <small role="alert">Data początkowa nie może być późniejsza niż końcowa.</small>}
      <small>Zakres obejmuje oba dni i działa na wskaźnikach oraz wykresach z przypisanym polem daty.</small>
    </fieldset>
  );
}

function GlobalSelectFilterView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const label = prop(node, "label", "Filtruj");
  const definition = ctx.globalSelectFilters?.find((item) => item.id === node.id);
  const entityName = prop<string | undefined>(node, "entity", undefined);
  const fieldName = prop<string | undefined>(node, "field", undefined);
  const entity = ctx.entities.find((item) => item.name === entityName);
  const field = entity?.fields.find((item) => item.name === fieldName);
  const unsupportedOptions = field?.type === "enum" && !hasSupportedGlobalSelectFilterOptions(field.options);
  const selectionKey = definition ? globalSelectFilterStateKey(definition) : undefined;
  const selected = selectionKey ? ctx.globalSelectValues?.[selectionKey] : undefined;
  if (definition?.kind === "relation" && field?.type === "relation" && definition.targetEntity) {
    const target = ctx.entities.find((item) => item.name === definition.targetEntity);
    return (
      <div className="bs-enum-filter">
        <span>{label}</span>
        <RelationFieldInput
          field={{ ...field, label: String(label), required: false }}
          value={selected ?? ""}
          disabled={false}
          records={target ? ctx.data.list(target.name) : EMPTY_RECORDS}
          queryPage={ctx.data.queryPage}
          displayField={definition.targetDisplayField}
          emptyLabel="Wszystkie"
          onChange={(value) => {
            if (!selectionKey) return;
            ctx.onGlobalSelectFilterChange?.(
              selectionKey,
              value === undefined || value === "" ? undefined : String(value),
            );
          }}
        />
        <small>Wyniki są ograniczone do rekordów relacji widocznych dla bieżącej roli.</small>
      </div>
    );
  }
  if (field?.type === "relation") {
    return (
      <label className="bs-enum-filter">
        <span>{label}</span>
        <select aria-label={label} disabled>
          <option value="">Wybierz relację w Inspectorze</option>
        </select>
        <small role="status">Wskaż encję i pole relacji do filtrowania.</small>
      </label>
    );
  }
  const options = definition?.kind === "enum" || definition?.kind === "boolean" ? definition.options ?? [] : [];
  const selectedIndex = options.findIndex((option) => option === selected);

  return (
    <label className="bs-enum-filter">
      <span>{label}</span>
      <select
        aria-label={label}
        value={selectedIndex < 0 ? "" : `option:${selectedIndex}`}
        disabled={!definition}
        onChange={(event) => {
          if (!selectionKey || !definition) return;
          const token = event.currentTarget.value;
          if (token === "") {
            ctx.onGlobalSelectFilterChange?.(selectionKey, undefined);
            return;
          }
          const index = Number(token.slice("option:".length));
          const value = Number.isSafeInteger(index) ? options[index] : undefined;
          if (value !== undefined) ctx.onGlobalSelectFilterChange?.(selectionKey, value);
        }}
      >
        <option value="">Wszystkie</option>
        {options.map((option, index) => <option key={`${index}:${option}`} value={`option:${index}`}>{globalSelectFilterValueLabel(definition, option)}</option>)}
      </select>
      {!definition && unsupportedOptions
        ? <small role="alert">Filtr wymaga od 1 do 100 opcji tekstowych bez spacji brzegowych; każda może mieć do 1000 znaków.</small>
        : !definition && <small role="status">Wybierz encję i pole typu Wybór albo Tak/Nie w Inspectorze.</small>}
    </label>
  );
}

function ButtonView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [parametersOpen, setParametersOpen] = useState(false);
  const [parameterValues, setParameterValues] = useState<Record<string, unknown>>({});
  const workflowId = node.props?.workflow_id;
  const workflow = ctx.workflows?.find((item) => item.id === workflowId && item.trigger.event === "manual");
  const parameters = workflow?.trigger.parameters ?? [];
  const bindings = node.props?.workflow_bindings as WorkflowInputBindings | undefined;
  const unboundParameters = parameters.filter((parameter) => {
    const binding = bindings?.[parameter.name];
    return !binding || typeof binding.form_id !== "string" || typeof binding.field !== "string";
  });
  const hasConfiguredAction = node.props?.action === "run_workflow" &&
    typeof workflowId === "string" && workflowId.trim().length > 0 && Boolean(ctx.onAction);
  const enabled = ctx.mode === "runtime" && hasConfiguredAction;
  const needsConfiguration = ctx.mode === "runtime" && !hasConfiguredAction;

  async function activate(values?: Record<string, unknown>) {
    if (!enabled) return;
    if (typeof workflowId !== "string" || !workflowId || !ctx.onAction) {
      setError("Przycisk nie ma prawidłowo skonfigurowanego workflow.");
      return;
    }
    const boundInputs = resolveWorkflowFormInputs(parameters, bindings, ctx.formValues ?? {});
    if (boundInputs.missingRequired.length > 0) {
      setError(`Uzupełnij wymagane pola formularza powiązane z parametrami: ${boundInputs.missingRequired.join(", ")}.`);
      return;
    }
    if (unboundParameters.length > 0 && values === undefined) {
      setParameterValues(Object.fromEntries(unboundParameters.map((parameter) => [
        parameter.name,
        parameter.type === "boolean" ? false : "",
      ])));
      setParametersOpen(true);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await ctx.onAction(workflowId, { ...boundInputs.values, ...values });
      setParametersOpen(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  async function submitParameters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const provided = Object.fromEntries(parameters.flatMap((parameter) => {
      const value = parameterValues[parameter.name];
      return value === "" && !parameter.required ? [] : [[parameter.name, value]];
    }));
    await activate(provided);
  }

  return (
    <>
      <button type="button" disabled={busy || needsConfiguration} onClick={() => void activate()}>
        {busy ? "Uruchamiam…" : prop(node, "text", "Przycisk")}
      </button>
      {parametersOpen && (
        <form
          className="bs-workflow-parameters"
          aria-label="Parametry uruchomienia workflow"
          onSubmit={(event) => void submitParameters(event)}
        >
          {unboundParameters.map((parameter) => (
            <label key={parameter.name} className="bs-field">
              <span>{parameter.label}</span>
              {parameter.type === "boolean" ? (
                <input
                  type="checkbox"
                  checked={parameterValues[parameter.name] === true}
                  disabled={busy}
                  onChange={(event) => setParameterValues((current) => ({ ...current, [parameter.name]: event.target.checked }))}
                />
              ) : (
                <input
                  type={parameter.type === "number" ? "number" : parameter.type === "date" ? "date" : "text"}
                  value={String(parameterValues[parameter.name] ?? "")}
                  required={parameter.required !== false}
                  maxLength={parameter.type === "text" ? 5000 : undefined}
                  step={parameter.type === "number" ? "any" : undefined}
                  disabled={busy}
                  onChange={(event) => setParameterValues((current) => ({
                    ...current,
                    [parameter.name]: parameter.type === "number" && event.target.value !== ""
                      ? Number(event.target.value)
                      : event.target.value,
                  }))}
                />
              )}
            </label>
          ))}
          <div className="bs-workflow-parameter-actions">
            <button type="submit" disabled={busy}>{busy ? "Uruchamiam…" : "Uruchom"}</button>
            <button type="button" disabled={busy} onClick={() => { setParametersOpen(false); setError(null); }}>Anuluj</button>
          </div>
        </form>
      )}
      {needsConfiguration && <p role="status">Przypisz do przycisku aktywny workflow ręczny w Builderze.</p>}
      {error && <p className="bs-error" role="alert">{error}</p>}
    </>
  );
}

function TableView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const entity = prop(node, "entity", "");
  const workflowOutputSource = prop<string>(node, "data_source", "entity") === "workflow_output";
  const workflowId = node.props?.workflow_id;
  const workflowOutputName = node.props?.workflow_output;
  const workflowValue = typeof workflowId === "string" && typeof workflowOutputName === "string"
    ? ctx.workflowOutputs?.[workflowId]?.[workflowOutputName]
    : undefined;
  const workflowCollection = workflowOutputSource ? workflowRecordCollection(workflowValue) : undefined;
  const sourceRecords = workflowOutputSource
    ? (workflowCollection?.records as DataRecord[] | undefined) ?? EMPTY_RECORDS
    : ctx.data.list(entity);
  const columns = prop<string[]>(node, "columns", EMPTY_COLUMNS);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [serverPage, setServerPage] = useState<DataPage | null>(null);
  const [serverLoading, setServerLoading] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [sortOverride, setSortOverride] = useState<{ field: string; order: "asc" | "desc" } | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [historyRecord, setHistoryRecord] = useState<DataRecord | null>(null);
  const [timelineId, setTimelineId] = useState<DataRecord["id"] | null>(null);
  const [historyPage, setHistoryPage] = useState<RecordHistoryPage | null>(null);
  const [historyOffset, setHistoryOffset] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [debouncedSearch, setDebouncedSearch] = useState(search);
  const searchable = prop(node, "searchable", true);
  const filterField = prop<string | undefined>(node, "filter_field", undefined);
  const filterOperator = prop<"contains" | "equals">(node, "filter_operator", "contains");
  const filterValue = prop(node, "filter_value", "");
  const filterInteractive = prop<boolean>(node, "filter_interactive", false);
  const filterRequired = prop<boolean>(node, "filter_required", false);
  const globalDateField = prop<string | undefined>(node, "global_date_field", undefined);
  const globalFilterId = prop<string | undefined>(node, "global_filter_id", undefined);
  const globalSelectDefinitions = ctx.globalSelectFilters ?? EMPTY_GLOBAL_SELECT_FILTERS;
  const globalSelectDefinition = globalSelectDefinitions.find((item) => item.id === globalFilterId);
  const globalSelectValue = globalSelectDefinition
    ? ctx.globalSelectValues?.[globalSelectFilterStateKey(globalSelectDefinition)]
    : undefined;
  const globalFilters = useMemo(
    () => withGlobalSelectFilter(
      withGlobalDateRange([], globalDateField, ctx.globalDateRange),
      entity,
      globalFilterId,
      globalSelectValue,
      globalSelectDefinitions,
    ),
    [entity, globalDateField, globalFilterId, globalSelectValue, globalSelectDefinitions, ctx.globalDateRange?.start, ctx.globalDateRange?.end],
  );
  const entityDefinition = ctx.entities.find((item) => item.name === entity);
  const filterFieldDefinition = entityDefinition?.fields.find((field) => field.name === filterField);
  const relationFilterField = filterInteractive && filterFieldDefinition?.type === "relation" && filterFieldDefinition.target
    ? filterFieldDefinition
    : undefined;
  const relationFilterTarget = typeof relationFilterField?.target === "string"
    ? relationFilterField.target
    : undefined;
  const loadTimeline = ctx.mode === "runtime" && !workflowOutputSource ? ctx.data.timeline : undefined;
  const timeline = loadTimeline ? ctx.recordTimeline : undefined;
  const timelineForRow = timeline?.entity === entity;
  const timelineForFilter = timeline?.relatedEntity === entity
    && timeline.entity === relationFilterTarget && timeline.relationField === relationFilterField?.name;
  const sampleRelationLabels = useMemo(() => {
    const labelsBySourceField = new Map<string, Map<string, string>>();
    for (const source of ctx.entities) {
      for (const field of source.fields) {
        if (field.type !== "relation" || !field.target) continue;
        const target = ctx.entities.find((item) => item.name === field.target);
        const displayField = target?.display_field ?? target?.fields.find((item) => item.type !== "relation")?.name;
        if (!displayField) continue;
        const labels = new Map<string, string>();
        for (const record of ctx.data.list(field.target)) {
          const value = record[displayField];
          if (value !== undefined && value !== null) labels.set(String(record.id), String(value));
        }
        labelsBySourceField.set(`${source.name}.${field.name}`, labels);
      }
    }
    return labelsBySourceField;
  }, [ctx.data, ctx.entities]);
  const configuredFilterValue = String(filterValue ?? "");
  const [relationFilterValue, setRelationFilterValue] = useState(configuredFilterValue);
  useEffect(() => {
    setRelationFilterValue(configuredFilterValue);
    setPage(0);
  }, [node.id, filterField, configuredFilterValue]);
  const activeFilter = tableFilterConfig(
    filterFieldDefinition,
    filterOperator,
    configuredFilterValue,
    Boolean(relationFilterField),
    relationFilterValue,
  );
  const requiredFilterMissing = requiredRelationFilterIsMissing(
    filterFieldDefinition,
    Boolean(relationFilterField),
    filterRequired,
    relationFilterValue,
  );
  const configuredSortField = prop<string | undefined>(node, "sort_field", undefined);
  const configuredSortOrder = prop<"asc" | "desc">(node, "sort_order", "asc");
  const sortField = sortOverride?.field ?? configuredSortField;
  const sortOrder = sortOverride?.order ?? configuredSortOrder;
  const queryPage = ctx.mode === "runtime" && !workflowOutputSource ? ctx.data.queryPage : undefined;
  const rawPageSize = prop(node, "page_size", 25);
  const pageSize = typeof rawPageSize === "number" && Number.isFinite(rawPageSize)
    ? Math.max(1, Math.min(200, Math.floor(rawPageSize)))
    : 25;

  useEffect(() => {
    const timeout = setTimeout(() => setDebouncedSearch(search), 250);
    return () => clearTimeout(timeout);
  }, [search]);

  useEffect(() => {
    setSortOverride(null);
  }, [node.id, configuredSortField, configuredSortOrder]);

  useEffect(() => {
    if (!queryPage) {
      setServerPage(null);
      setServerLoading(false);
      setServerError(null);
      return;
    }
    if (requiredFilterMissing) {
      setServerPage({ records: [], total: 0 });
      setServerLoading(false);
      setServerError(null);
      return;
    }
    let active = true;
    const controller = new AbortController();
    setServerPage(null);
    setServerLoading(true);
    setServerError(null);
    void queryPage(entity, {
      columns,
      analyticsFilters: globalFilters,
      filterField,
      ...activeFilter,
      sortField,
      sortOrder,
      search: searchable ? debouncedSearch : "",
      limit: pageSize,
      offset: page * pageSize,
    }, controller.signal).then((result) => {
      if (!active) return;
      setServerPage(result);
      const lastPage = Math.max(0, Math.ceil(result.total / pageSize) - 1);
      if (page > lastPage) setPage(lastPage);
    }).catch((reason: unknown) => {
      if (active) setServerError(reason instanceof Error ? reason.message : String(reason));
    }).finally(() => {
      if (active) setServerLoading(false);
    });
    return () => {
      active = false;
      controller.abort();
    };
  }, [
    queryPage,
    entity,
    columns,
    globalFilters,
    filterField,
    requiredFilterMissing,
    activeFilter.filterOperator,
    activeFilter.filterValue,
    sortField,
    sortOrder,
    searchable,
    debouncedSearch,
    page,
    pageSize,
  ]);

  const filtered = queryPage || requiredFilterMissing ? [] : queryTableRecords(filterAnalyticsRecords(sourceRecords, globalFilters), {
    columns,
    filterField,
    ...activeFilter,
    sortField,
    sortOrder,
  }, searchable ? search : "");
  const total = requiredFilterMissing ? 0 : queryPage ? (serverPage?.total ?? 0) : filtered.length;
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  const activePage = Math.min(page, pageCount - 1);
  const rows = queryPage ? (serverPage?.records ?? EMPTY_RECORDS) : filtered.slice(activePage * pageSize, (activePage + 1) * pageSize);
  const onUpdate = canWrite(ctx, entity, "update") ? ctx.onUpdate : undefined;
  const onDelete = canWrite(ctx, entity, "delete") ? ctx.onDelete : undefined;
  const hasRowActions = !workflowOutputSource && ctx.mode === "runtime"
    && Boolean(onUpdate || onDelete || ctx.onHistory || timelineForRow);
  const relationColumns = columns.filter((column) =>
    entityDefinition?.fields.some((field) => field.name === column && field.type === "relation"),
  );
  const relationRowsKey = JSON.stringify(rows.map((row) => relationColumns.map((column) => row[column] ?? null)));
  const relationLookups = useMemo(
    () => buildRelationLookupRequests(entityDefinition, ctx.entities, columns, rows),
    [entityDefinition, ctx.entities, columns, relationRowsKey],
  );
  const relationLookupKey = JSON.stringify(relationLookups);
  const [resolvedRelationState, setResolvedRelationState] = useState<{
    dataSource: DataSource;
    lookupKey: string;
    labels: Map<string, Map<string, string>>;
  } | null>(null);
  const resolveRecords = ctx.data.resolveRecords;
  useEffect(() => {
    if (ctx.mode !== "runtime" || !resolveRecords || relationLookups.length === 0) {
      setResolvedRelationState(null);
      return;
    }
    let active = true;
    const controller = new AbortController();
    void Promise.all(relationLookups.map(async (lookup) => {
      try {
        return { lookup, records: await resolveRecords(lookup.targetEntity, lookup.recordIds, controller.signal) };
      } catch {
        // A missing READ grant leaves IDs visible, without leaking a label or failing the parent table.
        return { lookup, records: [] as DataRecord[] };
      }
    })).then((resolved) => {
      if (!active) return;
      const labels = new Map<string, Map<string, string>>();
      for (const { lookup, records } of resolved) {
        const byId = new Map<string, string>();
        for (const record of records) {
          const value = record[lookup.displayField];
          if (value !== undefined && value !== null) byId.set(String(record.id), String(value));
        }
        for (const field of lookup.relationFields) labels.set(`${entity}.${field}`, byId);
      }
      setResolvedRelationState({ dataSource: ctx.data, lookupKey: relationLookupKey, labels });
    });
    return () => {
      active = false;
      controller.abort();
    };
  }, [ctx.mode, ctx.data, resolveRecords, relationLookups, relationLookupKey, entity]);
  const relationLabels = useMemo(() => {
    if (ctx.mode !== "runtime" || !ctx.data.resolveRecords) return sampleRelationLabels;
    return resolvedRelationState?.dataSource === ctx.data && resolvedRelationState.lookupKey === relationLookupKey
      ? resolvedRelationState.labels
      : new Map<string, Map<string, string>>();
  }, [ctx.mode, ctx.data, sampleRelationLabels, resolvedRelationState, relationLookupKey]);
  const relationDisplayField = relationFilterField
    ? ctx.entities.find((item) => item.name === relationFilterField.target)?.display_field ??
      ctx.entities.find((item) => item.name === relationFilterField.target)?.fields.find((field) => field.type !== "relation")?.name
    : undefined;
  const firstResult = total === 0 ? 0 : activePage * pageSize + 1;
  const lastResult = Math.min((activePage + 1) * pageSize, total);
  const historyPageSize = 20;

  useEffect(() => {
    if (!historyRecord || !ctx.onHistory) {
      setHistoryPage(null);
      setHistoryLoading(false);
      setHistoryError(null);
      return;
    }
    let active = true;
    const controller = new AbortController();
    setHistoryLoading(true);
    setHistoryPage(null);
    setHistoryError(null);
    void ctx.onHistory(entity, historyRecord.id, historyPageSize, historyOffset, controller.signal)
      .then((result) => {
        if (active) setHistoryPage(result);
      })
      .catch((reason: unknown) => {
        if (active) setHistoryError(reason instanceof Error ? reason.message : String(reason));
      })
      .finally(() => {
        if (active) setHistoryLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [ctx.onHistory, entity, historyRecord?.id, historyOffset]);

  const resultSummary = queryPage && serverLoading && !serverPage
    ? "Ładowanie wyników…"
    : workflowOutputSource && !workflowCollection
      ? "Oczekiwanie na workflow"
      : total === 0
      ? "0 rekordów"
      : `${firstResult}–${lastResult} z ${total} rekordów`;
  function sortByColumn(field: string) {
    const current = { field: sortField ?? "id", order: sortOrder };
    setSortOverride(nextTableSort(current, field));
    setEditingId(null);
    setPage(0);
  }
  const emptyMessage = requiredFilterMissing
    ? `Wybierz ${relationFilterField?.label.toLocaleLowerCase("pl-PL") ?? "powiązany rekord"}, aby zobaczyć wyniki.`
    : serverError
    ? "Nie udało się wczytać rekordów."
    : queryPage && serverLoading && !serverPage
      ? "Ładowanie rekordów…"
      : total === 0
        ? workflowOutputSource && !workflowCollection
          ? "Dane pojawią się po ręcznym uruchomieniu workflow."
          : workflowOutputSource && workflowCollection?.records.length === 0
            ? "Workflow nie zwrócił rekordów."
            : sourceRecords.length > 0
              ? "Brak pasujących rekordów."
              : "Brak rekordów."
        : "Brak rekordów.";
  return (
    <div className="bs-table-wrap bs-table-view">
      {searchable && (
        <label className="bs-table-search">
          <span>Szukaj w tabeli</span>
          <input type="search" maxLength={200} value={search} onChange={(event) => { setSearch(event.target.value); setEditingId(null); setPage(0); }} />
        </label>
      )}
      {relationFilterField && relationFilterTarget && (
        <div className="bs-table-relation-filter">
          <span>{`Filtruj po: ${relationFilterField.label}`}</span>
          <RelationFieldInput
            key={`${node.id}:${relationFilterField.name}:${relationFilterField.target}`}
            field={{ ...relationFilterField, required: false }}
            value={relationFilterValue}
            disabled={false}
            records={ctx.mode === "runtime" ? EMPTY_RECORDS : ctx.data.list(relationFilterTarget)}
            queryPage={queryPage}
            displayField={relationDisplayField}
            emptyLabel={filterRequired ? "Wybierz rekord" : "Wszystkie rekordy"}
            onChange={(value) => {
              setRelationFilterValue(String(value ?? ""));
              setTimelineId(null);
              setPage(0);
              setEditingId(null);
            }}
          />
          {timelineForFilter && relationFilterValue && (
            <button type="button" onClick={() => {
              setHistoryRecord(null);
              setTimelineId(relationFilterValue);
            }}>Pokaż oś czasu kontaktu</button>
          )}
        </div>
      )}
      {serverError && <p className="bs-error" role="alert">{serverError}</p>}
      <div className="bs-table-scroll">
        <table className="bs-table" aria-busy={queryPage ? serverLoading : undefined}>
        <thead>
          <tr>
            {columns.map((col) => {
              const label = fieldLabel(ctx, entity, col);
              const selected = sortField === col;
              const sortable = entityDefinition?.fields.find((field) => field.name === col)?.type !== "tags";
              const ariaSort = selected ? (sortOrder === "asc" ? "ascending" : "descending") : "none";
              return (
                <th key={col} aria-sort={queryPage || workflowOutputSource ? ariaSort : undefined}>
                  { (queryPage || workflowOutputSource) && sortable ? (
                    <button className="bs-table-sort" type="button" onClick={() => sortByColumn(col)}>
                      {label}<span aria-hidden="true">{selected ? (sortOrder === "asc" ? " ↑" : " ↓") : " ↕"}</span>
                    </button>
                  ) : label}
                </th>
              );
            })}
            {hasRowActions && <th scope="col">Akcje</th>}
          </tr>
        </thead>
        <tbody>
          {rows.length > 0
            ? rows.map((row) => editingId === String(row.id) && entityDefinition ? (
              <tr key={`edit-${row.id}`}>
                <td colSpan={Math.max(1, columns.length + (hasRowActions ? 1 : 0))}>
                  <TableRowEditor
                    entity={entityDefinition}
                    record={row}
                    ctx={ctx}
                    onSave={async (values) => {
                      await onUpdate?.(entity, row.id, values);
                      setEditingId(null);
                    }}
                    onCancel={() => setEditingId(null)}
                  />
                </td>
              </tr>
            ) : (
              <tr key={String(row.id)}>
                {columns.map((col) => <td key={col}>{tableCellValue(entityDefinition, col, row[col], relationLabels)}</td>)}
                {hasRowActions && (
                  <td>
                    <RuntimeTableActions
                      record={row}
                      onEdit={onUpdate && entityDefinition ? () => setEditingId(String(row.id)) : undefined}
                      onDelete={onDelete ? () => onDelete(entity, row.id) : undefined}
                      onHistory={ctx.onHistory ? () => {
                        setTimelineId(null);
                        setHistoryOffset(0);
                        setHistoryRecord(row);
                      } : undefined}
                      onTimeline={timelineForRow ? () => {
                        setHistoryRecord(null);
                        setTimelineId(row.id);
                      } : undefined}
                    />
                  </td>
                )}
              </tr>
            ))
            : <tr><td colSpan={Math.max(1, columns.length + (hasRowActions ? 1 : 0))}>{emptyMessage}</td></tr>}
        </tbody>
      </table>
      </div>
      <div className="bs-table-summary" role="status" aria-live="polite" aria-atomic="true">
        {resultSummary}
      </div>
      {workflowCollection?.truncated && <small role="status">Wyniki ograniczono do 100 rekordów lub limitu odpowiedzi.</small>}
      {pageCount > 1 && (
        <nav className="bs-table-pagination" aria-label="Stronicowanie tabeli">
          <button type="button" disabled={activePage === 0} onClick={() => { setEditingId(null); setPage(activePage - 1); }}>Poprzednia</button>
          <span>Strona {activePage + 1} z {pageCount}</span>
          <button type="button" disabled={activePage + 1 === pageCount} onClick={() => { setEditingId(null); setPage(activePage + 1); }}>Następna</button>
        </nav>
      )}
      {timeline && loadTimeline && timelineId !== null && (timelineForRow || timelineForFilter) && (
        <RecordTimeline
          key={timelineId}
          headingId={`record-timeline-${node.id}`}
          definition={timeline}
          recordId={timelineId}
          loadTimeline={loadTimeline}
          onClose={() => setTimelineId(null)}
        />
      )}
      {historyRecord && ctx.onHistory && (
        <section className="bs-record-history" aria-labelledby={`record-history-${node.id}`}>
          <header>
            <div>
              <h3 id={`record-history-${node.id}`}>Historia rekordu {historyRecord.id}</h3>
              <p>{entityLabel(ctx, entity)}</p>
            </div>
            <button type="button" onClick={() => { setHistoryRecord(null); setHistoryOffset(0); }}>Zamknij historię</button>
          </header>
          {historyLoading && <p role="status">Wczytuję historię…</p>}
          {historyError && <p className="bs-error" role="alert">{historyError}</p>}
          {!historyLoading && !historyError && historyPage?.total === 0 && (
            <p role="status">Brak zapisanej historii dla tego rekordu.</p>
          )}
          {historyPage && historyPage.entries.length > 0 && (
            <ol className="bs-record-history-list">
              {historyPage.entries.map((entry) => (
                <li key={entry.id}>
                  <div className="bs-record-history-heading">
                    <strong>{historyEventLabel(entry.event)}</strong>
                    <time dateTime={entry.occurred_at}>{new Date(entry.occurred_at).toLocaleString("pl-PL")}</time>
                  </div>
                  <p>
                    {entry.actor_user_id ? `Id aktora: ${entry.actor_user_id}` : "Proces systemowy"}
                    {` · rola ${entry.actor_role}`}
                  </p>
                  {entry.changed_fields.length > 0 && (
                    <p>Pola: {entry.changed_fields.map((field) => fieldLabel(ctx, entity, field)).join(", ")}</p>
                  )}
                  {entry.snapshot_complete ? (
                    <details>
                      <summary>Wartości przed i po</summary>
                      <dl>
                        {entry.changed_fields.map((field) => (
                          <div key={field}>
                            <dt>{fieldLabel(ctx, entity, field)}</dt>
                            <dd><pre>{formatHistoryValue(entry.before_values?.[field])} → {formatHistoryValue(entry.after_values?.[field])}</pre></dd>
                          </div>
                        ))}
                      </dl>
                    </details>
                  ) : (
                    <p>Pełna migawka wartości przekracza limit zapisu; zachowano listę zmienionych pól.</p>
                  )}
                </li>
              ))}
            </ol>
          )}
          {historyPage && historyPage.total > historyPageSize && (
            <nav className="bs-record-history-pagination" aria-label="Stronicowanie historii rekordu">
              <button
                type="button"
                disabled={historyLoading || historyOffset === 0}
                onClick={() => setHistoryOffset(Math.max(0, historyOffset - historyPageSize))}
              >Poprzednie</button>
              <span>{historyOffset + 1}–{Math.min(historyOffset + historyPageSize, historyPage.total)} z {historyPage.total}</span>
              <button
                type="button"
                disabled={historyLoading || historyOffset >= 5000 || historyOffset + historyPageSize >= historyPage.total}
                onClick={() => setHistoryOffset(historyOffset + historyPageSize)}
              >Następne</button>
            </nav>
          )}
          {historyPage && historyPage.total > 5020 && historyOffset >= 5000 && (
            <p role="status">Starsze wpisy wymagają dalszej paginacji, której ten ekran jeszcze nie obsługuje.</p>
          )}
        </section>
      )}
    </div>
  );
}

function tableCellValue(
  entity: Entity | undefined,
  fieldName: string,
  value: unknown,
  relationLabels: Map<string, Map<string, string>>,
): string {
  const field = entity?.fields.find((item) => item.name === fieldName);
  if (field?.type === "relation" && field.target) {
    return relationLabels.get(`${entity?.name}.${field.name}`)?.get(String(value ?? "")) ?? String(value ?? "");
  }
  if (field?.type === "tags") {
    return Array.isArray(value) ? value.filter((tag): tag is string => typeof tag === "string").join(", ") : "";
  }
  return String(value ?? "");
}

function formatHistoryValue(value: unknown): string {
  if (value === undefined) return "—";
  if (value === null) return "∅";
  if (typeof value === "string") return value || "(pusty tekst)";
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value) ?? String(value);
}

function TableRowEditor({
  entity,
  record,
  ctx,
  onSave,
  onCancel,
}: {
  entity: Entity;
  record: DataRecord;
  ctx: RenderContext;
  onSave: (values: Record<string, unknown>) => Promise<void>;
  onCancel: () => void;
}): ReactNode {
  const [values, setValues] = useState<Record<string, unknown>>(() =>
    Object.fromEntries(entity.fields.map((field) => [field.name, editorFieldValue(field, record[field.name])])),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const missingTag = requiredTagsError(entity.fields, values);
    if (missingTag) {
      setError(missingTag);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const payload = Object.fromEntries(entity.fields.map((field) => {
        const value = values[field.name];
        if (value === "") return [field.name, null];
        if (field.type === "datetime" && typeof value === "string") {
          const parsed = new Date(value);
          return [field.name, Number.isNaN(parsed.getTime()) ? value : parsed.toISOString()];
        }
        return [field.name, value];
      }));
      await onSave(payload);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="bs-table-row-editor" onSubmit={submit}>
      <div className="bs-table-row-editor-fields">
        {entity.fields.map((field) => {
          const input = (
            <FieldInput
              field={field}
              value={values[field.name]}
              disabled={saving}
              relationRecords={field.target ? ctx.data.list(field.target) : EMPTY_RECORDS}
              relationQueryPage={ctx.data.queryPage}
              relationDisplayField={field.target
                ? ctx.entities.find((item) => item.name === field.target)?.display_field ??
                  ctx.entities.find((item) => item.name === field.target)?.fields.find((item) => item.type !== "relation")?.name
                : undefined}
              onChange={(value) => setValues((current) => ({ ...current, [field.name]: value }))}
            />
          );
          return field.type === "tags" ? (
            <div key={field.name} className="bs-field bs-tags-field">
              <span>{field.label || field.name}</span>
              {input}
            </div>
          ) : (
            <label key={field.name} className="bs-field">
              <span>{field.label || field.name}</span>
              {input}
            </label>
          );
        })}
      </div>
      {error && <p className="bs-error" role="alert">{error}</p>}
      <div className="bs-table-row-editor-actions">
        <button type="submit" disabled={saving}>{saving ? "Zapisuję…" : "Zapisz zmiany"}</button>
        <button type="button" disabled={saving} onClick={onCancel}>Anuluj</button>
      </div>
    </form>
  );
}

function editorFieldValue(field: EntityField, value: unknown): unknown {
  if (value === null || value === undefined) return field.type === "boolean" ? false : initialFormFieldValue(field);
  if (field.type === "datetime" && typeof value === "string") {
    // Runtime persists naive input values as UTC; make that explicit before
    // translating the instant to the browser's local datetime-local value.
    const hasTimezone = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value);
    const parsed = new Date(hasTimezone ? value : `${value}Z`);
    if (!Number.isNaN(parsed.getTime())) {
      const local = new Date(parsed.getTime() - parsed.getTimezoneOffset() * 60_000);
      return local.toISOString().slice(0, 16);
    }
  }
  return value;
}

function RuntimeTableActions({
  record,
  onEdit,
  onDelete,
  onHistory,
  onTimeline,
}: {
  record: DataRecord;
  onEdit?: () => void;
  onDelete?: () => void | Promise<void>;
  onHistory?: () => void;
  onTimeline?: () => void;
}): ReactNode {
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function confirmDelete() {
    if (!onDelete) return;
    setDeleting(true);
    setError(null);
    try {
      await onDelete();
      setConfirming(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className="bs-table-actions" role="group" aria-label={`Akcje rekordu ${record.id}`}>
      {onEdit && (
        <button type="button" aria-label={`Edytuj rekord ${record.id}`} onClick={onEdit}>Edytuj</button>
      )}
      {onHistory && (
        <button type="button" aria-label={`Historia rekordu ${record.id}`} onClick={onHistory}>Historia</button>
      )}
      {onTimeline && (
        <button type="button" aria-label={`Oś czasu rekordu ${record.id}`} onClick={onTimeline}>Oś czasu</button>
      )}
      {onDelete && (confirming ? (
        <span className="bs-table-delete-confirm">
          <span>Czy usunąć?</span>
          <button type="button" disabled={deleting} onClick={() => void confirmDelete()}>
            {deleting ? "Usuwam…" : "Potwierdź"}
          </button>
          <button type="button" disabled={deleting} onClick={() => { setConfirming(false); setError(null); }}>Anuluj</button>
        </span>
      ) : (
        <button type="button" aria-label={`Usuń rekord ${record.id}`} onClick={() => { setConfirming(true); setError(null); }}>Usuń</button>
      ))}
      {error && <small className="bs-error" role="alert">{error}</small>}
    </div>
  );
}

function FormView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const entity = prop(node, "entity", "");
  const fields = prop<string[]>(node, "fields", []);
  const definition = ctx.entities.find((item) => item.name === entity);
  const scalarWorkflowDefaults = useMemo(
    () => resolveFormWorkflowDefaults(fields, definition, node.props?.workflow_defaults, ctx.workflowOutputs),
    [fields, definition, node.props?.workflow_defaults, ctx.workflowOutputs],
  );
  const relationCandidates = useMemo(
    () => formRelationWorkflowDefaultCandidates(
      fields,
      definition,
      node.props?.workflow_defaults,
      ctx.workflowOutputs,
      ctx.workflows ?? [],
    ),
    [fields, definition, node.props?.workflow_defaults, ctx.workflowOutputs, ctx.workflows],
  );
  const relationCandidateKey = JSON.stringify(relationCandidates);
  const resolveRecords = ctx.data.resolveRecords;
  const [relationResolution, setRelationResolution] = useState<{
    key: string;
    status: "loading" | "loaded" | "error";
    values: Record<string, number>;
    records: Record<string, DataRecord>;
  }>();
  useEffect(() => {
    if (ctx.mode !== "runtime" || !resolveRecords || relationCandidates.length === 0) {
      setRelationResolution(undefined);
      return;
    }
    const controller = new AbortController();
    setRelationResolution({ key: relationCandidateKey, status: "loading", values: {}, records: {} });
    void resolveFormWorkflowRelationDefaults(relationCandidates, resolveRecords, controller.signal).then((result) => {
      if (!controller.signal.aborted) {
        setRelationResolution({ key: relationCandidateKey, status: "loaded", ...result });
      }
    }).catch(() => {
      if (!controller.signal.aborted) {
        setRelationResolution({ key: relationCandidateKey, status: "error", values: {}, records: {} });
      }
    });
    return () => controller.abort();
  }, [ctx.mode, relationCandidates, relationCandidateKey, resolveRecords]);
  const currentRelationResolution = relationResolution?.key === relationCandidateKey
    ? relationResolution
    : undefined;
  const relationDefaultsPending = ctx.mode === "runtime" && Boolean(resolveRecords) && relationCandidates.length > 0 &&
    (!currentRelationResolution || currentRelationResolution.status === "loading");
  const relationDefaultsUnavailable = ctx.mode === "runtime" && relationCandidates.length > 0 &&
    (!resolveRecords || (currentRelationResolution && currentRelationResolution.status !== "loading" &&
      Object.keys(currentRelationResolution.values).length < relationCandidates.length));
  const relationWorkflowDefaults = currentRelationResolution?.status === "loaded"
    ? currentRelationResolution.values
    : {};
  const relationWorkflowRecords = currentRelationResolution?.status === "loaded"
    ? currentRelationResolution.records
    : {};
  const workflowDefaults = useMemo(
    () => ({ ...scalarWorkflowDefaults, ...relationWorkflowDefaults }),
    [scalarWorkflowDefaults, relationWorkflowDefaults],
  );
  const [values, setValues] = useState<Record<string, unknown>>(() =>
    Object.fromEntries(
      fields.map((name) => {
        const field = definition?.fields.find((item) => item.name === name);
        return [name, workflowDefaults[name] ?? initialFormFieldValue(field)];
      }),
    ),
  );
  const [touchedFields, setTouchedFields] = useState<Set<string>>(() => new Set());
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const runtime = ctx.mode === "runtime";
  const createBlocked = runtime && Boolean(ctx.onSubmit) && !canWrite(ctx, entity, "create");

  useEffect(() => {
    ctx.onFormValuesChange?.(node.id, values);
  }, [ctx.onFormValuesChange, node.id, values]);

  useEffect(() => {
    setValues((current) => mergeUntouchedFormValues(current, fields, touchedFields, definition, workflowDefaults));
  }, [fields, definition, workflowDefaults, touchedFields]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!runtime || !ctx.onSubmit || createBlocked || relationDefaultsPending) return;
    const selected = definition?.fields.filter((field) => fields.includes(field.name)) ?? [];
    const missingTag = requiredTagsError(selected, values);
    if (missingTag) {
      setError(missingTag);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await ctx.onSubmit(entity, values);
      const resetValues = Object.fromEntries(fields.map((name) => {
        const field = definition?.fields.find((item) => item.name === name);
        return [name, workflowDefaults[name] ?? initialFormFieldValue(field)];
      }));
      setValues(resetValues);
      ctx.onFormValuesChange?.(node.id, resetValues);
      setTouchedFields(new Set());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="bs-form" onSubmit={submit}>
      {fields.map((name) => {
        const field = definition?.fields.find((item) => item.name === name);
        if (!field) return null;
        return field.type === "tags" ? (
          <div key={name} className="bs-field bs-tags-field">
            <span>{field.label || fieldLabel(ctx, entity, name)}</span>
            <FieldInput
              field={field}
              value={values[name]}
              disabled={!runtime || saving || createBlocked}
              relationRecords={EMPTY_RECORDS}
              relationQueryPage={ctx.data.queryPage}
              onChange={(value) => {
                setTouchedFields((current) => new Set(current).add(name));
                setValues((current) => ({ ...current, [name]: value }));
              }}
            />
          </div>
        ) : (
          <label key={name} className="bs-field">
            <span>{field.label || fieldLabel(ctx, entity, name)}</span>
            <FieldInput
              field={field}
              value={values[name]}
              disabled={!runtime || saving || createBlocked}
              relationRecords={field.target ? ctx.data.list(field.target) : []}
              relationQueryPage={ctx.data.queryPage}
              relationDisplayField={field.target
                ? ctx.entities.find((entity) => entity.name === field.target)?.display_field ??
                  ctx.entities.find((entity) => entity.name === field.target)?.fields.find((item) => item.type !== "relation")?.name
                : undefined}
              resolvedRelationRecord={relationWorkflowRecords[name]}
              onChange={(value) => {
                setTouchedFields((current) => new Set(current).add(name));
                const nextValues = { ...values, [name]: value };
                setValues(nextValues);
                ctx.onFormValuesChange?.(node.id, nextValues);
              }}
            />
          </label>
        );
      })}
      {error && <p className="bs-error" role="alert">{error}</p>}
      {relationDefaultsPending && <p role="status">Sprawdzam dostępność rekordu z workflow…</p>}
      {relationDefaultsUnavailable && (
        <p role="status">Nie można potwierdzić dostępności rekordu z workflow. Wybierz wartość ręcznie.</p>
      )}
      {createBlocked && (
        <p className="bs-form-readonly" role="status">
          Bieżąca rola nie może dodawać rekordów: {definition?.label ?? entity}.
        </p>
      )}
      {runtime && ctx.onSubmit && !createBlocked && (
        <button type="submit" disabled={saving || relationDefaultsPending}>
          {saving ? "Zapisuję…" : prop(node, "submit_label", "Zapisz")}
        </button>
      )}
    </form>
  );
}

function FieldInput({
  field,
  value,
  disabled,
  relationRecords,
  relationQueryPage,
  relationDisplayField,
  resolvedRelationRecord,
  onChange,
}: {
  field: EntityField;
  value: unknown;
  disabled: boolean;
  relationRecords: DataRecord[];
  relationQueryPage?: DataSource["queryPage"];
  relationDisplayField?: string;
  resolvedRelationRecord?: DataRecord;
  onChange: (value: unknown) => void;
}): ReactNode {
  if (field.type === "tags") {
    return <TagListInput key={field.name} field={field} value={value} disabled={disabled} onChange={onChange} />;
  }
  if (field.type === "long_text") {
    return (
      <textarea
        name={field.name}
        required={field.required}
        maxLength={field.max_length ?? undefined}
        value={String(value ?? "")}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      />
    );
  }
  if (field.type === "enum") {
    return (
      <select
        name={field.name}
        required={field.required}
        value={String(value ?? "")}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">Wybierz…</option>
        {(field.options ?? []).map((option) => <option key={option} value={option}>{option}</option>)}
      </select>
    );
  }
  if (field.type === "relation") {
    return (
      <RelationFieldInput
        key={`${field.name}:${field.target ?? ""}`}
        field={field}
        value={value}
        disabled={disabled}
        records={relationRecords}
        queryPage={relationQueryPage}
        displayField={relationDisplayField}
        resolvedSelectedRecord={resolvedRelationRecord}
        onChange={onChange}
      />
    );
  }
  if (field.type === "boolean") {
    return (
      <input
        name={field.name}
        type="checkbox"
        checked={Boolean(value)}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
    );
  }
  const type =
    field.type === "integer" || field.type === "decimal"
      ? "number"
      : field.type === "date"
        ? "date"
        : field.type === "datetime"
          ? "datetime-local"
          : field.type === "email"
            ? "email"
            : field.type === "phone"
              ? "tel"
              : "text";
  return (
    <input
      name={field.name}
      type={type}
      step={field.type === "decimal" ? "any" : field.type === "datetime" ? 1 : undefined}
      required={field.required}
      maxLength={field.max_length ?? undefined}
      min={field.min ?? undefined}
      max={field.max ?? undefined}
      pattern={field.pattern ?? undefined}
      value={String(value ?? "")}
      disabled={disabled}
      onChange={(event) => {
        const input = event.target.value;
        if (input === "") onChange("");
        else if (field.type === "integer") onChange(Number(input));
        else onChange(input);
      }}
    />
  );
}

const MAX_TAGS_PER_FIELD = 50;
const MAX_TAG_LENGTH = 64;

function requiredTagsError(fields: EntityField[], values: Record<string, unknown>): string | null {
  const missing = fields.find((field) => {
    const value = values[field.name];
    return field.type === "tags" && field.required && (!Array.isArray(value) || value.length === 0);
  });
  return missing ? `Pole „${missing.label}” wymaga co najmniej jednego tagu.` : null;
}

function TagListInput({
  field,
  value,
  disabled,
  onChange,
}: {
  field: EntityField;
  value: unknown;
  disabled: boolean;
  onChange: (value: string[]) => void;
}): ReactNode {
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const tags = Array.isArray(value)
    ? value.filter((tag): tag is string => typeof tag === "string")
    : EMPTY_TAGS;

  function addTag() {
    const tag = draft.trim();
    if (!tag) {
      setError("Wpisz nazwę tagu.");
      return;
    }
    if ([...tag].length > MAX_TAG_LENGTH) {
      setError(`Tag może mieć najwyżej ${MAX_TAG_LENGTH} znaków.`);
      return;
    }
    if ([...tag].some((char) => char.charCodeAt(0) < 32 || char.charCodeAt(0) === 127)) {
      setError("Tag zawiera niedozwolony znak.");
      return;
    }
    if (tags.length >= MAX_TAGS_PER_FIELD) {
      setError(`Możesz dodać najwyżej ${MAX_TAGS_PER_FIELD} tagów.`);
      return;
    }
    if (tags.some((current) => current.toLowerCase() === tag.toLowerCase())) {
      setError("Taki tag już istnieje.");
      return;
    }
    onChange([...tags, tag]);
    setDraft("");
    setError(null);
  }

  return (
      <div className="bs-tags-control" role="group" aria-label={`Tagi: ${field.label}`}>
      {tags.length > 0 ? (
        <ul className="bs-tags-list" aria-label={`Wybrane tagi: ${field.label}`}>
          {tags.map((tag, index) => (
            <li key={`${tag.toLowerCase()}-${index}`}>
              <span>{tag}</span>
              <button
                type="button"
                aria-label={`Usuń tag ${tag}`}
                disabled={disabled}
                onClick={() => {
                  onChange(tags.filter((_, tagIndex) => tagIndex !== index));
                  setError(null);
                }}
              >Usuń</button>
            </li>
          ))}
        </ul>
      ) : <p className="bs-tags-empty">Brak tagów.</p>}
      <div className="bs-tags-add">
        <input
          type="text"
          aria-label={`Nowy tag: ${field.label}`}
          required={field.required && tags.length === 0}
          maxLength={MAX_TAG_LENGTH * 2}
          value={draft}
          disabled={disabled || tags.length >= MAX_TAGS_PER_FIELD}
          placeholder="Wpisz tag"
          onChange={(event) => { setDraft(event.target.value); setError(null); }}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              addTag();
            }
          }}
        />
        <button type="button" disabled={disabled || tags.length >= MAX_TAGS_PER_FIELD} onClick={addTag}>Dodaj tag</button>
      </div>
      {error && <small className="bs-error" role="alert">{error}</small>}
      <small>{tags.length}/{MAX_TAGS_PER_FIELD} tagów</small>
    </div>
  );
}

function RelationFieldInput({
  field,
  value,
  disabled,
  records: initialRecords,
  queryPage,
  displayField,
  resolvedSelectedRecord,
  emptyLabel,
  onChange,
}: {
  field: EntityField;
  value: unknown;
  disabled: boolean;
  records: DataRecord[];
  queryPage?: DataSource["queryPage"];
  displayField?: string;
  resolvedSelectedRecord?: DataRecord;
  emptyLabel?: string;
  onChange: (value: unknown) => void;
}): ReactNode {
  const target = field.target ?? "";
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPage] = useState(0);
  const [serverPage, setServerPage] = useState<DataPage | null>(null);
  const [loading, setLoading] = useState(() => Boolean(queryPage && field.target));
  const [error, setError] = useState<string | null>(null);
  const [selectedRecord, setSelectedRecord] = useState<DataRecord | null>(() =>
    initialRecords.find((record) => String(record.id) === String(value ?? "")) ?? null,
  );
  const serverBacked = Boolean(queryPage && target);

  useEffect(() => {
    const timeout = setTimeout(() => setDebouncedSearch(search), 250);
    return () => clearTimeout(timeout);
  }, [search]);

  useEffect(() => {
    if (!queryPage || !target) {
      setServerPage(null);
      setLoading(false);
      setError(null);
      return;
    }
    let active = true;
    const controller = new AbortController();
    setServerPage(null);
    setLoading(true);
    setError(null);
    void queryPage(target, {
      ...relationLookupQuery(displayField, debouncedSearch, page),
    }, controller.signal).then((result) => {
      if (!active) return;
      setServerPage(result);
      const lastPage = Math.max(0, Math.ceil(result.total / RELATION_LOOKUP_PAGE_SIZE) - 1);
      if (page > lastPage) setPage(lastPage);
    }).catch((reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : String(reason));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => {
      active = false;
      controller.abort();
    };
  }, [queryPage, target, displayField, debouncedSearch, page]);

  const records = serverBacked ? (serverPage?.records ?? EMPTY_RECORDS) : initialRecords;
  const total = serverBacked ? (serverPage?.total ?? 0) : initialRecords.length;
  const pageCount = Math.max(1, Math.ceil(total / RELATION_LOOKUP_PAGE_SIZE));
  const activePage = Math.min(page, pageCount - 1);
  const selectedValue = String(value ?? "");

  useEffect(() => {
    if (selectedValue === "") {
      setSelectedRecord(null);
      return;
    }
    const visibleSelection = records.find((record) => String(record.id) === selectedValue);
    const resolvedSelection = resolvedSelectedRecord && String(resolvedSelectedRecord.id) === selectedValue
      ? resolvedSelectedRecord
      : undefined;
    setSelectedRecord((current) => resolvedSelection ?? visibleSelection ??
      (current && String(current.id) === selectedValue ? current : null));
  }, [selectedValue, records, resolvedSelectedRecord]);

  const options = selectedRecord && !records.some((record) => String(record.id) === String(selectedRecord.id))
    ? [selectedRecord, ...records]
    : records;
  const displayName = (record: DataRecord) => String((displayField && record[displayField]) ?? record.id);
  const firstResult = total === 0 ? 0 : activePage * RELATION_LOOKUP_PAGE_SIZE + 1;
  const lastResult = Math.min((activePage + 1) * RELATION_LOOKUP_PAGE_SIZE, total);

  return (
    <div className="bs-relation-picker">
      {serverBacked && displayField && (
        <input
          type="search"
          maxLength={200}
          value={search}
          aria-label={`Szukaj w polu ${field.label || field.name}`}
          placeholder="Wyszukaj rekord…"
          disabled={disabled}
          onChange={(event) => { setSearch(event.target.value); setPage(0); }}
        />
      )}
      {error && <small className="bs-error" role="alert">Nie udało się wczytać rekordów: {error}</small>}
      <select
        name={field.name}
        aria-label={field.label || field.name}
        required={field.required}
        value={selectedValue}
        disabled={disabled || (loading && options.length === 0) || options.length === 0}
        onChange={(event) => {
          const selected = options.find((record) => String(record.id) === event.target.value) ?? null;
          setSelectedRecord(selected);
          onChange(selected?.id ?? "");
        }}
      >
        <option value="">{emptyLabel ?? "Wybierz rekord…"}</option>
        {selectedValue && !options.some((record) => String(record.id) === selectedValue) && (
          <option value={selectedValue}>Rekord #{selectedValue}</option>
        )}
        {options.map((record) => (
          <option key={String(record.id)} value={String(record.id)}>{displayName(record)}</option>
        ))}
      </select>
      {loading && <small role="status">Wczytywanie rekordów…</small>}
      {!loading && !error && total === 0 && (
        <small role="status">Brak rekordów encji „{target || "docelowej"}” albo brak uprawnienia do ich odczytu.</small>
      )}
      {serverBacked && pageCount > 1 && (
        <nav className="bs-relation-pagination" aria-label={`Stronicowanie pola ${field.label || field.name}`}>
          <small>{firstResult}–{lastResult} z {total}</small>
          <button type="button" disabled={disabled || activePage === 0} onClick={() => setPage(activePage - 1)}>Poprzednia</button>
          <button type="button" disabled={disabled || activePage + 1 >= pageCount} onClick={() => setPage(activePage + 1)}>Następna</button>
        </nav>
      )}
    </div>
  );
}

type AggregateLoadState =
  | { key: string; status: "loading" }
  | { key: string; status: "loaded"; result: AggregateResult }
  | { key: string; status: "error"; message: string };

type ComparisonLoadState =
  | { key: string; status: "loading" }
  | { key: string; status: "loaded"; result: AggregateComparisonResult }
  | { key: string; status: "error"; message: string };

function useRuntimeAggregate(
  ctx: RenderContext,
  entity: string,
  query: AggregateQuery,
  enabled = true,
): AggregateLoadState | undefined {
  const queryKey = enabled && ctx.mode === "runtime" && ctx.data.queryAggregate && entity
    ? JSON.stringify({ entity, ...query })
    : "";
  const [state, setState] = useState<AggregateLoadState>();

  useEffect(() => {
    const request = ctx.data.queryAggregate;
    if (!queryKey || !request) {
      setState(undefined);
      return;
    }
    const controller = new AbortController();
    setState({ key: queryKey, status: "loading" });
    void request(entity, query, controller.signal).then((result) => {
      if (!controller.signal.aborted) setState({ key: queryKey, status: "loaded", result });
    }).catch((reason: unknown) => {
      if (!controller.signal.aborted) {
        setState({
          key: queryKey,
          status: "error",
          message: reason instanceof Error ? reason.message : "Nie udało się pobrać agregacji.",
        });
      }
    });
    return () => controller.abort();
  }, [ctx.data, ctx.mode, enabled, entity, query.aggregate, query.groupBy, query.groupInterval, query.limit, query.valueField, queryKey]);

  return state?.key === queryKey ? state : undefined;
}

function useRuntimeComparison(
  ctx: RenderContext,
  entity: string,
  query: AggregateComparisonQuery,
  enabled = true,
): ComparisonLoadState | undefined {
  const queryKey = enabled && ctx.mode === "runtime" && ctx.data.queryComparison && entity
    ? JSON.stringify({ entity, ...query })
    : "";
  const [state, setState] = useState<ComparisonLoadState>();

  useEffect(() => {
    const request = ctx.data.queryComparison;
    if (!queryKey || !request) {
      setState(undefined);
      return;
    }
    const controller = new AbortController();
    setState({ key: queryKey, status: "loading" });
    void request(entity, query, controller.signal).then((result) => {
      if (!controller.signal.aborted) setState({ key: queryKey, status: "loaded", result });
    }).catch((reason: unknown) => {
      if (!controller.signal.aborted) {
        setState({
          key: queryKey,
          status: "error",
          message: reason instanceof Error ? reason.message : "Nie udało się porównać okresów.",
        });
      }
    });
    return () => controller.abort();
  }, [ctx.data, ctx.mode, enabled, entity, query.aggregate, query.dateField, query.filters, query.timezone, query.valueField, query.windowDays, queryKey]);

  return state?.key === queryKey ? state : undefined;
}

type FormulaLoadState =
  | { key: string; status: "loading" }
  | { key: string; status: "loaded"; result: FormulaResult }
  | { key: string; status: "error"; message: string };

function useRuntimeFormula(
  ctx: RenderContext,
  entity: string,
  query: FormulaQuery,
  enabled: boolean,
): FormulaLoadState | undefined {
  const queryKey = enabled && ctx.mode === "runtime" && ctx.data.queryFormula && entity
    ? JSON.stringify({ entity, ...query })
    : "";
  const [state, setState] = useState<FormulaLoadState>();

  useEffect(() => {
    const request = ctx.data.queryFormula;
    if (!queryKey || !request) {
      setState(undefined);
      return;
    }
    const controller = new AbortController();
    setState({ key: queryKey, status: "loading" });
    void request(entity, query, controller.signal).then((result) => {
      if (!controller.signal.aborted) setState({ key: queryKey, status: "loaded", result });
    }).catch((reason: unknown) => {
      if (!controller.signal.aborted) {
        setState({
          key: queryKey,
          status: "error",
          message: reason instanceof Error ? reason.message : "Nie udało się obliczyć metryki.",
        });
      }
    });
    return () => controller.abort();
    // queryKey captures every query value; the query object itself is rebuilt on each render.
  }, [ctx.data, ctx.mode, entity, queryKey]);

  return state?.key === queryKey ? state : undefined;
}

function formulaDisplay(result: FormulaResult | undefined, operator: string, scale: number, node: ViewNode): string {
  if (!result || result.value === null) return "—";
  const options = metricFormatOptions(node);
  const text = formatScaledDecimal(result.value, scale, options.locale);
  if (text === "—") return text;
  if (operator === "percent") return `${text}%`;
  return options.currency ? `${text}\u00a0${options.currency}` : text;
}

function formulaUndefinedMessage(result: FormulaResult | undefined): string | undefined {
  if (result?.undefinedReason === "division_by_zero") return "Nie można obliczyć: dzielnik wynosi zero.";
  if (result && result.value === null) return "Nie można obliczyć wartości dla tych danych.";
  return undefined;
}

function StatView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const entity = prop(node, "entity", "");
  const valueFormat = metricFormatOptions(node);
  const valueSource = prop<string>(node, "value_source", "aggregate");
  const kind = prop<Aggregate>(node, "aggregate", "count");
  const valueField = prop<string | undefined>(node, "value_field", undefined);
  const filters = prop<AnalyticsFilter[]>(node, "analytics_filters", EMPTY_ANALYTICS_FILTERS);
  const globalDateField = prop<string | undefined>(node, "global_date_field", undefined);
  const globalFilterId = prop<string | undefined>(node, "global_filter_id", undefined);
  const globalSelectDefinitions = ctx.globalSelectFilters ?? EMPTY_GLOBAL_SELECT_FILTERS;
  const globalSelectDefinition = globalSelectDefinitions.find((item) => item.id === globalFilterId);
  const globalSelectValue = globalSelectDefinition
    ? ctx.globalSelectValues?.[globalSelectFilterStateKey(globalSelectDefinition)]
    : undefined;
  const effectiveFilters = useMemo(
    () => withGlobalSelectFilter(
      withGlobalDateRange(
        filters,
        valueSource === "workflow_output" ? undefined : globalDateField,
        ctx.globalDateRange,
      ),
      entity,
      globalFilterId,
      valueSource === "workflow_output" ? undefined : globalSelectValue,
      globalSelectDefinitions,
    ),
    [filters, entity, globalDateField, globalFilterId, globalSelectValue, globalSelectDefinitions, valueSource, ctx.globalDateRange?.start, ctx.globalDateRange?.end],
  );
  const comparisonEnabled = prop<boolean>(node, "comparison_enabled", false);
  const comparisonDateField = prop(node, "comparison_date_field", "");
  const comparisonWindowDays = prop(node, "comparison_window_days", 30);
  const comparisonTimezone = prop(node, "comparison_timezone", "UTC");
  const isFormula = valueSource === "formula";
  const formulaOperator = isFormulaOperator(node.props?.formula_operator) ? node.props.formula_operator : "divide";
  const formulaScale = normalizeFormulaScale(node.props?.formula_scale);
  const formulaQuery: FormulaQuery = {
    operator: formulaOperator,
    left: {
      aggregate: prop<Aggregate>(node, "formula_left_aggregate", "sum"),
      field: prop<string | undefined>(node, "formula_left_field", undefined),
    },
    right: {
      aggregate: prop<Aggregate>(node, "formula_right_aggregate", "count"),
      field: prop<string | undefined>(node, "formula_right_field", undefined),
    },
    scale: formulaScale,
    filters: effectiveFilters,
  };
  const formula = useRuntimeFormula(ctx, entity, formulaQuery, isFormula);
  const remote = useRuntimeAggregate(
    ctx,
    entity,
    { aggregate: kind, valueField, filters: effectiveFilters },
    valueSource !== "workflow_output" && !isFormula && !comparisonEnabled,
  );
  const comparison = useRuntimeComparison(
    ctx,
    entity,
    {
      aggregate: kind,
      valueField,
      dateField: comparisonDateField,
      windowDays: comparisonWindowDays,
      timezone: comparisonTimezone,
      filters: effectiveFilters,
    },
    valueSource !== "workflow_output" && !isFormula && comparisonEnabled,
  );
  if (isFormula) {
    const label = prop(node, "label", entityLabel(ctx, entity));
    if (ctx.mode === "runtime" && ctx.data.queryFormula) {
      const result = formula?.status === "loaded" ? formula.result : undefined;
      const status = formula?.status === "error"
        ? formula.message
        : formula?.status === "loaded"
          ? formulaUndefinedMessage(result)
          : "Ładowanie metryki…";
      return (
        <div className="bs-stat bs-stat-formula">
          <div className="bs-stat-value">{formulaDisplay(result, formulaOperator, formulaScale, node)}</div>
          <div className="bs-stat-label">{label}</div>
          {status && <small role={formula?.status === "error" ? "alert" : "status"}>{status}</small>}
        </div>
      );
    }
    if (ctx.mode === "runtime") {
      return (
        <div className="bs-stat bs-stat-formula">
          <div className="bs-stat-value">—</div>
          <div className="bs-stat-label">{label}</div>
          <small role="status">Runtime nie obsługuje metryk wyliczanych.</small>
        </div>
      );
    }
    const result = localFormulaValue(filterAnalyticsRecords(ctx.data.list(entity), effectiveFilters), formulaQuery);
    const message = formulaUndefinedMessage(result);
    return (
      <div className="bs-stat bs-stat-formula">
        <div className="bs-stat-value">{formulaDisplay(result, formulaOperator, formulaScale, node)}</div>
        <div className="bs-stat-label">{label}</div>
        {message && <small role="status">{message}</small>}
      </div>
    );
  }
  if (valueSource === "workflow_output") {
    const workflowId = node.props?.workflow_id;
    const outputName = node.props?.workflow_output;
    const output = typeof workflowId === "string" && typeof outputName === "string"
      ? ctx.workflowOutputs?.[workflowId]?.[outputName]
      : undefined;
    const value = typeof output === "number" && Number.isFinite(output)
      ? formatMetricValue(output, { ...valueFormat, fixedFractionForNonInteger: true })
      : "—";
    return (
      <div className="bs-stat">
        <div className="bs-stat-value">{value}</div>
        <div className="bs-stat-label">{prop(node, "label", "Wynik workflow")}</div>
      </div>
    );
  }
  if (ctx.mode === "runtime" && comparisonEnabled) {
    const result = comparison?.status === "loaded" ? comparison.result : undefined;
    const value = result ? formatMetricValue(result.current, { ...valueFormat, fixedFractionForNonInteger: true }) : "—";
    const status = comparison?.status === "error"
      ? comparison.message
      : comparison?.status === "loaded"
        ? undefined
        : ctx.data.queryComparison ? "Ładowanie porównania okresów…" : "Runtime nie obsługuje porównania okresów.";
    const changeText = result ? formatMetricValue(result.change, { ...valueFormat, fixedFractionForNonInteger: true }) : "";
    const percentText = result?.change_percent === null || !result
      ? undefined
      : formatMetricValue(result.change_percent, { ...valueFormat, currency: undefined, minimumFractionDigits: 2 });
    const changeIsNegative = result ? String(result.change).trim().startsWith("-") : false;
    const changeIsZero = result ? /^-?0+(?:\.0+)?$/.test(String(result.change).trim()) : false;
    const trend = changeIsZero ? "flat" : changeIsNegative ? "down" : "up";
    return (
      <div className="bs-stat">
        <div className="bs-stat-value">{value}</div>
        <div className="bs-stat-label">{prop(node, "label", entityLabel(ctx, entity))}</div>
        {result && (
          <div className={`bs-stat-trend bs-stat-trend-${trend}`}>
            <span aria-hidden="true">{trend === "up" ? "↑" : trend === "down" ? "↓" : "→"}</span>
            <span>{percentText === undefined
              ? `Zmiana: ${changeText}; brak wartości bazowej do obliczenia procentu.`
              : `${percentText}% vs poprzednie ${comparisonWindowDays} dni`}</span>
          </div>
        )}
        {result && <small className="bs-stat-previous">Poprzedni okres: {formatMetricValue(result.previous, { ...valueFormat, fixedFractionForNonInteger: true })}</small>}
        {status && <small role={comparison?.status === "error" ? "alert" : "status"}>{status}</small>}
      </div>
    );
  }
  if (ctx.mode === "runtime" && ctx.data.queryAggregate) {
    const value = remote?.status === "loaded" ? formatMetricValue(remote.result.value, { ...valueFormat, fixedFractionForNonInteger: true }) : "—";
    const status = remote?.status === "error"
      ? remote.message
      : remote?.status === "loaded"
        ? undefined
        : "Ładowanie metryki…";
    return (
      <div className="bs-stat">
        <div className="bs-stat-value">{value}</div>
        <div className="bs-stat-label">{prop(node, "label", entityLabel(ctx, entity))}</div>
        {status && <small role={remote?.status === "error" ? "alert" : "status"}>{status}</small>}
      </div>
    );
  }
  const value = aggregate(filterAnalyticsRecords(ctx.data.list(entity), effectiveFilters), kind, valueField);
  return (
    <div className="bs-stat">
      <div className="bs-stat-value">{formatMetricValue(value, { ...valueFormat, fixedFractionForNonInteger: true })}</div>
      <div className="bs-stat-label">{prop(node, "label", entityLabel(ctx, entity))}</div>
    </div>
  );
}

type ChartKind = "bar" | "line" | "area" | "pie" | "donut" | "progress" | "stacked" | "funnel" | "combo";
type ChartGroup = { key: string; value: number; displayValue?: number | string; series_key?: string };

const PIE_CHART_COLORS = [
  "var(--app-primary, #4f46e5)",
  "#0f766e",
  "#d97706",
  "#0284c7",
  "#be185d",
  "#65a30d",
  "#7c3aed",
  "#b45309",
];

function chartColor(index: number): string {
  return PIE_CHART_COLORS[index % PIE_CHART_COLORS.length] ?? "var(--app-primary, #4f46e5)";
}

function formatChartValue(value: number | string, options: MetricFormatOptions): string {
  return formatMetricValue(value, {
    ...options,
    minimumFractionDigits: options.currency ? 2 : options.minimumFractionDigits,
    fixedFractionForNonInteger: false,
  });
}

function ChartEmptyState({ children }: { children: string }): ReactNode {
  return <p className="bs-chart-empty">{children}</p>;
}

function BarChart({ groups, formatOptions }: { groups: ChartGroup[]; formatOptions: MetricFormatOptions }): ReactNode {
  const minimum = Math.min(0, ...groups.map((group) => group.value));
  const maximum = Math.max(0, ...groups.map((group) => group.value));
  const range = maximum - minimum || 1;
  const zeroPosition = (-minimum / range) * 100;

  return (
    <div className="bs-chart-bars">
      {groups.map((group) => {
        const valuePosition = ((group.value - minimum) / range) * 100;
        const left = group.value < 0 ? valuePosition : zeroPosition;
        const width = (Math.abs(group.value) / range) * 100;
        return (
          <div key={group.key} className="bs-chart-row">
            <span className="bs-chart-key" title={group.key}>{group.key}</span>
            <span className="bs-chart-track" aria-hidden="true">
              <span className="bs-chart-zero" style={{ left: `${zeroPosition}%` }} />
              <span className="bs-chart-bar-fill" style={{ left: `${left}%`, width: `${width}%` }} />
            </span>
            <span className="bs-chart-value">{formatChartValue(group.displayValue ?? group.value, formatOptions)}</span>
          </div>
        );
      })}
    </div>
  );
}

function ProgressChart({ groups, target, formatOptions }: { groups: ChartGroup[]; target: number; formatOptions: MetricFormatOptions }): ReactNode {
  return (
    <div className="bs-chart-progress">
      {groups.map((group) => {
        const percentage = (group.value / target) * 100;
        const boundedPercentage = Math.min(100, Math.max(0, percentage));
        const percentLabel = Number.isFinite(percentage)
          ? new Intl.NumberFormat(formatOptions.locale ?? "pl-PL", {
              style: "percent",
              maximumFractionDigits: 1,
            }).format(percentage / 100)
          : "powyżej 100%";
        const formattedValue = formatChartValue(group.displayValue ?? group.value, formatOptions);
        const formattedTarget = formatChartValue(target, formatOptions);
        return (
          <div key={group.key} className="bs-chart-progress-item">
            <div className="bs-chart-progress-heading">
              <span className="bs-chart-key" title={group.key}>{group.key}</span>
              <span className="bs-chart-progress-value">{formattedValue} / {formattedTarget} · {percentLabel}</span>
            </div>
            <div
              className="bs-chart-progress-track"
              role="progressbar"
              aria-label={`${group.key}: postęp`}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={boundedPercentage}
              aria-valuetext={`${percentLabel}; ${formattedValue} z ${formattedTarget}`}
            >
              <span className="bs-chart-progress-fill" style={{ width: `${boundedPercentage}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

function StackedChart({ groups, formatOptions }: { groups: ChartGroup[]; formatOptions: MetricFormatOptions }): ReactNode {
  const categories = new Map<string, ChartGroup[]>();
  const series = new Set<string>();
  for (const group of groups) {
    const seriesKey = group.series_key ?? "—";
    series.add(seriesKey);
    const entries = categories.get(group.key) ?? [];
    entries.push({ ...group, series_key: seriesKey });
    categories.set(group.key, entries);
  }
  const seriesKeys = [...series];
  const maximum = Math.max(0, ...[...categories.values()].map((entries) =>
    entries.reduce((sum, item) => sum + Math.max(0, item.value), 0),
  ));

  return (
    <div className="bs-chart-stacked">
      <div className="bs-chart-bars">
        {[...categories.entries()].map(([key, entries]) => (
          <div key={key} className="bs-chart-stacked-row">
            <span className="bs-chart-key" title={key}>{key}</span>
            <span className="bs-chart-stacked-track" role="img" aria-label={`${key}: ${entries.length} skumulowanych serii`}>
              {entries.map((entry) => {
                const index = seriesKeys.indexOf(entry.series_key ?? "—");
                const width = maximum > 0 ? Math.max(0, entry.value) / maximum * 100 : 0;
                return (
                  <span
                    key={`${key}:${entry.series_key}`}
                    className="bs-chart-stacked-segment"
                    style={{ width: `${width}%`, backgroundColor: chartColor(index) }}
                    title={`${entry.series_key}: ${formatChartValue(entry.displayValue ?? entry.value, formatOptions)}`}
                    aria-hidden="true"
                  />
                );
              })}
            </span>
          </div>
        ))}
      </div>
      <ul className="bs-chart-legend" aria-label="Serie wykresu">
        {seriesKeys.map((seriesKey, index) => (
          <li key={seriesKey} className="bs-chart-legend-item bs-chart-stacked-legend-item">
            <span className="bs-chart-legend-swatch" style={{ backgroundColor: chartColor(index) }} aria-hidden="true" />
            <span className="bs-chart-key" title={seriesKey}>{seriesKey}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function FunnelChart({ groups, formatOptions }: { groups: ChartGroup[]; formatOptions: MetricFormatOptions }): ReactNode {
  const maximum = Math.max(0, ...groups.map((group) => group.value));
  const percentageFormatter = new Intl.NumberFormat(formatOptions.locale ?? "pl-PL", {
    style: "percent",
    maximumFractionDigits: 1,
  });

  return (
    <div className="bs-chart-funnel">
      <ol className="bs-chart-funnel-stages" aria-label="Etapy posortowane malejąco według wartości agregatu">
        {groups.map((group) => {
          const ratio = maximum > 0 ? Math.max(0, group.value) / maximum : 0;
          const formattedValue = formatChartValue(group.displayValue ?? group.value, formatOptions);
          const percentage = percentageFormatter.format(ratio);
          return (
            <li key={group.key} className="bs-chart-funnel-stage">
              <div className="bs-chart-funnel-heading">
                <span className="bs-chart-key" title={group.key}>{group.key}</span>
                <span className="bs-chart-funnel-value">{formattedValue} · {percentage} największej grupy</span>
              </div>
              <span className="bs-chart-funnel-track" aria-hidden="true">
                <span className="bs-chart-funnel-band" style={{ width: `${ratio * 100}%` }} />
              </span>
            </li>
          );
        })}
      </ol>
      <small className="bs-chart-funnel-note">Etapy są sortowane malejąco. Procent oznacza udział względem największej grupy, a nie współczynnik konwersji.</small>
    </div>
  );
}

type ComboRow = { key: string; bar?: ChartGroup; line?: ChartGroup };

/** Categories in bar order, then any category only the line metric has. */
export function comboRows(bars: readonly ChartGroup[], line: readonly ChartGroup[]): ComboRow[] {
  const rows = new Map<string, ComboRow>();
  for (const group of bars) rows.set(group.key, { key: group.key, bar: group });
  for (const group of line) rows.set(group.key, { ...(rows.get(group.key) ?? { key: group.key }), line: group });
  return [...rows.values()];
}

// Bars use the left axis and the line the right axis: the two metrics usually differ in
// unit or size (e.g. a sum of value against a record count), so one shared scale would
// flatten one of them.
function ComboChart({ rows, barLabel, lineLabel, formatOptions, lineFormatOptions }: {
  rows: ComboRow[];
  barLabel: string;
  lineLabel: string;
  formatOptions: MetricFormatOptions;
  lineFormatOptions: MetricFormatOptions;
}): ReactNode {
  const width = 640;
  const height = 260;
  const left = 58;
  const right = 582;
  const top = 18;
  const bottom = 216;
  const scale = (values: number[]) => {
    const minimum = Math.min(0, ...values);
    const maximum = Math.max(0, ...values);
    const range = maximum - minimum || 1;
    return { minimum, maximum, range, y: (value: number) => top + ((maximum - value) / range) * (bottom - top) };
  };
  const barScale = scale(rows.flatMap((row) => row.bar ? [row.bar.value] : []));
  const lineScale = scale(rows.flatMap((row) => row.line ? [row.line.value] : []));
  const slot = (right - left) / Math.max(rows.length, 1);
  const barWidth = Math.max(4, Math.min(48, slot * 0.6));
  const centre = (index: number) => left + slot * index + slot / 2;
  const linePoints = rows.flatMap((row, index) => row.line ? [{ ...row.line, x: centre(index), y: lineScale.y(row.line.value) }] : []);
  const labelStep = Math.max(1, Math.ceil(rows.length / 6));

  return (
    <div className="bs-chart-combo">
      <svg className="bs-chart-svg bs-chart-combo-svg" viewBox={`0 0 ${width} ${height}`} role="presentation" aria-hidden="true">
        {[0, 1, 2, 3, 4].map((tick) => {
          const y = top + (tick / 4) * (bottom - top);
          return (
            <g key={tick} className="bs-chart-gridline">
              <line x1={left} x2={right} y1={y} y2={y} />
              <text x={left - 8} y={y + 4} textAnchor="end">{formatChartValue(barScale.maximum - (tick / 4) * barScale.range, { ...formatOptions, currency: undefined })}</text>
              <text x={right + 8} y={y + 4} textAnchor="start">{formatChartValue(lineScale.maximum - (tick / 4) * lineScale.range, { ...lineFormatOptions, currency: undefined })}</text>
            </g>
          );
        })}
        {rows.map((row, index) => {
          if (!row.bar) return null;
          const y = barScale.y(Math.max(0, row.bar.value));
          const zero = barScale.y(0);
          return (
            <rect key={`bar-${row.key}`} className="bs-chart-combo-bar" x={centre(index) - barWidth / 2} y={Math.min(y, zero)} width={barWidth} height={Math.max(1, Math.abs(barScale.y(row.bar.value) - zero))} rx="3">
              <title>{`${row.key} — ${barLabel}: ${formatChartValue(row.bar.displayValue ?? row.bar.value, formatOptions)}`}</title>
            </rect>
          );
        })}
        <polyline className="bs-chart-line bs-chart-combo-line" points={linePoints.map((point) => `${point.x},${point.y}`).join(" ")} />
        {linePoints.map((point) => (
          <circle key={`point-${point.key}`} className="bs-chart-point bs-chart-combo-point" cx={point.x} cy={point.y} r="4">
            <title>{`${point.key} — ${lineLabel}: ${formatChartValue(point.displayValue ?? point.value, lineFormatOptions)}`}</title>
          </circle>
        ))}
        {rows.map((row, index) => (
          (index === 0 || index === rows.length - 1 || index % labelStep === 0) && (
            <text key={`label-${row.key}`} className="bs-chart-axis-label" x={centre(index)} y={height - 10} textAnchor="middle">
              <title>{row.key}</title>{row.key.length > 16 ? `${row.key.slice(0, 15)}…` : row.key}
            </text>
          )
        ))}
      </svg>
      <ul className="bs-chart-legend" aria-hidden="true">
        <li><span className="bs-chart-legend-swatch is-bar" />{barLabel} (oś lewa)</li>
        <li><span className="bs-chart-legend-swatch is-line" />{lineLabel} (oś prawa)</li>
      </ul>
    </div>
  );
}

function LineChart({ groups, formatOptions, area = false }: { groups: ChartGroup[]; formatOptions: MetricFormatOptions; area?: boolean }): ReactNode {
  const width = 640;
  const height = 260;
  const left = 54;
  const right = 624;
  const top = 18;
  const bottom = 216;
  const minimum = Math.min(0, ...groups.map((group) => group.value));
  const maximum = Math.max(0, ...groups.map((group) => group.value));
  const range = maximum - minimum || 1;
  const zeroY = top + (maximum / range) * (bottom - top);
  const points = groups.map((group, index) => ({
    ...group,
    x: groups.length === 1 ? (left + right) / 2 : left + (index / (groups.length - 1)) * (right - left),
    y: top + ((maximum - group.value) / range) * (bottom - top),
  }));
  const labelStep = Math.max(1, Math.ceil(groups.length / 6));
  const areaPath = points.length > 0
    ? `M ${points[0]!.x} ${zeroY} L ${points.map((point) => `${point.x} ${point.y}`).join(" L ")} L ${points[points.length - 1]!.x} ${zeroY} Z`
    : "";

  return (
    <svg className={`bs-chart-svg bs-chart-line-svg${area ? " bs-chart-area-svg" : ""}`} viewBox={`0 0 ${width} ${height}`} role="presentation" aria-hidden="true">
      {[0, 1, 2, 3, 4].map((tick) => {
        const y = top + (tick / 4) * (bottom - top);
        const value = maximum - (tick / 4) * range;
        return (
          <g key={tick} className="bs-chart-gridline">
            <line x1={left} x2={right} y1={y} y2={y} />
            <text x={left - 8} y={y + 4} textAnchor="end">{formatChartValue(value, { ...formatOptions, currency: undefined })}</text>
          </g>
        );
      })}
      {area && <path className="bs-chart-area-fill" d={areaPath} />}
      <polyline className="bs-chart-line" points={points.map((point) => `${point.x},${point.y}`).join(" ")} />
      {points.map((point) => (
        <circle key={point.key} className="bs-chart-point" cx={point.x} cy={point.y} r="4">
          <title>{`${point.key}: ${formatChartValue(point.displayValue ?? point.value, formatOptions)}`}</title>
        </circle>
      ))}
      {points.map((point, index) => (
        (index === 0 || index === points.length - 1 || index % labelStep === 0) && (
          <text key={`label-${point.key}`} className="bs-chart-axis-label" x={point.x} y={height - 10} textAnchor="middle">
            <title>{point.key}</title>{point.key.length > 16 ? `${point.key.slice(0, 15)}…` : point.key}
          </text>
        )
      ))}
    </svg>
  );
}

function polarPoint(angle: number, radius = 96): { x: number; y: number } {
  return { x: 120 + radius * Math.cos(angle), y: 120 + radius * Math.sin(angle) };
}

function pieSlicePath(start: number, end: number): string {
  const startPoint = polarPoint(start);
  const endPoint = polarPoint(end);
  if (end - start >= Math.PI * 2 - 0.000001) {
    const midpoint = polarPoint(start + Math.PI);
    return `M 120 120 L ${startPoint.x} ${startPoint.y} A 96 96 0 1 1 ${midpoint.x} ${midpoint.y} A 96 96 0 1 1 ${startPoint.x} ${startPoint.y} Z`;
  }
  const largeArc = end - start > Math.PI ? 1 : 0;
  return `M 120 120 L ${startPoint.x} ${startPoint.y} A 96 96 0 ${largeArc} 1 ${endPoint.x} ${endPoint.y} Z`;
}

function donutSlicePath(start: number, end: number): string {
  const outerStart = polarPoint(start, 96);
  const innerStart = polarPoint(start, 52);
  if (end - start >= Math.PI * 2 - 0.000001) {
    const outerMiddle = polarPoint(start + Math.PI, 96);
    const innerMiddle = polarPoint(start + Math.PI, 52);
    return `M ${outerStart.x} ${outerStart.y} A 96 96 0 1 1 ${outerMiddle.x} ${outerMiddle.y} A 96 96 0 1 1 ${outerStart.x} ${outerStart.y} L ${innerStart.x} ${innerStart.y} A 52 52 0 1 0 ${innerMiddle.x} ${innerMiddle.y} A 52 52 0 1 0 ${innerStart.x} ${innerStart.y} Z`;
  }
  const outerEnd = polarPoint(end, 96);
  const innerEnd = polarPoint(end, 52);
  const largeArc = end - start > Math.PI ? 1 : 0;
  return `M ${outerStart.x} ${outerStart.y} A 96 96 0 ${largeArc} 1 ${outerEnd.x} ${outerEnd.y} L ${innerEnd.x} ${innerEnd.y} A 52 52 0 ${largeArc} 0 ${innerStart.x} ${innerStart.y} Z`;
}

function PieChart({ groups, formatOptions, donut = false }: { groups: ChartGroup[]; formatOptions: MetricFormatOptions; donut?: boolean }): ReactNode {
  const slices = groups.filter((group) => group.value > 0);
  const total = slices.reduce((sum, group) => sum + group.value, 0);
  let angle = -Math.PI / 2;

  return (
    <div className="bs-chart-pie-layout">
      <svg className={`bs-chart-svg bs-chart-pie-svg${donut ? " bs-chart-donut-svg" : ""}`} viewBox="0 0 240 240" role="presentation" aria-hidden="true">
        {slices.map((group, index) => {
          const start = angle;
          angle += (group.value / total) * Math.PI * 2;
          return (
            <path key={group.key} className="bs-chart-pie-slice" d={donut ? donutSlicePath(start, angle) : pieSlicePath(start, angle)} fill={chartColor(index)} fillRule="evenodd">
              <title>{`${group.key}: ${formatChartValue(group.displayValue ?? group.value, formatOptions)}`}</title>
            </path>
          );
        })}
        {donut && (
          <>
            <text className="bs-chart-donut-total" x="120" y="116" textAnchor="middle">{formatChartValue(total, formatOptions)}</text>
            <text className="bs-chart-donut-caption" x="120" y="136" textAnchor="middle">Razem</text>
          </>
        )}
      </svg>
      <ul className="bs-chart-legend">
        {groups.map((group) => {
          const colorIndex = slices.findIndex((slice) => slice.key === group.key);
          return (
            <li key={group.key} className="bs-chart-legend-item">
              <span className="bs-chart-legend-swatch" style={{ backgroundColor: colorIndex < 0 ? "transparent" : chartColor(colorIndex) }} aria-hidden="true" />
              <span className="bs-chart-key" title={group.key}>{group.key}</span>
              <span className="bs-chart-value">{formatChartValue(group.displayValue ?? group.value, formatOptions)}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ChartView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const entity = prop(node, "entity", "");
  const formatOptions = metricFormatOptions(node);
  const workflowOutputSource = prop<string>(node, "data_source", "entity") === "workflow_output";
  const workflowId = node.props?.workflow_id;
  const workflowOutputName = node.props?.workflow_output;
  const filters = prop<AnalyticsFilter[]>(node, "analytics_filters", EMPTY_ANALYTICS_FILTERS);
  const globalDateField = prop<string | undefined>(node, "global_date_field", undefined);
  const globalFilterId = prop<string | undefined>(node, "global_filter_id", undefined);
  const globalSelectDefinitions = ctx.globalSelectFilters ?? EMPTY_GLOBAL_SELECT_FILTERS;
  const globalSelectDefinition = globalSelectDefinitions.find((item) => item.id === globalFilterId);
  const globalSelectValue = globalSelectDefinition
    ? ctx.globalSelectValues?.[globalSelectFilterStateKey(globalSelectDefinition)]
    : undefined;
  const effectiveFilters = useMemo(
    () => withGlobalSelectFilter(
      withGlobalDateRange(
        filters,
        workflowOutputSource ? undefined : globalDateField,
        ctx.globalDateRange,
      ),
      entity,
      globalFilterId,
      workflowOutputSource ? undefined : globalSelectValue,
      globalSelectDefinitions,
    ),
    [filters, entity, globalDateField, globalFilterId, globalSelectValue, globalSelectDefinitions, workflowOutputSource, ctx.globalDateRange?.start, ctx.globalDateRange?.end],
  );
  const workflowValue = typeof workflowId === "string" && typeof workflowOutputName === "string"
    ? ctx.workflowOutputs?.[workflowId]?.[workflowOutputName]
    : undefined;
  const workflowCollection = workflowOutputSource ? workflowRecordCollection(workflowValue) : undefined;
  const filteredSourceRecords = workflowOutputSource
    ? (workflowCollection?.records as DataRecord[] | undefined) ?? EMPTY_RECORDS
    : filterAnalyticsRecords(ctx.data.list(entity), effectiveFilters);
  const groupBy = prop(node, "group_by", "");
  // Month/quarter/year buckets apply only to an entity date field; anything else groups by value.
  const configuredInterval = node.props?.group_interval;
  const groupInterval = !workflowOutputSource && isDateGroupInterval(configuredInterval) && configuredInterval !== "day" &&
    ctx.entities.find((item) => item.name === entity)?.fields.find((field) => field.name === groupBy)?.type === "date"
    ? configuredInterval
    : undefined;
  const sourceRecords = groupInterval
    ? bucketRecordsByDateInterval(filteredSourceRecords, groupBy, groupInterval)
    : filteredSourceRecords;
  const configuredKind = prop<string>(node, "kind", "bar");
  const seriesField = prop<string | undefined>(node, "series_field", undefined);
  const valueField = prop<string | undefined>(node, "value_field", undefined);
  const aggregateKind = prop<Aggregate>(node, "aggregate", valueField ? "sum" : "count");
  const remote = useRuntimeAggregate(
    ctx,
    entity,
    {
      aggregate: aggregateKind,
      valueField,
      groupBy,
      groupInterval,
      seriesField: configuredKind === "stacked" ? seriesField : undefined,
      sortBy: configuredKind === "funnel" ? "value" : undefined,
      sortDirection: configuredKind === "funnel" ? "desc" : undefined,
      limit: 50,
      filters: effectiveFilters,
    },
    !workflowOutputSource && Boolean(groupBy) && (configuredKind !== "stacked" || Boolean(seriesField)),
  );
  // Combo: a second metric over the same groups and filters, drawn as a line.
  const lineAggregate = prop<Aggregate>(node, "line_aggregate", "count");
  const lineValueField = prop<string | undefined>(node, "line_value_field", undefined);
  const comboConfigured = configuredKind === "combo" && !workflowOutputSource;
  const remoteLine = useRuntimeAggregate(
    ctx,
    entity,
    { aggregate: lineAggregate, valueField: lineValueField, groupBy, groupInterval, limit: 50, filters: effectiveFilters },
    comboConfigured && Boolean(groupBy),
  );
  const serverBacked = ctx.mode === "runtime" && !workflowOutputSource &&
    Boolean(entity && groupBy && ctx.data.queryAggregate && (configuredKind !== "stacked" || seriesField));
  const chartKinds: ChartKind[] = ["bar", "line", "area", "pie", "donut", "progress", "stacked", "funnel", "combo"];
  const kind: ChartKind = chartKinds.includes(configuredKind as ChartKind) ? configuredKind as ChartKind : "bar";
  const targetValue = prop<number>(node, "target_value", 100);
  const groupedValues: ChartGroup[] = serverBacked
    ? remote?.status === "loaded"
      ? remote.result.groups.map((group) => ({ key: group.key, value: Number(group.value), displayValue: group.value, series_key: group.series_key }))
          .filter((group) => Number.isFinite(group.value))
      : []
    : groupBy ? kind === "stacked" && seriesField
      ? groupStackedAggregate(sourceRecords, groupBy, seriesField, aggregateKind, valueField)
      : groupAggregate(sourceRecords, groupBy, aggregateKind, valueField)
    : [];
  // Interval buckets keep their sortable keys ("2026-Q1") until here, then get Polish labels.
  const labelGroups = <T extends { key: string }>(items: T[]): T[] => groupInterval
    ? items.map((item) => ({ ...item, key: formatDateIntervalKey(item.key, groupInterval) }))
    : items;
  const groups = labelGroups(kind === "funnel"
    ? [...groupedValues].sort((left, right) => right.value - left.value || left.key.localeCompare(right.key, "pl-PL", { numeric: true }))
    : groupedValues);
  const lineGroups: ChartGroup[] = labelGroups(kind !== "combo" || !groupBy
    ? []
    : serverBacked
      ? remoteLine?.status === "loaded"
        ? remoteLine.result.groups.map((group) => ({ key: group.key, value: Number(group.value), displayValue: group.value }))
            .filter((group) => Number.isFinite(group.value))
        : []
      : groupAggregate(sourceRecords, groupBy, lineAggregate, lineValueField));
  const lineFormatOptions: MetricFormatOptions = lineAggregate === "count" ? { ...formatOptions, currency: undefined } : formatOptions;
  const metricLabel = (aggregateName: Aggregate, field: string | undefined) =>
    `${REPORT_AGGREGATE_LABELS[aggregateName]}${aggregateName !== "count" && field ? `: ${fieldLabel(ctx, entity, field)}` : ""}`;
  const comboSeries = kind === "combo"
    ? comboRows(groups, lineGroups)
    : [];
  const label = { bar: "słupkowy", line: "liniowy", area: "obszarowy", pie: "kołowy", donut: "pierścieniowy", progress: "postępu", stacked: "słupkowy skumulowany", funnel: "lejkowy", combo: "kombinowany" }[kind];
  const hasNegativePieValue = (kind === "pie" || kind === "donut" || kind === "progress") && groups.some((group) => group.value < 0);
  const hasNegativeStackedValue = kind === "stacked" && groups.some((group) => group.value < 0);
  const hasNegativeFunnelValue = kind === "funnel" && groups.some((group) => group.value < 0);
  const hasPositivePieValue = groups.some((group) => group.value > 0);
  let emptyMessage = "";
  if (serverBacked && remote?.status === "error") emptyMessage = remote.message;
  else if (serverBacked && kind === "combo" && remoteLine?.status === "error") emptyMessage = remoteLine.message;
  else if (serverBacked && (remote?.status !== "loaded" || (kind === "combo" && remoteLine?.status !== "loaded"))) emptyMessage = "Ładowanie wykresu…";
  else if (kind === "combo" && workflowOutputSource) emptyMessage = "Wykres kombinowany wymaga danych encji; wybierz inny rodzaj dla wyniku workflow.";
  else if (workflowOutputSource && !workflowCollection) emptyMessage = "Dane pojawią się po ręcznym uruchomieniu workflow.";
  else if (kind === "progress" && (!Number.isFinite(targetValue) || targetValue <= 0)) emptyMessage = "Wskaż dodatnią wartość docelową w Inspectorze.";
  else if (kind === "stacked" && !seriesField) emptyMessage = "Wskaż pole podziału serii w Inspectorze.";
  else if (!groupBy || groups.length === 0) emptyMessage = workflowOutputSource && workflowCollection?.records.length === 0
    ? "Workflow nie zwrócił rekordów."
    : "Brak danych do wyświetlenia.";
  else if (hasNegativePieValue) emptyMessage = kind === "progress"
    ? "Wykres postępu wymaga wartości nieujemnych. Sprawdź agregację lub wybierz inny rodzaj wykresu."
    : `Wykres ${kind === "donut" ? "pierścieniowy" : "kołowy"} wymaga wartości nieujemnych; wybierz wykres słupkowy, liniowy lub obszarowy dla danych ujemnych.`;
  else if ((kind === "pie" || kind === "donut") && !hasPositivePieValue) emptyMessage = "Brak dodatnich wartości do wyświetlenia.";
  else if (hasNegativeStackedValue) emptyMessage = "Wykres skumulowany wymaga nieujemnych wartości. Wybierz inny rodzaj wykresu dla danych ujemnych.";
  else if (hasNegativeFunnelValue) emptyMessage = "Wykres lejkowy wymaga wartości nieujemnych. Wybierz inny rodzaj wykresu dla danych ujemnych.";

  return (
    <div className={`bs-chart bs-chart-${kind}`} data-chart-kind={kind}>
      {emptyMessage ? <ChartEmptyState>{emptyMessage}</ChartEmptyState> : kind === "line" || kind === "area" ? <LineChart groups={groups} formatOptions={formatOptions} area={kind === "area"} /> : kind === "pie" || kind === "donut" ? <PieChart groups={groups} formatOptions={formatOptions} donut={kind === "donut"} /> : kind === "progress" ? <ProgressChart groups={groups} target={targetValue} formatOptions={formatOptions} /> : kind === "stacked" ? <StackedChart groups={groups} formatOptions={formatOptions} /> : kind === "funnel" ? <FunnelChart groups={groups} formatOptions={formatOptions} /> : kind === "combo" ? <ComboChart rows={comboSeries} barLabel={metricLabel(aggregateKind, valueField)} lineLabel={metricLabel(lineAggregate, lineValueField)} formatOptions={formatOptions} lineFormatOptions={lineFormatOptions} /> : <BarChart groups={groups} formatOptions={formatOptions} />}
      {(workflowCollection?.truncated || (serverBacked && remote?.status === "loaded" && remote.result.truncated)) && (
        <small role="status">Wyniki ograniczono do limitu grup wykresu.</small>
      )}
      <ul className="bs-chart-sr-only" aria-label={`Dane wykresu ${label}`}>
        {kind === "combo"
          ? comboSeries.map((row) => <li key={row.key}>{`${row.key}: ${metricLabel(aggregateKind, valueField)} ${row.bar ? formatChartValue(row.bar.displayValue ?? row.bar.value, formatOptions) : "—"}; ${metricLabel(lineAggregate, lineValueField)} ${row.line ? formatChartValue(row.line.displayValue ?? row.line.value, lineFormatOptions) : "—"}`}</li>)
          : groups.map((group) => <li key={`${group.key}:${group.series_key ?? ""}`}>{`${group.key}${group.series_key ? ` — ${group.series_key}` : ""}: ${formatChartValue(group.displayValue ?? group.value, formatOptions)}`}</li>)}
      </ul>
    </div>
  );
}

const REPORT_AGGREGATE_LABELS: Record<Aggregate, string> = {
  count: "Liczba rekordów",
  sum: "Suma",
  avg: "Średnia",
  min: "Minimum",
  max: "Maksimum",
};

const DATE_INTERVAL_GROUP_SUFFIX = { month: "miesiąc", quarter: "kwartał", year: "rok" } as const;

/** Matches the Runtime export and snapshot label, e.g. "Data (kwartał)". */
function intervalGroupLabel(label: string, interval: "month" | "quarter" | "year" | undefined): string {
  return interval ? `${label} (${DATE_INTERVAL_GROUP_SUFFIX[interval]})` : label;
}

function ReportView({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const entity = prop(node, "entity", "");
  const valueFormat = metricFormatOptions(node);
  // The live table and saved schedule snapshots share one display format; exports keep raw values.
  const formatReportValue = (value: number | string | null) => formatMetricValue(value, {
    ...valueFormat,
    minimumFractionDigits: valueFormat.currency ? 2 : undefined,
    fixedFractionForNonInteger: false,
  });
  const groupBy = prop(node, "group_by", "");
  // Same rule as charts: month/quarter/year buckets apply only to an entity date group field.
  const configuredInterval = node.props?.group_interval;
  const groupInterval = isDateGroupInterval(configuredInterval) && configuredInterval !== "day" &&
    ctx.entities.find((item) => item.name === entity)?.fields.find((field) => field.name === groupBy)?.type === "date"
    ? configuredInterval
    : undefined;
  const groupKeyLabel = (key: string) => groupInterval ? formatDateIntervalKey(key, groupInterval) : key;
  const groupLabel = intervalGroupLabel(fieldLabel(ctx, entity, groupBy), groupInterval);
  const seriesField = prop<string | undefined>(node, "series_field", undefined);
  const sortBy = prop<"group" | "value">(node, "sort_by", "group");
  const sortDirection = prop<"asc" | "desc">(node, "sort_direction", "asc");
  const showTotal = prop(node, "show_total", false);
  const aggregateKind = prop<Aggregate>(node, "aggregate", "count");
  const valueField = prop<string | undefined>(node, "value_field", undefined);
  const title = prop(node, "title", "Raport").trim();
  const filters = prop<AnalyticsFilter[]>(node, "analytics_filters", EMPTY_ANALYTICS_FILTERS);
  const globalDateField = prop<string | undefined>(node, "global_date_field", undefined);
  const globalFilterId = prop<string | undefined>(node, "global_filter_id", undefined);
  const globalTextField = prop<string | undefined>(node, "global_text_field", undefined);
  const globalNumberField = prop<string | undefined>(node, "global_number_field", undefined);
  const entityFields = ctx.entities.find((item) => item.name === entity)?.fields;
  const readerTextField = reportReaderField(entityFields, globalTextField, REPORT_TEXT_FILTER_TYPES);
  const readerNumberField = reportReaderField(entityFields, globalNumberField, REPORT_NUMBER_FILTER_TYPES);
  const [readerValues, setReaderValues] = useState<ReportReaderValues>(EMPTY_REPORT_READER_VALUES);
  const readerResult = useMemo(
    () => reportReaderFilters(readerTextField, readerNumberField, readerValues),
    [readerTextField, readerNumberField, readerValues],
  );
  const globalSelectDefinitions = ctx.globalSelectFilters ?? EMPTY_GLOBAL_SELECT_FILTERS;
  const globalSelectDefinition = globalSelectDefinitions.find((item) => item.id === globalFilterId);
  const globalSelectValue = globalSelectDefinition
    ? ctx.globalSelectValues?.[globalSelectFilterStateKey(globalSelectDefinition)]
    : undefined;
  const effectiveFilters = useMemo(
    () => [
      ...withGlobalSelectFilter(
        withGlobalDateRange(filters, globalDateField, ctx.globalDateRange),
        entity,
        globalFilterId,
        globalSelectValue,
        globalSelectDefinitions,
      ),
      ...readerResult.filters,
    ],
    [filters, entity, globalDateField, globalFilterId, globalSelectValue, globalSelectDefinitions, ctx.globalDateRange?.start, ctx.globalDateRange?.end, readerResult.filters],
  );
  const readerTextLabel = readerTextField ? fieldLabel(ctx, entity, readerTextField.name) : undefined;
  const readerNumberLabel = readerNumberField ? fieldLabel(ctx, entity, readerNumberField.name) : undefined;
  const readerFiltersInvalid = Boolean(
    (globalTextField && !readerTextField) || (globalNumberField && !readerNumberField),
  );
  const remote = useRuntimeAggregate(
    ctx,
    entity,
    { aggregate: aggregateKind, valueField, groupBy, groupInterval, seriesField, sortBy, sortDirection, includeTotal: showTotal, limit: 100, filters: effectiveFilters },
    Boolean(groupBy),
  );
  const serverBacked = ctx.mode === "runtime" && Boolean(entity && groupBy && ctx.data.queryAggregate);
  const filteredRecords = filterAnalyticsRecords(ctx.data.list(entity), effectiveFilters);
  const groupedRecords = groupInterval
    ? bucketRecordsByDateInterval(filteredRecords, groupBy, groupInterval)
    : filteredRecords;
  const localGroups: AggregateGroup[] = groupBy
    ? seriesField
      ? groupStackedAggregate(groupedRecords, groupBy, seriesField, aggregateKind, valueField)
      : groupAggregate(groupedRecords, groupBy, aggregateKind, valueField)
    : [];
  localGroups.sort((left, right) => {
    if (sortBy === "value") {
      const valueOrder = Number(left.value) - Number(right.value);
      if (Number.isFinite(valueOrder) && valueOrder !== 0) {
        return sortDirection === "desc" ? -valueOrder : valueOrder;
      }
    }
    const groupOrder = left.key.localeCompare(right.key, "pl-PL");
    if (groupOrder !== 0) {
      return sortBy === "group" && sortDirection === "desc" ? -groupOrder : groupOrder;
    }
    return (left.series_key ?? "").localeCompare(right.series_key ?? "", "pl-PL");
  });
  const groups = serverBacked
    ? remote?.status === "loaded" ? remote.result.groups : []
    : localGroups.slice(0, 100);
  const truncated = serverBacked
    ? remote?.status === "loaded" && remote.result.truncated
    : localGroups.length > 100;
  const total = showTotal
    ? serverBacked
      ? remote?.status === "loaded" ? remote.result.total : undefined
      : aggregate(filteredRecords, aggregateKind, valueField)
    : undefined;
  const canExport = serverBacked && remote?.status === "loaded" && groups.length > 0 &&
    Boolean(
      (ctx.onExportGroupedReport || ctx.onPrintGroupedReport || ctx.onExportGroupedReportXlsx ||
        ctx.onExportGroupedReportPdf) &&
      ctx.canExportGroupedReport?.(entity),
    );
  // CSV keeps the sortable bucket keys (as the XLSX export does); print shows reader labels.
  const reportOutput: GroupedReportOutputData = {
    title: title || "Raport grupowany",
    groupLabel,
    ...(seriesField ? { seriesLabel: fieldLabel(ctx, entity, seriesField) } : {}),
    aggregateLabel: REPORT_AGGREGATE_LABELS[aggregateKind],
    groups,
    ...(showTotal ? { total } : {}),
  };
  const printOutput: GroupedReportOutputData = groupInterval
    ? { ...reportOutput, groups: groups.map((group) => ({ ...group, key: groupKeyLabel(group.key) })) }
    : reportOutput;
  const reportAction: GroupedReportActionData = {
    ...reportOutput,
    entity,
    query: { aggregate: aggregateKind, valueField, groupBy, groupInterval, seriesField, sortBy, sortDirection, includeTotal: showTotal, limit: 100, filters: effectiveFilters },
  };
  let message = "";
  if (!entity) message = "Wskaż encję w ustawieniach raportu.";
  else if (!groupBy) message = "Wybierz pole, według którego raport ma grupować dane.";
  else if (serverBacked && remote?.status === "error") message = remote.message;
  else if (serverBacked && remote?.status !== "loaded") message = "Ładowanie raportu…";
  else if (groups.length === 0) message = "Brak danych dla wybranych filtrów.";

  return (
    <section className="bs-report" aria-label={title || "Raport grupowany"} aria-busy={serverBacked && remote?.status === "loading"}>
      {title && <h3>{title}</h3>}
      {(readerTextField || readerNumberField) && (
        <fieldset className="bs-report-reader-filters" aria-label={`Filtry raportu ${title || "grupowanego"}`}>
          <legend>Filtry raportu</legend>
          {readerTextField && (
            <label>
              <span>{readerTextLabel}: zawiera</span>
              <input
                type="search"
                maxLength={REPORT_TEXT_FILTER_MAX_LENGTH}
                aria-label={`${readerTextLabel}: zawiera`}
                value={readerValues.text}
                onChange={(event) => setReaderValues((current) => ({ ...current, text: event.target.value }))}
              />
            </label>
          )}
          {readerNumberField && (
            <>
              <label>
                <span>{readerNumberLabel}: od</span>
                <input
                  type="number"
                  step={readerNumberField.type === "integer" ? 1 : "any"}
                  aria-label={`${readerNumberLabel}: od`}
                  value={readerValues.min}
                  onChange={(event) => setReaderValues((current) => ({ ...current, min: event.target.value }))}
                />
              </label>
              <label>
                <span>{readerNumberLabel}: do</span>
                <input
                  type="number"
                  step={readerNumberField.type === "integer" ? 1 : "any"}
                  aria-label={`${readerNumberLabel}: do`}
                  value={readerValues.max}
                  onChange={(event) => setReaderValues((current) => ({ ...current, max: event.target.value }))}
                />
              </label>
            </>
          )}
          <button
            type="button"
            disabled={!readerValues.text && !readerValues.min && !readerValues.max}
            onClick={() => setReaderValues(EMPTY_REPORT_READER_VALUES)}
          >Wyczyść filtry</button>
          {readerResult.error
            ? <small role="alert">{readerResult.error} Filtry nie zostały zastosowane.</small>
            : <small>Tekst jest wyszukiwany bez rozróżniania wielkości liter; granice zakresu są włączone, a jedną z nich można zostawić pustą.</small>}
        </fieldset>
      )}
      {readerFiltersInvalid && (
        <p className="bs-error" role="alert">Pole filtra raportu nie istnieje albo ma nieobsługiwany typ. Popraw powiązanie w Builderze.</p>
      )}
      {ctx.mode === "runtime" && ctx.reportSchedulePageId && ctx.onListReportSchedules &&
        ctx.onCreateReportSchedule && ctx.onListReportScheduleRuns && ctx.onDisableReportSchedule && (
          <ReportSchedulePanel
            pageId={ctx.reportSchedulePageId}
            reportId={node.id}
            unsupportedFilters={Boolean(
              (globalDateField && !ctx.entities.find((item) => item.name === entity)?.fields.some(
                (field) => field.name === globalDateField && field.type === "date",
              )) || (globalFilterId && !globalSelectDefinition) || readerFiltersInvalid,
            )}
            readerFilters={readerTextField || readerNumberField ? {
              summary: reportReaderSummary(readerTextLabel, readerNumberLabel, readerResult.applied),
              applied: readerResult.applied,
              invalid: Boolean(readerResult.error),
            } : undefined}
            globalDateFieldLabel={globalDateField ? fieldLabel(ctx, entity, globalDateField) : undefined}
            globalSelectFilterLabel={globalSelectDefinition ? fieldLabel(ctx, entity, globalSelectDefinition.field) : undefined}
            selectedGlobalFilterValue={globalSelectDefinition ? globalSelectValue : undefined}
            formatGlobalFilterValue={(value) => globalSelectFilterValueLabel(globalSelectDefinition, value)}
            onList={ctx.onListReportSchedules}
            onCreate={ctx.onCreateReportSchedule}
            onListRuns={ctx.onListReportScheduleRuns}
            onDisable={ctx.onDisableReportSchedule}
            {...snapshotExportCallbacks(ctx, entity)}
            onPrintRun={ctx.onPrintReportScheduleRun}
            formatValue={formatReportValue}
            formatGroupKey={groupKeyLabel}
          />
        )}
      {message
        ? <p className={serverBacked && remote?.status === "error" ? "bs-error" : "bs-chart-empty"} role={serverBacked && remote?.status === "error" ? "alert" : "status"}>{message}</p>
        : <div className="bs-table-wrap">
            {canExport && (
              <div className="bs-report-actions">
                {ctx.onExportGroupedReport && (
                  <button
                    type="button"
                    aria-label={`Pobierz raport ${title || "grupowany"} jako CSV`}
                    onClick={() => ctx.onExportGroupedReport?.(reportOutput)}
                  >Pobierz CSV</button>
                )}
                {ctx.onExportGroupedReportXlsx && (
                  <button
                    type="button"
                    aria-label={`Pobierz raport ${title || "grupowany"} jako XLSX`}
                    onClick={() => void ctx.onExportGroupedReportXlsx?.(reportAction)}
                  >Pobierz XLSX</button>
                )}
                {ctx.onExportGroupedReportPdf && (
                  <button
                    type="button"
                    aria-label={`Pobierz raport ${title || "grupowany"} jako PDF`}
                    onClick={() => void ctx.onExportGroupedReportPdf?.(reportAction)}
                  >Pobierz PDF</button>
                )}
                {ctx.onPrintGroupedReport && (
                  <button
                    type="button"
                    aria-label={`Drukuj raport ${title || "grupowany"} lub zapisz go jako PDF`}
                    onClick={() => ctx.onPrintGroupedReport?.(printOutput)}
                  >Drukuj / Zapisz jako PDF</button>
                )}
              </div>
            )}
            <table className="bs-table bs-report-table">
              <caption className="bs-report-caption">{title || "Raport grupowany"}</caption>
              <thead>
                <tr>
                  <th scope="col">{groupLabel}</th>
                {seriesField && <th scope="col">{fieldLabel(ctx, entity, seriesField)}</th>}
                  <th scope="col" className="bs-report-value-heading">{REPORT_AGGREGATE_LABELS[aggregateKind]}</th>
                </tr>
              </thead>
              <tbody>
                {groups.map((group) => (
                  <tr key={`${group.key}:${group.series_key ?? ""}`}>
                    <th scope="row" className="bs-report-group" title={group.key}>{groupKeyLabel(group.key)}</th>
                    {seriesField && <td className="bs-report-group" title={group.series_key ?? "—"}>{group.series_key ?? "—"}</td>}
                    <td className="bs-report-value">{formatReportValue(group.value)}</td>
                  </tr>
                ))}
              </tbody>
              {showTotal && (
                <tfoot>
                  <tr className="bs-report-total">
                    <th scope="row">Ogółem</th>
                    {seriesField && <td />}
                    <td className="bs-report-value">{formatReportValue(total ?? null)}</td>
                  </tr>
                </tfoot>
              )}
            </table>
            <p className="bs-table-summary" role="status">{groups.length} {groups.length === 1 ? "grupa" : "grup"}</p>
            {truncated && <small role="status">Raport pokazuje pierwsze 100 grup. Zawęź filtry, aby zobaczyć mniej grup naraz.</small>}
          </div>}
    </section>
  );
}

function formatScheduleDate(value: string, timezone: string): string {
  // SQLite may serialize DateTime(timezone=True) without its UTC offset. All
  // timestamps in the schedule API are UTC, so interpret a naive value as UTC.
  const timestamp = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
  const date = new Date(timestamp);
  if (!Number.isFinite(date.getTime())) return value;
  try {
    return new Intl.DateTimeFormat("pl-PL", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: timezone,
    }).format(date);
  } catch {
    return date.toLocaleString("pl-PL");
  }
}

function scheduleRunStatus(status: ReportScheduleRun["status"]): string {
  switch (status) {
    case "pending": return "Oczekuje";
    case "running": return "W trakcie";
    case "completed": return "Ukończone";
    case "failed": return "Błąd";
  }
}

function ReportSchedulePanel({
  pageId,
  reportId,
  unsupportedFilters,
  globalDateFieldLabel,
  globalSelectFilterLabel,
  selectedGlobalFilterValue,
  formatGlobalFilterValue = (value: string) => value,
  readerFilters,
  onList,
  onCreate,
  onListRuns,
  onDisable,
  onExportRun,
  onPrintRun,
  onExportRunXlsx,
  onExportRunPdf,
  formatValue,
  formatGroupKey,
}: {
  pageId: string;
  reportId: string;
  unsupportedFilters: boolean;
  globalDateFieldLabel?: string;
  globalSelectFilterLabel?: string;
  selectedGlobalFilterValue?: string;
  /** Reader label of a filter value, e.g. "Tak" for a yes/no filter. */
  formatGlobalFilterValue?: (value: string) => string;
  /** #261: reader text/number filters; the values typed now are pinned to a new schedule. */
  readerFilters?: { summary: string; applied: { text?: string; min?: string; max?: string }; invalid: boolean };
  onList: () => Promise<ReportSchedule[]>;
  onCreate: (input: CreateReportScheduleInput) => Promise<ReportSchedule>;
  onListRuns: (scheduleId: string) => Promise<ReportScheduleRun[]>;
  onDisable: (scheduleId: string) => Promise<void>;
  onExportRun?: (report: GroupedReportOutputData) => void;
  onPrintRun?: (report: GroupedReportOutputData) => void;
  onExportRunXlsx?: (scheduleId: string, runId: number) => Promise<void>;
  onExportRunPdf?: (scheduleId: string, runId: number) => Promise<void>;
  formatValue: (value: number | string | null) => string;
  /** Reader label for a saved group key, e.g. "I kw. 2026" for a quarter bucket. */
  formatGroupKey?: (key: string) => string;
}): ReactNode {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<ReportSchedule[]>([]);
  const [runsBySchedule, setRunsBySchedule] = useState<Record<string, ReportScheduleRun[]>>({});
  const [expandedScheduleId, setExpandedScheduleId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [dailyTime, setDailyTime] = useState("09:00");
  const [timezone, setTimezone] = useState(() => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");
  const [globalDatePeriod, setGlobalDatePeriod] = useState<ReportDatePeriod>("last_30_days");
  const panelId = `report-schedules-${reportId}`;

  const exportRunFile = async (format: "xlsx" | "pdf", scheduleId: string, runId: number) => {
    const exportRun = format === "pdf" ? onExportRunPdf : onExportRunXlsx;
    if (!exportRun) return;
    setBusy(true);
    setError(null);
    try {
      await exportRun(scheduleId, runId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : `Nie udało się pobrać migawki ${format.toUpperCase()}.`);
    } finally {
      setBusy(false);
    }
  };

  const refresh = async () => {
    setBusy(true);
    setError(null);
    try {
      const current = await onList();
      setItems(current.filter((schedule) => schedule.page_id === pageId && schedule.report_id === reportId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Nie udało się pobrać harmonogramów.");
    } finally {
      setBusy(false);
    }
  };

  const togglePanel = () => {
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    setMessage(null);
    void refresh();
  };

  const create = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await onCreate({
        page_id: pageId,
        report_id: reportId,
        daily_time: dailyTime,
        timezone: timezone.trim(),
        global_select_value: globalSelectFilterLabel ? selectedGlobalFilterValue ?? null : null,
        global_date_period: globalDateFieldLabel ? globalDatePeriod : null,
        ...(readerFilters?.applied.text !== undefined ? { global_text_value: readerFilters.applied.text } : {}),
        ...(readerFilters?.applied.min !== undefined ? { global_number_min: readerFilters.applied.min } : {}),
        ...(readerFilters?.applied.max !== undefined ? { global_number_max: readerFilters.applied.max } : {}),
      });
      setMessage("Harmonogram został dodany.");
      await refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Nie udało się utworzyć harmonogramu.");
      setBusy(false);
    }
  };

  const toggleHistory = async (scheduleId: string) => {
    if (expandedScheduleId === scheduleId) {
      setExpandedScheduleId(null);
      return;
    }
    setExpandedScheduleId(scheduleId);
    setBusy(true);
    setError(null);
    try {
      const runs = await onListRuns(scheduleId);
      setRunsBySchedule((current) => ({ ...current, [scheduleId]: runs }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Nie udało się pobrać historii uruchomień.");
    } finally {
      setBusy(false);
    }
  };

  const disable = async (scheduleId: string) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await onDisable(scheduleId);
      setMessage("Harmonogram został wyłączony. Historia uruchomień została zachowana.");
      await refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Nie udało się wyłączyć harmonogramu.");
      setBusy(false);
    }
  };

  return (
    <section className="bs-report-schedule-panel">
      <button type="button" aria-expanded={open} aria-controls={panelId} onClick={togglePanel}>
        {open ? "Ukryj harmonogramy" : "Zarządzaj harmonogramami"}
      </button>
      {open && (
        <div id={panelId} className="bs-report-schedule-content">
          <h4>Harmonogram raportu</h4>
          {unsupportedFilters ? (
            <p className="bs-report-schedule-note" role="status">Konfiguracja filtrów raportu jest nieprawidłowa lub nieobsługiwana. Popraw powiązania w Builderze, aby zaplanować wykonanie.</p>
          ) : (
            <>
              {globalDateFieldLabel && (
                <p className="bs-report-schedule-note" role="status">
                  Filtr „{globalDateFieldLabel}” będzie liczony względem lokalnej daty wykonania. Ręczny zakres z widoku raportu nie jest zapisywany.
                </p>
              )}
              {globalSelectFilterLabel && (
                <p className="bs-report-schedule-note" role="status">
                  Zapiszemy bieżący filtr „{globalSelectFilterLabel}”: {selectedGlobalFilterValue === undefined ? "Wszystkie" : formatGlobalFilterValue(selectedGlobalFilterValue)}.
                </p>
              )}
              {readerFilters && (
                <p className="bs-report-schedule-note" role="status">
                  {readerFilters.invalid
                    ? "Popraw filtry raportu, aby zapisać harmonogram."
                    : `Zapiszemy bieżące filtry raportu: ${readerFilters.summary || "brak (wszystkie rekordy)"}.`}
                </p>
              )}
              <form className="bs-report-schedule-form" onSubmit={(event) => void create(event)}>
                <label>
                  <span>Codziennie o</span>
                  <input type="time" required value={dailyTime} onChange={(event) => setDailyTime(event.target.value)} />
                </label>
                <label>
                  <span>Strefa czasowa (IANA)</span>
                  <input type="text" required maxLength={64} value={timezone} onChange={(event) => setTimezone(event.target.value)} placeholder="Europe/Warsaw" />
                </label>
                {globalDateFieldLabel && (
                  <label>
                    <span>Okres dat raportu</span>
                    <select value={globalDatePeriod} onChange={(event) => setGlobalDatePeriod(event.target.value as ReportDatePeriod)}>
                      {REPORT_DATE_PERIOD_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>{option.label}</option>
                      ))}
                    </select>
                  </label>
                )}
                <button type="submit" disabled={busy || !dailyTime || !timezone.trim() || Boolean(readerFilters?.invalid)}>Dodaj harmonogram</button>
              </form>
            </>
          )}
          {message && <p className="bs-report-schedule-note" role="status">{message}</p>}
          {error && <p className="bs-error" role="alert">{error}</p>}
          {busy && <p role="status">Trwa pobieranie lub zapisywanie…</p>}
          {!busy && !error && items.length === 0 && <p className="bs-report-schedule-note" role="status">Brak harmonogramów dla tego raportu.</p>}
          {items.length > 0 && (
            <ul className="bs-report-schedule-list">
              {items.map((schedule) => (
                <li key={schedule.id}>
                  <div className="bs-report-schedule-summary">
                    <span>
                      <strong>{schedule.enabled ? "Aktywny" : "Wyłączony"}</strong>
                      {` · codziennie ${schedule.daily_time} (${schedule.timezone})`}
                      {schedule.global_select_filter_value !== undefined && (
                        <small> Filtr: {schedule.global_select_filter_value == null ? "Wszystkie" : formatGlobalFilterValue(schedule.global_select_filter_value)}</small>
                      )}
                      {schedule.global_text_value !== undefined && (
                        <small> Tekst: „{schedule.global_text_value}”</small>
                      )}
                      {(schedule.global_number_min != null || schedule.global_number_max != null) && (
                        <small> Zakres: {[
                          schedule.global_number_min != null ? `od ${schedule.global_number_min}` : "",
                          schedule.global_number_max != null ? `do ${schedule.global_number_max}` : "",
                        ].filter(Boolean).join(" ")}</small>
                      )}
                      {schedule.global_date_period && (
                        <small> Okres: {REPORT_DATE_PERIOD_OPTIONS.find((option) => option.value === schedule.global_date_period)?.label ?? schedule.global_date_period}</small>
                      )}
                      {schedule.enabled && <small> Następne wykonanie: {formatScheduleDate(schedule.next_run_at, schedule.timezone)}</small>}
                    </span>
                    <div className="bs-report-schedule-actions">
                      <button type="button" aria-expanded={expandedScheduleId === schedule.id} onClick={() => void toggleHistory(schedule.id)} disabled={busy}>
                        {expandedScheduleId === schedule.id ? "Ukryj historię" : "Historia"}
                      </button>
                      {schedule.enabled && <button type="button" onClick={() => void disable(schedule.id)} disabled={busy}>Wyłącz</button>}
                    </div>
                  </div>
                  {expandedScheduleId === schedule.id && (
                    <ol className="bs-report-run-list">
                      {(runsBySchedule[schedule.id] ?? []).length === 0 && !busy
                        ? <li className="bs-report-schedule-note">Brak wykonań.</li>
                        : (runsBySchedule[schedule.id] ?? []).map((run) => {
                            const snapshot = run.status === "completed"
                              ? normalizeReportScheduleSnapshot(run.result)
                              : null;
                            const generatedAt = typeof run.result?.generated_at === "string"
                              ? run.result.generated_at
                              : null;
                            const truncated = run.result?.truncated === true;
                            return (
                              <li key={run.id}>
                                <div><strong>{scheduleRunStatus(run.status)}</strong><span> · {formatScheduleDate(run.scheduled_for, schedule.timezone)}</span></div>
                                <small>Próby: {run.attempts}</small>
                                {generatedAt && <small>Zapisano: {formatScheduleDate(generatedAt, schedule.timezone)}</small>}
                                {snapshot && (
                                  <>
                                    <div className="bs-table-wrap">
                                      <table className="bs-table bs-report-table">
                                        <caption className="bs-report-caption">Zapisana migawka: {snapshot.title}</caption>
                                        <thead>
                                          <tr>
                                            <th scope="col">{snapshot.groupLabel}</th>
                                            {snapshot.seriesLabel && <th scope="col">{snapshot.seriesLabel}</th>}
                                            <th scope="col" className="bs-report-value-heading">{snapshot.aggregateLabel}</th>
                                          </tr>
                                        </thead>
                                        <tbody>
                                          {snapshot.groups.length === 0
                                            ? <tr><td colSpan={snapshot.seriesLabel ? 3 : 2}>Migawka nie zawiera grup.</td></tr>
                                            : snapshot.groups.map((group, index) => (
                                                <tr key={`${group.key}-${group.series_key ?? ""}-${index}`}>
                                                  <th scope="row">{formatGroupKey ? formatGroupKey(group.key) : group.key}</th>
                                                  {snapshot.seriesLabel && <td>{group.series_key ?? "—"}</td>}
                                                  <td className="bs-report-value">{formatValue(group.value)}</td>
                                                </tr>
                                              ))}
                                        </tbody>
                                        {snapshot.total !== undefined && (
                                          <tfoot>
                                            <tr className="bs-report-total">
                                              <th scope="row">Ogółem</th>
                                              {snapshot.seriesLabel && <td />}
                                              <td className="bs-report-value">{snapshot.total === null || snapshot.total === undefined ? "—" : formatValue(snapshot.total)}</td>
                                            </tr>
                                          </tfoot>
                                        )}
                                      </table>
                                    </div>
                                    {truncated && <small role="status">Migawka zawiera pierwsze 100 grup.</small>}
                                    {(onExportRun || onPrintRun || onExportRunXlsx || onExportRunPdf) && (
                                      <div className="bs-report-actions">
                                        {onExportRun && <button type="button" onClick={() => onExportRun(snapshot)}>Pobierz migawkę CSV</button>}
                                        {onPrintRun && (
                                          <button
                                            type="button"
                                            aria-label={`Drukuj migawkę ${snapshot.title} lub zapisz ją jako PDF`}
                                            onClick={() => onPrintRun(formatGroupKey
                                              ? { ...snapshot, groups: snapshot.groups.map((group) => ({ ...group, key: formatGroupKey(group.key) })) }
                                              : snapshot)}
                                          >
                                            Drukuj / Zapisz jako PDF
                                          </button>
                                        )}
                                        {onExportRunXlsx && (
                                          <button
                                            type="button"
                                            disabled={busy}
                                            onClick={() => void exportRunFile("xlsx", schedule.id, run.id)}
                                          >
                                            Pobierz migawkę XLSX
                                          </button>
                                        )}
                                        {onExportRunPdf && (
                                          <button
                                            type="button"
                                            disabled={busy}
                                            onClick={() => void exportRunFile("pdf", schedule.id, run.id)}
                                          >
                                            Pobierz migawkę PDF
                                          </button>
                                        )}
                                      </div>
                                    )}
                                  </>
                                )}
                                {run.result && !snapshot && run.status === "completed" && (
                                  <small className="bs-error">Zapisana migawka ma nieprawidłowy format i nie może zostać wyświetlona, wyeksportowana ani wydrukowana.</small>
                                )}
                                {run.last_error && <small className="bs-error">{run.last_error}</small>}
                              </li>
                            );
                          })}
                    </ol>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}

function containerStyle(node: ViewNode): CSSProperties {
  if (node.type !== "page" && node.type !== "container" && node.type !== "card") return {};
  const props = node.props ?? {};
  const vars: Record<string, string> = {};
  const set = (key: string, value: string | number | undefined, unit = "px") => {
    if (value !== undefined) vars[`--bs-${key}`] = typeof value === "number" ? `${value}${unit}` : value;
  };
  const display = props.layout === "grid" ? "grid" :
    props.layout === "flex" || node.type === "container" ? "flex" : "block";
  set("display-base", display);
  set("wrap-base", props.layout === "flex" ? "wrap" : "nowrap");
  set("direction-base", props.direction === "row" ? "row" : "column");
  set("columns-base", boundedNumber(node, "columns", 2, 1, 12), "");
  set("gap-base", props.gap !== undefined || node.type === "container" ? boundedNumber(node, "gap", 16, 0, 64) : undefined);
  set("padding-base", props.padding !== undefined ? boundedNumber(node, "padding", 16, 0, 64) : undefined);
  set("align-base", alignValue(props.align));
  set("justify-base", justifyValue(props.justify));
  for (const viewport of ["tablet", "mobile"] as const) {
    const responsive = node.responsive?.[viewport];
    if (!responsive) continue;
    if (responsive.layout) {
      set(`display-${viewport}`, responsive.layout);
      set(`wrap-${viewport}`, responsive.layout === "flex" ? "wrap" : "nowrap");
    }
    set(`direction-${viewport}`, responsive.direction);
    set(`columns-${viewport}`, boundedResponsive(responsive.columns, 1, 12), "");
    set(`gap-${viewport}`, boundedResponsive(responsive.gap, 0, 64));
    set(`padding-${viewport}`, boundedResponsive(responsive.padding, 0, 64));
    set(`align-${viewport}`, alignValue(responsive.align));
    set(`justify-${viewport}`, justifyValue(responsive.justify));
  }
  return vars as CSSProperties;
}

function alignValue(value: unknown): string | undefined {
  return value === "start" ? "flex-start" : value === "end" ? "flex-end" :
    value === "center" || value === "stretch" ? value : undefined;
}

function justifyValue(value: unknown): string | undefined {
  return value === "start" ? "flex-start" : value === "end" ? "flex-end" :
    value === "space_between" ? "space-between" :
      value === "center" ? value : undefined;
}

function boundedResponsive(value: number | undefined, min: number, max: number): number | undefined {
  return value === undefined || !Number.isFinite(value) ? undefined : Math.max(min, Math.min(max, value));
}

function nodeStyle(node: ViewNode): CSSProperties {
  const vars: Record<string, string> = {};
  const set = (key: string, value: number | undefined, min: number, max: number, unit: string) => {
    if (value !== undefined && Number.isFinite(value)) vars[`--bs-${key}`] = `${Math.max(min, Math.min(max, value))}${unit}`;
  };
  set("width-base", typeof node.props?.width_percent === "number" ? node.props.width_percent : undefined, 10, 100, "%");
  set("height-base", typeof node.props?.min_height === "number" ? node.props.min_height : undefined, 0, 2000, "px");
  for (const viewport of ["tablet", "mobile"] as const) {
    const responsive: ResponsiveLayout | undefined = node.responsive?.[viewport];
    set(`width-${viewport}`, responsive?.width_percent, 10, 100, "%");
    set(`height-${viewport}`, responsive?.min_height, 0, 2000, "px");
  }
  return vars as CSSProperties;
}

interface ResizeStart {
  pointerId: number;
  startX: number;
  startY: number;
  width: number;
  height: number;
  parentWidth: number;
  scale: number;
  wrapper: HTMLElement;
  originalWidth: string;
  originalHeight: string;
}

function clearResizePreview({ wrapper, originalWidth, originalHeight }: ResizeStart) {
  wrapper.style.width = originalWidth;
  wrapper.style.minHeight = originalHeight;
  wrapper.classList.remove("bs-resizing");
}

function CanvasResizeHandle({ node, onResize, snapToGrid, breakpoint }: {
  node: ViewNode;
  onResize: NonNullable<RenderContext["onResizeNode"]>;
  snapToGrid: boolean;
  breakpoint?: keyof ResponsiveSettings;
}) {
  const start = useRef<ResizeStart | null>(null);
  const responsive = breakpoint ? node.responsive?.[breakpoint] : undefined;
  const propWidth = responsive?.width_percent ?? node.props?.width_percent;
  const propHeight = responsive?.min_height ?? node.props?.min_height;

  useEffect(() => () => {
    if (start.current) clearResizePreview(start.current);
  }, []);

  function readSize(wrapper: HTMLElement) {
    const rect = wrapper.getBoundingClientRect();
    const parentWidth = Math.max(1, wrapper.parentElement?.getBoundingClientRect().width ?? 1);
    const layoutHeight = wrapper.offsetHeight;
    return {
      parentWidth,
      width: typeof propWidth === "number" ? propWidth : (rect.width / parentWidth) * 100,
      height: typeof propHeight === "number" ? propHeight : layoutHeight,
      scale: rect.height > 0 && layoutHeight > 0 ? rect.height / layoutHeight : 1,
    };
  }

  function cancel(event: ReactPointerEvent<HTMLButtonElement>) {
    const drag = start.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    start.current = null;
    clearResizePreview(drag);
  }

  function update(event: ReactPointerEvent<HTMLButtonElement>, commit: boolean) {
    const drag = start.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const dx = event.clientX - drag.startX;
    const dy = event.clientY - drag.startY;
    const width = dx === 0 ? drag.width
      : snapCanvasDimension(drag.width + (dx / drag.parentWidth) * 100, 5, 10, 100, snapToGrid);
    const height = dy === 0 ? drag.height
      : snapCanvasDimension(drag.height + dy / drag.scale, 8, 0, 2000, snapToGrid);
    const dimensions: NodeDimensions = {};
    if (width !== drag.width) dimensions.width_percent = width;
    if (height !== drag.height) dimensions.min_height = height;

    if (commit) {
      cancel(event);
      if (Object.keys(dimensions).length > 0) onResize(node.id, dimensions);
      return;
    }
    drag.wrapper.style.width = dimensions.width_percent === undefined ? drag.originalWidth : `${width}%`;
    drag.wrapper.style.minHeight = dimensions.min_height === undefined ? drag.originalHeight : `${height}px`;
  }

  return (
    <button
      type="button"
      className="bs-canvas-resize-handle"
      aria-label={`Zmień rozmiar: ${node.id}`}
      title="Przeciągnij, aby zmienić szerokość i wysokość. Użyj strzałek klawiatury, aby zmieniać je krokami."
      onPointerDown={(event) => {
        if (start.current || event.button !== 0) return;
        event.preventDefault();
        event.stopPropagation();
        const wrapper = event.currentTarget.parentElement;
        if (!wrapper) return;
        start.current = {
          pointerId: event.pointerId,
          startX: event.clientX,
          startY: event.clientY,
          ...readSize(wrapper),
          wrapper,
          originalWidth: wrapper.style.width,
          originalHeight: wrapper.style.minHeight,
        };
        wrapper.classList.add("bs-resizing");
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => update(event, false)}
      onPointerUp={(event) => update(event, true)}
      onPointerCancel={cancel}
      onLostPointerCapture={cancel}
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => {
        if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
        event.preventDefault();
        event.stopPropagation();
        const wrapper = event.currentTarget.parentElement;
        if (!wrapper || start.current) return;
        const { width, height } = readSize(wrapper);
        const horizontal = event.key === "ArrowLeft" || event.key === "ArrowRight";
        const step = horizontal ? (snapToGrid ? 5 : 2) : (snapToGrid ? 8 : 16);
        const delta = event.key === "ArrowRight" || event.key === "ArrowDown" ? step : -step;
        if (horizontal) {
          const next = snapCanvasDimension(width + delta, step, 10, 100, snapToGrid);
          if (next !== width) onResize(node.id, { width_percent: next });
        } else {
          const next = snapCanvasDimension(height + delta, step, 0, 2000, snapToGrid);
          if (next !== height) onResize(node.id, { min_height: next });
        }
      }}
    >
      <span aria-hidden="true" />
    </button>
  );
}

/** Renderuje pojedynczy węzeł i jego poddrzewo. */
export function RenderNode({ node, ctx }: { node: ViewNode; ctx: RenderContext }): ReactNode {
  const isContainer = node.type === "page" || node.type === "container" || node.type === "card";
  const inner = isContainer ? (
    <Fragment>
      {node.type === "page" && <h1>{prop(node, "title", "")}</h1>}
      {node.type === "card" && prop(node, "title", "") ? <h3>{prop(node, "title", "")}</h3> : null}
      <div className="bs-node-children" style={containerStyle(node)}>
        {(node.children ?? []).map((child) => (
          <RenderNode key={child.id} node={child} ctx={ctx} />
        ))}
      </div>
    </Fragment>
  ) : (
    renderLeaf(node, ctx)
  );

  if (!ctx.editing) {
    return <div className={`bs-node bs-${node.type}`} style={nodeStyle(node)}>{inner}</div>;
  }

  const selected = ctx.selectedId === node.id || ctx.selectedIds?.includes(node.id) === true;
  const canAcceptComponent = (event: React.DragEvent<HTMLDivElement>) =>
    Array.from(event.dataTransfer.types).includes("application/x-business-studio-component") &&
    Boolean(ctx.canDropComponent?.(node.id));
  return (
    <div
      className={`bs-node bs-${node.type}${selected ? " bs-selected" : ""}`}
      data-node-id={node.id}
      data-bs-editing="true"
      onClick={(e) => {
        e.stopPropagation();
        ctx.onSelect?.(node.id, e.shiftKey);
      }}
      onDragOver={(event) => {
        if (!canAcceptComponent(event)) return;
        event.preventDefault();
        event.stopPropagation();
        event.dataTransfer.dropEffect = "copy";
        event.currentTarget.classList.add("bs-drop-target");
      }}
      onDragLeave={(event) => event.currentTarget.classList.remove("bs-drop-target")}
      onDrop={(event) => {
        if (!canAcceptComponent(event)) return;
        event.preventDefault();
        event.stopPropagation();
        event.currentTarget.classList.remove("bs-drop-target");
        const componentType = event.dataTransfer.getData("application/x-business-studio-component");
        if (componentType) ctx.onDropComponent?.(componentType, node.id);
      }}
      style={{
        ...nodeStyle(node),
        padding: 8,
        borderRadius: 6,
      }}
    >
      {inner}
      {ctx.selectedId === node.id && isContainer && ctx.onResizeNode && (
        <CanvasResizeHandle
          key={ctx.resizeBreakpoint ?? "base"}
          node={node}
          onResize={ctx.onResizeNode}
          snapToGrid={ctx.snapToGrid !== false}
          breakpoint={ctx.resizeBreakpoint}
        />
      )}
    </div>
  );
}

/** Renderuje całą stronę (korzeń drzewa). */
export function RenderView({ root, ctx, scopeKey }: { root: ViewNode; ctx: RenderContext; scopeKey?: string }): ReactNode {
  return <RenderViewPage key={scopeKey ?? root.id} root={root} ctx={ctx} />;
}

function RenderViewPage({ root, ctx }: { root: ViewNode; ctx: RenderContext }): ReactNode {
  const [formValues, setFormValues] = useState<Record<string, Record<string, unknown>>>({});
  const [globalDateRange, setGlobalDateRange] = useState<GlobalDateRange>(EMPTY_GLOBAL_DATE_RANGE);
  const [globalSelectValues, setGlobalSelectValues] = useState<Record<string, string>>({});
  const globalSelectFilters = useMemo(
    () => collectGlobalSelectFilters(root, ctx.entities),
    [root, ctx.entities],
  );
  const hasGlobalDateFilter = nodeTreeContainsType(root, "date_filter");
  const onFormValuesChange = useCallback((formId: string, values: Record<string, unknown>) => {
    setFormValues((current) => {
      const previous = current[formId];
      const same = previous && Object.keys(values).length === Object.keys(previous).length &&
        Object.entries(values).every(([name, value]) => Object.is(previous[name], value));
      return same ? current : { ...current, [formId]: values };
    });
  }, []);
  useEffect(() => {
    if (!hasGlobalDateFilter) setGlobalDateRange(EMPTY_GLOBAL_DATE_RANGE);
  }, [hasGlobalDateFilter]);
  useEffect(() => {
    const activeDefinitions = new Map(
      globalSelectFilters.map((definition) => [globalSelectFilterStateKey(definition), definition]),
    );
    setGlobalSelectValues((current) => {
      let changed = false;
      const next: Record<string, string> = {};
      for (const [key, value] of Object.entries(current)) {
        const definition = activeDefinitions.get(key);
        if (definition && isGlobalSelectFilterValue(definition, value)) next[key] = value;
        else changed = true;
      }
      return changed ? next : current;
    });
  }, [globalSelectFilters]);
  const onGlobalDateRangeChange = useCallback((range: GlobalDateRange) => {
    setGlobalDateRange((current) => current.start === range.start && current.end === range.end ? current : range);
  }, []);
  const onGlobalSelectFilterChange = useCallback((selectionKey: string, value: string | undefined) => {
    setGlobalSelectValues((current) => {
      if (value === undefined) {
        if (!(selectionKey in current)) return current;
        const next = { ...current };
        delete next[selectionKey];
        return next;
      }
      return current[selectionKey] === value ? current : { ...current, [selectionKey]: value };
    });
  }, []);
  const pageContext = useMemo(
    () => ({
      ...ctx,
      formValues,
      onFormValuesChange,
      globalDateRange,
      onGlobalDateRangeChange,
      globalSelectFilters,
      globalSelectValues,
      onGlobalSelectFilterChange,
    }),
    [ctx, formValues, onFormValuesChange, globalDateRange, onGlobalDateRangeChange, globalSelectFilters, globalSelectValues, onGlobalSelectFilterChange],
  );
  return <RenderNode node={root} ctx={pageContext} />;
}

function nodeTreeContainsType(root: ViewNode, type: string): boolean {
  return root.type === type || (root.children ?? []).some((child) => nodeTreeContainsType(child, type));
}

function globalSelectFilterStateKey(definition: GlobalSelectFilterDefinition): string {
  return JSON.stringify([
    definition.id,
    definition.entity,
    definition.field,
    definition.kind,
    definition.targetEntity,
  ]);
}

function collectGlobalSelectFilters(root: ViewNode, entities: Entity[]): GlobalSelectFilterDefinition[] {
  const definitions: GlobalSelectFilterDefinition[] = [];
  const visit = (node: ViewNode) => {
    if (node.type === "global_select_filter") {
      const entityName = node.props?.entity;
      const fieldName = node.props?.field;
      const entity = typeof entityName === "string" ? entities.find((item) => item.name === entityName) : undefined;
      const field = entity?.fields.find((item) => item.name === fieldName);
      if (entity && field?.type === "enum" && hasSupportedGlobalSelectFilterOptions(field.options)) {
        definitions.push({
          id: node.id,
          entity: entity.name,
          field: field.name,
          kind: "enum",
          options: field.options,
        });
      } else if (entity && field?.type === "boolean") {
        definitions.push({
          id: node.id,
          entity: entity.name,
          field: field.name,
          kind: "boolean",
          options: GLOBAL_BOOLEAN_FILTER_OPTIONS,
        });
      } else if (entity && field?.type === "relation" && field.target) {
        const target = entities.find((item) => item.name === field.target);
        const displayField = target?.display_field ??
          target?.fields.find((candidate) => candidate.type !== "relation")?.name;
        if (target && displayField) {
          definitions.push({
            id: node.id,
            entity: entity.name,
            field: field.name,
            kind: "relation",
            targetEntity: target.name,
            targetDisplayField: displayField,
          });
        }
      }
    }
    for (const child of node.children ?? []) visit(child);
  };
  visit(root);
  return definitions;
}
