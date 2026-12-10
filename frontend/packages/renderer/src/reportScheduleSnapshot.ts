import type { AggregateGroup } from "./data";

export interface ReportScheduleSnapshotOutput {
  title: string;
  groupLabel: string;
  seriesLabel?: string;
  aggregateLabel: string;
  groups: AggregateGroup[];
  total?: number | string | null;
  generatedAt?: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function isMetric(value: unknown): value is number | string {
  return typeof value === "string" || (typeof value === "number" && Number.isFinite(value));
}

/** Validate a saved Runtime snapshot before rendering or exporting it. */
export function normalizeReportScheduleSnapshot(value: unknown): ReportScheduleSnapshotOutput | null {
  if (!isRecord(value) || typeof value.title !== "string" || !Array.isArray(value.groups)) return null;
  if (value.groups.length > 100) return null;

  const groups: AggregateGroup[] = [];
  for (const candidate of value.groups) {
    if (!isRecord(candidate) || typeof candidate.key !== "string") return null;
    if (!(candidate.value === null || isMetric(candidate.value))) return null;
    if (candidate.series_key !== undefined && typeof candidate.series_key !== "string") return null;
    groups.push({
      key: candidate.key,
      value: candidate.value === null ? "—" : candidate.value,
      ...(typeof candidate.series_key === "string" ? { series_key: candidate.series_key } : {}),
    });
  }

  let total: number | string | null | undefined;
  if (Object.hasOwn(value, "total")) {
    if (value.total !== null && !isMetric(value.total)) return null;
    total = value.total as number | string | null;
  }

  const hasSeries = groups.some((group) => group.series_key !== undefined);
  const groupLabel = typeof value.group_label === "string" ? value.group_label : "Grupa";
  const seriesLabel = typeof value.series_label === "string"
    ? value.series_label
    : hasSeries ? "Seria" : undefined;
  const aggregateLabel = typeof value.aggregate_label === "string" ? value.aggregate_label : "Wartość";

  return {
    title: value.title,
    groupLabel,
    ...(seriesLabel ? { seriesLabel } : {}),
    aggregateLabel,
    groups,
    ...(total !== undefined ? { total } : {}),
    ...(typeof value.generated_at === "string" && value.generated_at.length <= 64 && Number.isFinite(Date.parse(value.generated_at))
      ? { generatedAt: value.generated_at }
      : {}),
  };
}
