export interface GroupedReportCsv {
  title: string;
  groupLabel: string;
  aggregateLabel: string;
  groups: ReadonlyArray<{ key: string; value: number | string }>;
}

const NUMERIC_VALUE = /^[+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?$/;

function csvCell(value: string | number, allowNumeric: boolean): string {
  if (typeof value === "number" && !Number.isFinite(value)) {
    throw new Error("Raport zawiera nieprawidłową wartość liczbową.");
  }
  const text = String(value);
  const isNumeric = allowNumeric && (typeof value === "number" || NUMERIC_VALUE.test(text));
  const formulaLike = /^[\t\r\n]/.test(text) || /^[\s]*[=+\-@]/.test(text);
  const safeText = formulaLike && !isNumeric ? `'${text}` : text;
  return `"${safeText.replaceAll('"', '""')}"`;
}

export function buildGroupedReportCsv(report: GroupedReportCsv): string {
  const header = [csvCell(report.groupLabel, false), csvCell(report.aggregateLabel, false)].join(",");
  const rows = report.groups.map((group) => [
    csvCell(group.key, false),
    csvCell(group.value, true),
  ].join(","));
  return `\uFEFF${[header, ...rows].join("\r\n")}\r\n`;
}

export function groupedReportFilename(title: string): string {
  const slug = title
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80);
  return `${slug || "raport"}.csv`;
}
