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

export function groupedReportXlsxFilename(title: string): string {
  return groupedReportFilename(title).replace(/\.csv$/, ".xlsx");
}

export function groupedReportPdfFilename(title: string): string {
  return groupedReportFilename(title).replace(/\.csv$/, ".pdf");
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

// Inside a CSS string every character outside [A-Za-z0-9 ] becomes a hex escape, so no
// text from the Blueprint or data can close the string, the rule or the <style> element.
function cssString(value: string): string {
  const escaped = Array.from(value)
    .map((character) => /[A-Za-z0-9 ]/.test(character)
      ? character
      : `\\${character.codePointAt(0)!.toString(16)} `)
    .join("");
  return `"${escaped}"`;
}

export interface ReportPrintContext {
  /** Application name from the Blueprint (meta.name). */
  appName?: string;
  /** Short brand text from the application theme (theme.logo_text). */
  logoText?: string;
  /** When the print view was opened, already formatted for the reader. */
  printedAt?: string;
}

export function buildGroupedReportPrintHtml(report: GroupedReportCsv, context: ReportPrintContext = {}): string {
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
  const appName = context.appName?.trim() ?? "";
  const logoText = context.logoText?.trim() ?? "";
  const brandName = logoText || appName;
  const brandHeader = brandName
    ? `<header class="report-brand"><strong>${htmlText(brandName)}</strong>${logoText && appName && appName !== logoText ? `<span>${htmlText(appName)}</span>` : ""}</header>`
    : "";
  const printedAt = context.printedAt?.trim()
    ? `<p class="report-printed">Wydrukowano: ${htmlText(context.printedAt.trim())}</p>`
    : "";
  // Repeated on every printed page through @page margin boxes; the page counter is
  // filled in by the browser's print engine (Chromium supports it; others ignore it).
  const footerText = [brandName, report.title].filter(Boolean).join(" · ");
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
    .report-brand { display: flex; align-items: baseline; gap: 10px; margin: 0 0 14px; padding: 0 0 10px; border-bottom: 2px solid #172033; }
    .report-brand strong { font-size: 18px; }
    .report-brand span { color: #475569; }
    .report-printed { font-size: 13px; }
    @page {
      margin: 15mm 15mm 18mm;
      @bottom-left { content: ${cssString(footerText)}; font: 9pt system-ui, sans-serif; color: #475569; }
      @bottom-right { content: "Strona " counter(page) " z " counter(pages); font: 9pt system-ui, sans-serif; color: #475569; }
    }
    /* The grand total is printed once, after the last group: a repeated <tfoot> would read
       as a per-page subtotal. Column headers (<thead>) still repeat on every page. */
    @media print { body { margin: 0; } button { display: none; } tr { break-inside: avoid; } tfoot { display: table-row-group; } }
  </style>
</head>
<body>
  <main>
    ${brandHeader}
    <h1>${htmlText(report.title)}</h1>
    ${generatedAt}
    ${printedAt}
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
