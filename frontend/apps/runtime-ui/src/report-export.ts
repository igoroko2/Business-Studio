import type { GroupedReportOutputData } from "@business-studio/renderer";

export type GroupedReportCsv = GroupedReportOutputData;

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
  const header = [
    csvCell(report.groupLabel, false),
    ...(report.seriesLabel ? [csvCell(report.seriesLabel, false)] : []),
    csvCell(report.aggregateLabel, false),
  ].join(",");
  const rows = report.groups.map((group) => [
    csvCell(group.key, false),
    ...(report.seriesLabel ? [csvCell(group.series_key ?? "—", false)] : []),
    csvCell(group.value, true),
  ].join(","));
  if (report.total !== undefined) {
    rows.push([
      csvCell("Ogółem", false),
      ...(report.seriesLabel ? [csvCell("", false)] : []),
      csvCell(report.total ?? "—", true),
    ].join(","));
  }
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

function htmlText(value: string | number): string {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "\"": "&quot;",
    "'": "&#39;",
  })[character] ?? character);
}

export function buildGroupedReportPrintHtml(report: GroupedReportCsv): string {
  const rows = report.groups.map((group) =>
    `<tr><th scope="row">${htmlText(group.key)}</th>${report.seriesLabel ? `<td>${htmlText(group.series_key ?? "—")}</td>` : ""}<td>${htmlText(group.value)}</td></tr>`,
  ).join("");
  const totalRow = report.total === undefined
    ? ""
    : `<tr class="report-total"><th scope="row">Ogółem</th>${report.seriesLabel ? "<td></td>" : ""}<td>${htmlText(report.total ?? "—")}</td></tr>`;
  const seriesSummary = report.seriesLabel ? ` · ${htmlText(report.seriesLabel)}` : "";
  const seriesHeader = report.seriesLabel ? `<th scope="col">${htmlText(report.seriesLabel)}</th>` : "";
  const generatedAt = report.generatedAt
    ? `<p>Wygenerowano: ${htmlText(report.generatedAt)}</p>`
    : "";
  return `<!doctype html>
<html lang="pl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>${htmlText(report.title)}</title>
  <style>
    :root { color-scheme: light; font-family: system-ui, sans-serif; color: #172033; }
    body { margin: 28px; background: #fff; }
    main { max-width: 1000px; margin: 0 auto; }
    h1 { margin: 0 0 6px; font-size: 24px; }
    p { margin: 0 0 18px; color: #475569; }
    button { margin: 0 0 16px; padding: 8px 12px; font: inherit; }
    table { width: 100%; border-collapse: collapse; }
    th, td { padding: 9px 10px; text-align: left; border-bottom: 1px solid #cbd5e1; }
    thead { background: #f1f5f9; }
    tbody td { text-align: right; font-variant-numeric: tabular-nums; }
    tfoot, .report-total { font-weight: 700; }
    @page { margin: 15mm; }
    @media print { body { margin: 0; } button { display: none; } tr { break-inside: avoid; } }
  </style>
</head>
<body>
  <main>
    <h1>${htmlText(report.title)}</h1>
    ${generatedAt}
    <p>${htmlText(report.groupLabel)}${seriesSummary} · ${htmlText(report.aggregateLabel)}</p>
    <button id="print-action" type="button">Drukuj / Zapisz jako PDF</button>
    <table>
      <thead><tr><th scope="col">${htmlText(report.groupLabel)}</th>${seriesHeader}<th scope="col">${htmlText(report.aggregateLabel)}</th></tr></thead>
      <tbody>${rows}</tbody>
      ${totalRow ? `<tfoot>${totalRow}</tfoot>` : ""}
    </table>
  </main>
</body>
</html>`;
}
