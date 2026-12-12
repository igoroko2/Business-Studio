import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { SampleDataSource } from "./data";
import { RenderView, comboRows, snapCanvasDimension, snapshotExportCallbacks } from "./render";
import type { Entity, ViewNode } from "./blueprint";

describe("layout rendered from Blueprint", () => {
  it("renders tag lists as bounded, accessible form controls", () => {
    const entity = {
      name: "customer",
      label: "Klient",
      fields: [{ name: "tags", label: "Tagi", type: "tags" as const, default: ["VIP"] }],
    };
    const root: ViewNode = {
      id: "customer-form",
      type: "form",
      props: { entity: "customer", fields: ["tags"] },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([entity]), entities: [entity], mode: "runtime" }} />,
    );

    expect(html).toContain('role="group" aria-label="Tagi: Tagi"');
    expect(html).toContain('aria-label="Nowy tag: Tagi"');
    expect(html).toContain('aria-label="Usuń tag VIP"');
    expect(html).toContain("50 tagów");
  });

  it("shows record history actions only when Runtime provides the history endpoint", () => {
    const entity = {
      name: "customer",
      label: "Klient",
      fields: [{ name: "name", label: "Nazwa", type: "text" as const }],
    };
    const root: ViewNode = {
      id: "customer-table",
      type: "table",
      props: { entity: "customer", columns: ["name"] },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: new SampleDataSource([entity]),
          entities: [entity],
          mode: "runtime",
          onHistory: async () => ({ entries: [], total: 0 }),
        }}
      />,
    );

    expect(html).toContain('aria-label="Historia rekordu 1"');
    expect(html).toContain(">Historia</button>");
  });

  it("renders a declared workflow output as escaped text", () => {
    const root: ViewNode = {
      id: "result",
      type: "text",
      props: {
        content: "fallback",
        content_source: "workflow_output",
        workflow_id: "save_result",
        workflow_output: "message",
      },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: new SampleDataSource([]),
          entities: [],
          mode: "runtime",
          workflowOutputs: { save_result: { message: "<b>Gotowe</b>" } },
        }}
      />,
    );

    expect(html).toContain("&lt;b&gt;Gotowe&lt;/b&gt;");
    expect(html).not.toContain("<b>Gotowe</b>");
  });

  it("renders a numeric workflow output in a KPI", () => {
    const root: ViewNode = {
      id: "total",
      type: "stat",
      props: {
        label: "Suma zamówień",
        value_source: "workflow_output",
        workflow_id: "calculate_total",
        workflow_output: "total",
      },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: new SampleDataSource([]),
          entities: [],
          mode: "runtime",
          workflowOutputs: { calculate_total: { total: 124.5 } },
        }}
      />,
    );

    expect(html).toContain('<div class="bs-stat-value">124,50</div>');
    expect(html).toContain("Suma zamówień");
  });

  it("formats KPI currency values without changing the source precision", () => {
    const root: ViewNode = {
      id: "revenue",
      type: "stat",
      props: {
        entity: "orders",
        aggregate: "sum",
        value_field: "amount",
        number_format: "currency",
        number_locale: "en-US",
        currency_code: "USD",
      },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{ data: { list: () => [{ id: 1, amount: 12345.6 }] }, entities: [], mode: "builder" }}
      />,
    );

    expect(html).toContain('<div class="bs-stat-value">12,345.60\u00a0USD</div>');
  });

  it("previews a computed stat in the Builder and reports a zero divisor instead of a number", () => {
    const stat = (props: Record<string, unknown>): ViewNode => ({
      id: "average-order",
      type: "stat",
      props: {
        entity: "orders",
        label: "Średnie zamówienie",
        value_source: "formula",
        formula_operator: "divide",
        formula_left_aggregate: "sum",
        formula_left_field: "amount",
        formula_right_aggregate: "count",
        formula_scale: 2,
        ...props,
      },
      children: [],
    });
    const records = [{ id: 1, amount: 100 }, { id: 2, amount: 25 }];
    const render = (root: ViewNode, rows = records) => renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: { list: () => rows }, entities: [], mode: "builder" }} />,
    );

    expect(render(stat({}))).toContain('<div class="bs-stat-value">62,50</div>');
    expect(render(stat({ formula_operator: "percent", formula_right_aggregate: "sum", formula_right_field: "amount", formula_left_aggregate: "max", formula_scale: 1 })))
      .toContain('<div class="bs-stat-value">80,0%</div>');
    const empty = render(stat({}), []);
    expect(empty).toContain('<div class="bs-stat-value">—</div>');
    expect(empty).toContain("Nie można obliczyć: dzielnik wynosi zero.");
  });

  it("shows that a Runtime without the formula API cannot compute the stat", () => {
    const html = renderToStaticMarkup(
      <RenderView
        root={{ id: "ratio", type: "stat", props: { entity: "orders", value_source: "formula" }, children: [] }}
        ctx={{ data: { list: () => [] }, entities: [], mode: "runtime" }}
      />,
    );
    expect(html).toContain("Runtime nie obsługuje metryk wyliczanych.");
  });

  it("groups a Builder chart preview by quarter only for a date field", () => {
    const entities: Entity[] = [{
      name: "faktura",
      label: "Faktura",
      fields: [{ name: "wystawiono", label: "Wystawiono", type: "date" }, { name: "kwota", label: "Kwota", type: "decimal" }],
    }];
    const rows = [
      { id: 1, wystawiono: "2026-01-05", kwota: 10 },
      { id: 2, wystawiono: "2026-02-20", kwota: 5 },
      { id: 3, wystawiono: "2026-04-01", kwota: 7 },
    ];
    const chart = (props: Record<string, unknown>): ViewNode => ({
      id: "sales",
      type: "chart",
      props: { entity: "faktura", kind: "bar", group_by: "wystawiono", aggregate: "sum", value_field: "kwota", ...props },
      children: [],
    });
    const render = (root: ViewNode) => renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: { list: () => rows }, entities, mode: "builder" }} />,
    );
    const quarterly = render(chart({ group_interval: "quarter" }));
    expect(quarterly).toContain("I kw. 2026");
    expect(quarterly).toContain("II kw. 2026");
    expect(quarterly).not.toContain("2026-Q1");
    expect(quarterly).not.toContain("2026-01-05");
    expect(render(chart({ group_interval: "day" }))).toContain("2026-01-05");
  });

  it("groups a Builder report preview by quarter with reader labels", () => {
    const entities: Entity[] = [{
      name: "faktura",
      label: "Faktura",
      fields: [
        { name: "wystawiono", label: "Wystawiono", type: "date" },
        { name: "status", label: "Status", type: "text" },
        { name: "kwota", label: "Kwota", type: "decimal" },
      ],
    }];
    const rows = [
      { id: 1, wystawiono: "2026-01-05", status: "a", kwota: 10 },
      { id: 2, wystawiono: "2026-02-20", status: "a", kwota: 5 },
      { id: 3, wystawiono: "2026-04-01", status: "b", kwota: 7 },
    ];
    const report = (props: Record<string, unknown>): ViewNode => ({
      id: "sales-report",
      type: "report",
      props: { title: "Sprzedaż", entity: "faktura", group_by: "wystawiono", aggregate: "sum", value_field: "kwota", show_total: true, ...props },
      children: [],
    });
    const render = (root: ViewNode) => renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: { list: () => rows }, entities, mode: "builder" }} />,
    );
    const quarterly = render(report({ group_interval: "quarter" }));
    expect(quarterly).toContain('<th scope="col">Wystawiono (kwartał)</th>');
    expect(quarterly).toMatch(/title="2026-Q1">I kw\. 2026<\/th><td class="bs-report-value">15<\/td>/);
    expect(quarterly).toMatch(/title="2026-Q2">II kw\. 2026<\/th><td class="bs-report-value">7<\/td>/);
    expect(quarterly).toContain("2 grup");
    const daily = render(report({ group_interval: "day" }));
    expect(daily).toContain('<th scope="col">Wystawiono</th>');
    expect(daily).toContain(">2026-01-05</th>");
    // A stale interval on a non-date group field is ignored instead of breaking the preview.
    expect(render(report({ group_by: "status", group_interval: "quarter" }))).toContain('<th scope="col">Status</th>');
  });

  it("renders an accessible page-wide date range control", () => {
    const root: ViewNode = {
      id: "orders-date-filter",
      type: "date_filter",
      props: { label: "Data zamówienia" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([]), entities: [], mode: "runtime" }} />,
    );

    expect(html).toContain('<fieldset class="bs-date-filter" aria-label="Data zamówienia">');
    expect(html).toContain('aria-label="Data zamówienia: od"');
    expect(html).toContain('aria-label="Data zamówienia: do"');
    expect(html).toContain("Wyczyść zakres");
  });

  it("renders enum options in an accessible page-wide selector", () => {
    const entity: Entity = {
      name: "orders",
      label: "Zamówienia",
      fields: [{ name: "status", label: "Status", type: "enum", options: ["new", "closed"] }],
    };
    const root: ViewNode = {
      id: "status-filter",
      type: "global_select_filter",
      props: { entity: "orders", field: "status", label: "Status zamówienia" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([entity]), entities: [entity], mode: "runtime" }} />,
    );

    expect(html).toContain('class="bs-enum-filter"');
    expect(html).toContain('aria-label="Status zamówienia"');
    expect(html).toContain(">Wszystkie</option>");
    expect(html).toContain(">new</option>");
    expect(html).toContain(">closed</option>");
  });

  it("offers Tak and Nie for a yes/no page-wide selector", () => {
    const entity: Entity = {
      name: "orders",
      label: "Zamówienia",
      fields: [{ name: "paid", label: "Opłacone", type: "boolean" }],
    };
    const root: ViewNode = {
      id: "paid-filter",
      type: "global_select_filter",
      props: { entity: "orders", field: "paid", label: "Opłacone" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([entity]), entities: [entity], mode: "runtime" }} />,
    );

    expect(html).toContain('aria-label="Opłacone"');
    expect(html).not.toContain('disabled=""');
    expect(html).toContain('<option value="option:0">Tak</option>');
    expect(html).toContain('<option value="option:1">Nie</option>');
  });

  it("disables a global selector when enum options exceed the typed API contract", () => {
    const entity: Entity = {
      name: "orders",
      label: "Zamówienia",
      fields: [{ name: "status", label: "Status", type: "enum", options: ["new", " closed "] }],
    };
    const root: ViewNode = {
      id: "status-filter",
      type: "global_select_filter",
      props: { entity: "orders", field: "status", label: "Status zamówienia" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([entity]), entities: [entity], mode: "runtime" }} />,
    );

    expect(html).toContain("disabled=\"\"");
    expect(html).toContain('role="alert"');
    expect(html).toContain("bez spacji brzegowych");
    expect(html).not.toContain("> closed </option>");
  });

  it("renders the selected chart aggregation from the configured entity fields", () => {
    const root: ViewNode = {
      id: "average-chart",
      type: "chart",
      props: { entity: "orders", group_by: "status", value_field: "amount", aggregate: "avg" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: () => [
            { id: 1, status: "open", amount: 10 },
            { id: 2, status: "open", amount: 30 },
            { id: 3, status: "closed", amount: 4 },
          ] },
          entities: [],
        }}
      />,
    );

    expect(html).toContain('<span class="bs-chart-key" title="open">open</span>');
    expect(html).toContain('<span class="bs-chart-value">20</span>');
    expect(html).toContain('<span class="bs-chart-value">4</span>');
  });

  it("renders a grouped report table from filtered sample data", () => {
    const entity: Entity = {
      name: "orders",
      label: "Zamówienia",
      fields: [
        { name: "status", label: "Status", type: "enum", options: ["open", "closed"] },
        { name: "amount", label: "Wartość", type: "decimal" },
      ],
    };
    const root: ViewNode = {
      id: "orders-report",
      type: "report",
      props: {
        title: "Wartość według statusu",
        entity: "orders",
        group_by: "status",
        value_field: "amount",
        aggregate: "sum",
        analytics_filters: [{ field: "status", operator: "equals", value: "open" }],
        number_format: "currency",
        currency_code: "PLN",
      },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: () => [
            { id: 1, status: "open", amount: 10.25 },
            { id: 2, status: "open", amount: 2.5 },
            { id: 3, status: "closed", amount: 80 },
          ] },
          entities: [entity],
          mode: "builder",
          canExportGroupedReport: () => true,
          onExportGroupedReport: () => undefined,
          onPrintGroupedReport: () => undefined,
        }}
      />,
    );

    expect(html).toContain("Wartość według statusu");
    expect(html).toContain('<table class="bs-table bs-report-table">');
    expect(html).toContain("Status");
    expect(html).toContain("Suma");
    expect(html).toContain("12,75\u00a0PLN");
    expect(html).not.toContain("closed");
    expect(html).not.toContain("Pobierz CSV");
    expect(html).not.toContain("Drukuj / Zapisz jako PDF");
  });

  it("renders reader text and number filters only for declared fields of a supported type (#261)", () => {
    const entity: Entity = {
      name: "orders",
      label: "Zamówienia",
      fields: [
        { name: "customer", label: "Klient", type: "text" },
        { name: "amount", label: "Wartość", type: "decimal" },
        { name: "status", label: "Status", type: "enum", options: ["open", "closed"] },
      ],
    };
    const render = (props: Record<string, unknown>) => renderToStaticMarkup(
      <RenderView
        root={{ id: "orders-report", type: "report", props: { title: "Raport", entity: "orders", group_by: "status", ...props }, children: [] }}
        ctx={{ data: { list: () => [] }, entities: [entity], mode: "builder" }}
      />,
    );

    const html = render({ global_text_field: "customer", global_number_field: "amount" });
    expect(html).toContain('aria-label="Filtry raportu Raport"');
    expect(html).toContain('aria-label="Klient: zawiera"');
    expect(html).toContain('maxLength="200"');
    expect(html).toContain('aria-label="Wartość: od"');
    expect(html).toContain('aria-label="Wartość: do"');
    expect(html).toContain('step="any"');
    expect(render({})).not.toContain("Filtry raportu");

    // A field of the wrong type is not offered to the reader and is reported.
    const wrong = render({ global_number_field: "customer" });
    expect(wrong).not.toContain("Filtry raportu");
    expect(wrong).toContain("Pole filtra raportu nie istnieje albo ma nieobsługiwany typ.");
  });

  it("shows report schedule controls only in Runtime", () => {
    const root: ViewNode = {
      id: "daily-report",
      type: "report",
      props: { entity: "orders", group_by: "status", title: "Zamówienia" },
      children: [],
    };
    const callbacks = {
      reportSchedulePageId: "dashboard",
      onListReportSchedules: async () => [],
      onCreateReportSchedule: async () => ({
        id: "schedule-1", report_id: "daily-report", page_id: "dashboard", daily_time: "09:00",
        timezone: "Europe/Warsaw", next_run_at: "2026-12-11T08:00:00+00:00", enabled: true,
        created_at: "2026-12-10T12:00:00+00:00",
      }),
      onListReportScheduleRuns: async () => [],
      onDisableReportSchedule: async () => undefined,
    };
    const runtimeHtml = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([]), entities: [], mode: "runtime", ...callbacks }} />,
    );
    const builderHtml = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([]), entities: [], mode: "builder", ...callbacks }} />,
    );

    expect(runtimeHtml).toContain("Zarządzaj harmonogramami");
    expect(runtimeHtml).toContain('aria-expanded="false"');
    expect(builderHtml).not.toContain("Zarządzaj harmonogramami");

    const filteredRoot: ViewNode = {
      ...root,
      props: { ...root.props, global_filter_id: "orders-status-filter" },
    };
    const filteredHtml = renderToStaticMarkup(
      <RenderView
        root={filteredRoot}
        ctx={{
          data: new SampleDataSource([]),
          entities: [{
            name: "orders",
            label: "Zamówienia",
            fields: [{ name: "status", label: "Status", type: "enum", options: ["open", "closed"] }],
          }],
          mode: "runtime",
          globalSelectFilters: [{ id: "orders-status-filter", entity: "orders", field: "status", kind: "enum", options: ["open", "closed"] }],
          globalSelectValues: { "orders:orders-status-filter": "closed" },
          ...callbacks,
        }}
      />,
    );

    expect(filteredHtml).toContain("Zarządzaj harmonogramami");
    expect(filteredHtml).not.toContain("globalnego zakresu dat");
  });

  it("renders a relation global filter with its target records", () => {
    const entities: Entity[] = [
      {
        name: "customers",
        label: "Klienci",
        display_field: "name",
        fields: [{ name: "name", label: "Nazwa", type: "text" }],
      },
      {
        name: "tasks",
        label: "Zadania",
        fields: [{ name: "customer_id", label: "Klient", type: "relation", target: "customers", required: true }],
      },
    ];
    const root: ViewNode = {
      id: "customer-filter",
      type: "global_select_filter",
      props: { entity: "tasks", field: "customer_id", label: "Klient" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: new SampleDataSource(entities),
          entities,
          mode: "runtime",
          globalSelectFilters: [{
            id: "customer-filter",
            entity: "tasks",
            field: "customer_id",
            kind: "relation",
            targetEntity: "customers",
            targetDisplayField: "name",
          }],
        }}
      />,
    );

    expect(html).toContain('aria-label="Klient"');
    expect(html).toContain("Wszystkie");
    expect(html).toContain("Nazwa 1");
    expect(html).toContain("widocznych dla bieżącej roli");
  });

  it("renders grouped reports by a primary and secondary field", () => {
    const entity: Entity = {
      name: "orders",
      label: "Zamówienia",
      fields: [
        { name: "department", label: "Dział", type: "text" },
        { name: "status", label: "Status", type: "enum", options: ["open", "closed"] },
        { name: "amount", label: "Wartość", type: "decimal" },
      ],
    };
    const root: ViewNode = {
      id: "orders-report-multigroup",
      type: "report",
      props: {
        title: "Wartość według działu i statusu",
        entity: "orders",
        group_by: "department",
        series_field: "status",
        value_field: "amount",
        aggregate: "sum",
        sort_by: "value",
        sort_direction: "desc",
        show_total: true,
      },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: () => [
            { id: 1, department: "Serwis", status: "Nowe", amount: 120 },
            { id: 2, department: "Serwis", status: "W toku", amount: 35 },
            { id: 3, department: "Sprzedaż", status: "Nowe", amount: 80 },
          ] },
          entities: [entity],
          mode: "builder",
        }}
      />,
    );

    expect(html).toContain("Dział");
    expect(html).toContain("Status");
    expect(html).toContain('<th scope="row" class="bs-report-group" title="Serwis">Serwis</th><td class="bs-report-group" title="Nowe">Nowe</td>');
    expect(html).toContain('<th scope="row" class="bs-report-group" title="Serwis">Serwis</th><td class="bs-report-group" title="W toku">W toku</td>');
    expect(html).toContain("120");
    expect(html).toContain("35");
    expect(html).toContain('<tr class="bs-report-total"><th scope="row">Ogółem</th><td></td><td class="bs-report-value">235</td></tr>');
    expect(html.indexOf('title="Serwis">Serwis</th><td class="bs-report-group" title="Nowe">Nowe')).toBeLessThan(
      html.indexOf('title="Sprzedaż">Sprzedaż</th><td class="bs-report-group" title="Nowe">Nowe'),
    );
    expect(html.indexOf('title="Sprzedaż">Sprzedaż</th><td class="bs-report-group" title="Nowe">Nowe')).toBeLessThan(
      html.indexOf('title="Serwis">Serwis</th><td class="bs-report-group" title="W toku">W toku'),
    );
  });

  it("renders line charts as an SVG plot with axes, points, and category labels", () => {
    const root: ViewNode = {
      id: "monthly-chart",
      type: "chart",
      props: { entity: "orders", kind: "line", group_by: "month", value_field: "amount", aggregate: "sum" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: () => [
            { id: 1, month: "Sty", amount: 10 },
            { id: 2, month: "Lut", amount: 20 },
          ] },
          entities: [],
        }}
      />,
    );

    expect(html).toContain('data-chart-kind="line"');
    expect(html).toContain('class="bs-chart-svg bs-chart-line-svg"');
    expect(html).toContain('class="bs-chart-line"');
    expect(html).toContain('class="bs-chart-point"');
    expect(html).toContain("Sty");
    expect(html).toContain("Lut: 20");
  });

  it("renders area charts as a filled region down to the zero baseline", () => {
    const root: ViewNode = {
      id: "monthly-area-chart",
      type: "chart",
      props: { entity: "orders", kind: "area", group_by: "month", value_field: "amount", aggregate: "sum" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{ data: { list: () => [
          { id: 1, month: "Sty", amount: -10 },
          { id: 2, month: "Lut", amount: 20 },
        ] }, entities: [] }}
      />,
    );

    expect(html).toContain('data-chart-kind="area"');
    expect(html).toContain("bs-chart-area-fill");
    expect(html).toContain("bs-chart-line");
    expect(html).toContain("Sty");
    expect(html).toContain("Lut: 20");
  });

  it("renders a stacked chart with category rows, colored series and accessible values", () => {
    const root: ViewNode = {
      id: "sales-by-month-and-status",
      type: "chart",
      props: { entity: "orders", kind: "stacked", group_by: "month", series_field: "status", value_field: "amount", aggregate: "sum" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: { list: () => [
        { id: 1, month: "Sty", status: "Nowa", amount: 10 },
        { id: 2, month: "Sty", status: "Nowa", amount: 5 },
        { id: 3, month: "Sty", status: "Aktywna", amount: 8 },
      ] }, entities: [] }} />,
    );

    expect(html).toContain('data-chart-kind="stacked"');
    expect(html).toContain('class="bs-chart-stacked-track" role="img" aria-label="Sty: 2 skumulowanych serii"');
    expect(html).toContain('title="Nowa: 15"');
    expect(html).toContain('title="Aktywna: 8"');
    expect(html).toContain("Serie wykresu");
    expect(html).toContain("Sty — Nowa: 15");
  });

  it("renders a combo chart with bars and a line on separate axes and lists both metrics", () => {
    const root: ViewNode = {
      id: "revenue-and-count",
      type: "chart",
      props: { entity: "orders", kind: "combo", group_by: "month", value_field: "amount", aggregate: "sum", line_aggregate: "count" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: { list: () => [
        { id: 1, month: "Sty", amount: 100 },
        { id: 2, month: "Sty", amount: 50 },
        { id: 3, month: "Lut", amount: 30 },
      ] }, entities: [] }} />,
    );

    expect(html).toContain('data-chart-kind="combo"');
    expect(html.match(/class="bs-chart-combo-bar"/g)).toHaveLength(2);
    expect(html).toContain("bs-chart-combo-line");
    expect(html.match(/bs-chart-combo-point/g)).toHaveLength(2);
    expect(html).toContain("(oś lewa)");
    expect(html).toContain("(oś prawa)");
    expect(html).toContain('aria-label="Dane wykresu kombinowany"');
    expect(html).toContain("<li>Sty: Suma: amount 150; Liczba rekordów 2</li>");
    expect(html).toContain("<li>Lut: Suma: amount 30; Liczba rekordów 1</li>");
  });

  it("merges bar and line groups by key, keeping groups present in only one metric", () => {
    expect(comboRows(
      [{ key: "A", value: 1 }, { key: "B", value: 2 }],
      [{ key: "B", value: 5 }, { key: "C", value: 7 }],
    )).toEqual([
      { key: "A", bar: { key: "A", value: 1 } },
      { key: "B", bar: { key: "B", value: 2 }, line: { key: "B", value: 5 } },
      { key: "C", line: { key: "C", value: 7 } },
    ]);
  });

  it("renders funnel groups by descending value and reports share of the largest group", () => {
    const root: ViewNode = {
      id: "sales-funnel",
      type: "chart",
      props: { entity: "orders", kind: "funnel", group_by: "status", value_field: "amount", aggregate: "sum" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: { list: () => [
        { id: 1, status: "Zakwalifikowany", amount: 40 },
        { id: 2, status: "Wygrany", amount: 20 },
        { id: 3, status: "Nowy", amount: 100 },
      ] }, entities: [] }} />,
    );

    expect(html).toContain('data-chart-kind="funnel"');
    expect(html.indexOf("Nowy")).toBeLessThan(html.indexOf("Zakwalifikowany"));
    expect(html.indexOf("Zakwalifikowany")).toBeLessThan(html.indexOf("Wygrany"));
    expect(html).toContain("100 · 100% największej grupy");
    expect(html).toContain("40 · 40% największej grupy");
    expect(html).toContain("20 · 20% największej grupy");
    expect(html).toContain('style="width:40%"');
    expect(html).toContain("a nie współczynnik konwersji");
  });

  it("orders tied funnel groups by Polish collation and numeric keys like the Runtime query", () => {
    const root: ViewNode = {
      id: "tied-funnel",
      type: "chart",
      props: { entity: "orders", kind: "funnel", group_by: "status", aggregate: "count" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: { list: () => [
        { id: 1, status: "Zamknięty" },
        { id: 2, status: "Ćwiczenie" },
        { id: 3, status: "10" },
        { id: 4, status: "9" },
      ] }, entities: [] }} />,
    );

    const order = ["9", "10", "Ćwiczenie", "Zamknięty"].map((key) => html.indexOf(`title="${key}"`));
    expect(order.every((position) => position >= 0)).toBe(true);
    expect([...order].sort((left, right) => left - right)).toEqual(order);
  });

  it("explains why funnel charts cannot display negative values", () => {
    const root: ViewNode = {
      id: "negative-funnel",
      type: "chart",
      props: { entity: "orders", kind: "funnel", group_by: "status", value_field: "amount", aggregate: "sum" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: { list: () => [
        { id: 1, status: "Zwrot", amount: -5 },
      ] }, entities: [] }} />,
    );

    expect(html).toContain("Wykres lejkowy wymaga wartości nieujemnych");
    expect(html).not.toContain("bs-chart-funnel-stage");
  });

  it("formats chart labels with the configured currency", () => {
    const root: ViewNode = {
      id: "revenue-chart",
      type: "chart",
      props: {
        entity: "orders",
        group_by: "month",
        value_field: "amount",
        aggregate: "sum",
        number_format: "currency",
        currency_code: "EUR",
      },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{ data: { list: () => [{ id: 1, month: "Sty", amount: 12345.6 }] }, entities: [], mode: "builder" }}
      />,
    );

    expect(html).toContain("12\u00a0345,60\u00a0EUR");
  });

  it("renders a table from a declared workflow collection rather than querying the entity", () => {
    const root: ViewNode = {
      id: "workflow-table",
      type: "table",
      props: {
        entity: "customers",
        columns: ["name", "amount"],
        data_source: "workflow_output",
        workflow_id: "list_customers",
        workflow_output: "customers",
        page_size: 10,
      },
      children: [],
    };
    const entity: Entity = {
      name: "customers",
      label: "Klienci",
      fields: [
        { name: "name", label: "Nazwa", type: "text" },
        { name: "amount", label: "Kwota", type: "decimal" },
      ],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: new SampleDataSource([entity]),
          entities: [entity],
          workflows: [{
            id: "list_customers",
            name: "Lista klientów",
            trigger: { event: "manual" },
            steps: [{ type: "query_records", entity: "customers", variable: "customers" }],
            outputs: [{ name: "customers", label: "Klienci", value_type: "records", entity: "customers", fields: ["name", "amount"] }],
          }],
          workflowOutputs: {
            list_customers: {
              customers: {
                records: [
                  { id: 21, name: "Acme", amount: 125.5 },
                  { id: 22, name: "Northwind", amount: 300 },
                ],
                truncated: true,
              },
            },
          },
          mode: "runtime",
        }}
      />,
    );

    expect(html).toContain("Acme");
    expect(html).toContain("Northwind");
    expect(html).toContain("Wyniki ograniczono do 100 rekordów lub limitu odpowiedzi.");
    expect(html).not.toContain("Nazwa 1");
  });

  it("shows a clear empty state until a workflow collection is returned", () => {
    const root: ViewNode = {
      id: "workflow-chart",
      type: "chart",
      props: {
        entity: "customers",
        group_by: "status",
        value_field: "amount",
        aggregate: "sum",
        data_source: "workflow_output",
        workflow_id: "list_customers",
        workflow_output: "customers",
      },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{ data: new SampleDataSource([]), entities: [], mode: "runtime" }}
      />,
    );
    expect(html).toContain("Dane pojawią się po ręcznym uruchomieniu workflow.");
  });

  it("aggregates a chart from the workflow collection bound in the Builder", () => {
    const root: ViewNode = {
      id: "workflow-chart",
      type: "chart",
      props: {
        entity: "customers",
        group_by: "status",
        value_field: "amount",
        aggregate: "sum",
        data_source: "workflow_output",
        workflow_id: "list_customers",
        workflow_output: "customers",
      },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: new SampleDataSource([]),
          entities: [],
          workflowOutputs: {
            list_customers: {
              customers: {
                records: [
                  { id: 1, status: "Aktywny", amount: 25 },
                  { id: 2, status: "Aktywny", amount: 15 },
                  { id: 3, status: "Nowy", amount: 10 },
                ],
                truncated: false,
              },
            },
          },
          mode: "runtime",
        }}
      />,
    );

    expect(html).toContain('<span class="bs-chart-key" title="Aktywny">Aktywny</span>');
    expect(html).toContain('<span class="bs-chart-value">40</span>');
    expect(html).toContain('<span class="bs-chart-key" title="Nowy">Nowy</span>');
  });

  it("does not stringify a collection into a text component", () => {
    const root: ViewNode = {
      id: "record-output-text",
      type: "text",
      props: { content_source: "workflow_output", workflow_id: "list", workflow_output: "records" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: new SampleDataSource([]),
          entities: [],
          workflowOutputs: { list: { records: { records: [{ id: 1, title: "A" }], truncated: false } } },
        }}
      />,
    );
    expect(html).toContain("—");
    expect(html).not.toContain("[object Object]");
  });

  it("renders pie charts with proportional slices and a value legend", () => {
    const root: ViewNode = {
      id: "status-chart",
      type: "chart",
      props: { entity: "orders", kind: "pie", group_by: "status", value_field: "amount", aggregate: "sum" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: () => [
            { id: 1, status: "open", amount: 30 },
            { id: 2, status: "closed", amount: 70 },
          ] },
          entities: [],
        }}
      />,
    );

    expect(html).toContain('data-chart-kind="pie"');
    expect(html).toContain('class="bs-chart-svg bs-chart-pie-svg"');
    expect(html.match(/class="bs-chart-pie-slice"/g)).toHaveLength(2);
    expect(html).toContain("open");
    expect(html).toContain("closed");
    expect(html).toContain('<span class="bs-chart-value">70</span>');
  });

  it("renders donut charts with a total and value legend", () => {
    const root: ViewNode = {
      id: "status-donut-chart",
      type: "chart",
      props: { entity: "orders", kind: "donut", group_by: "status", value_field: "amount", aggregate: "sum" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{ data: { list: () => [
          { id: 1, status: "open", amount: 30 },
          { id: 2, status: "closed", amount: 70 },
        ] }, entities: [] }}
      />,
    );

    expect(html).toContain('data-chart-kind="donut"');
    expect(html).toContain("bs-chart-donut-svg");
    expect(html).toContain('class="bs-chart-donut-total" x="120" y="116" text-anchor="middle">100</text>');
    expect(html.match(/class="bs-chart-pie-slice"/g)).toHaveLength(2);
    expect(html).toContain("Dane wykresu pierścieniowy");
    expect(html).toContain("open");
    expect(html).toContain("closed");
  });

  it("explains why pie charts cannot display negative values", () => {
    const root: ViewNode = {
      id: "profit-chart",
      type: "chart",
      props: { entity: "orders", kind: "pie", group_by: "status", value_field: "amount", aggregate: "sum" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: () => [
            { id: 1, status: "profit", amount: 10 },
            { id: 2, status: "loss", amount: -4 },
          ] },
          entities: [],
        }}
      />,
    );

    expect(html).toContain("Wykres kołowy wymaga wartości nieujemnych");
    expect(html).not.toContain("bs-chart-pie-slice");
  });

  it("explains why donut charts cannot display negative values", () => {
    const root: ViewNode = {
      id: "profit-donut-chart",
      type: "chart",
      props: { entity: "orders", kind: "donut", group_by: "status", value_field: "amount", aggregate: "sum" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{ data: { list: () => [
          { id: 1, status: "profit", amount: 10 },
          { id: 2, status: "loss", amount: -4 },
        ] }, entities: [] }}
      />,
    );

    expect(html).toContain("Wykres pierścieniowy wymaga wartości nieujemnych");
    expect(html).not.toContain("bs-chart-pie-slice");
  });

  it("renders grouped progress against the configured target and caps the visual fill", () => {
    const root: ViewNode = {
      id: "goal-progress-chart",
      type: "chart",
      props: { entity: "orders", kind: "progress", group_by: "status", value_field: "amount", aggregate: "sum", target_value: 100 },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{ data: { list: () => [
          { id: 1, status: "open", amount: 40 },
          { id: 2, status: "done", amount: 150 },
        ] }, entities: [] }}
      />,
    );

    expect(html).toContain('data-chart-kind="progress"');
    expect(html.match(/role="progressbar"/g)).toHaveLength(2);
    expect(html).toContain('aria-valuenow="40"');
    expect(html).toContain('aria-valuenow="100"');
    expect(html).toContain("150%");
    expect(html).toContain('style="width:40%"');
    expect(html).toContain('style="width:100%"');
    expect(html).toContain("40 / 100");
  });

  it("explains why progress charts cannot display negative values", () => {
    const root: ViewNode = {
      id: "negative-progress-chart",
      type: "chart",
      props: { entity: "orders", kind: "progress", group_by: "status", value_field: "amount", aggregate: "sum", target_value: 100 },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{ data: { list: () => [
          { id: 1, status: "loss", amount: -5 },
        ] }, entities: [] }}
      />,
    );

    expect(html).toContain("Wykres postępu wymaga wartości nieujemnych");
    expect(html).not.toContain("role=\"progressbar\"");
  });

  it("renders negative bars from the shared zero baseline", () => {
    const root: ViewNode = {
      id: "balance-chart",
      type: "chart",
      props: { entity: "accounts", kind: "bar", group_by: "name", value_field: "balance", aggregate: "sum" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: () => [
            { id: 1, name: "Plus", balance: 12 },
            { id: 2, name: "Minus", balance: -4 },
          ] },
          entities: [],
        }}
      />,
    );

    expect(html).toContain('class="bs-chart-track"');
    expect(html).toContain('style="left:25%"');
    expect(html).toContain('style="left:25%;width:75%"');
  });

  it("uses compatible workflow outputs as initial form values", () => {
    const root: ViewNode = {
      id: "client-form",
      type: "form",
      props: {
        entity: "client",
        fields: ["name", "amount", "active", "started"],
        workflow_defaults: {
          name: { workflow_id: "defaults", output: "name" },
          amount: { workflow_id: "defaults", output: "amount" },
          active: { workflow_id: "defaults", output: "active" },
          started: { workflow_id: "defaults", output: "started" },
        },
      },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: new SampleDataSource([]),
          entities: [{
            name: "client",
            label: "Klient",
            fields: [
              { name: "name", label: "Nazwa", type: "text" },
              { name: "amount", label: "Kwota", type: "decimal" },
              { name: "active", label: "Aktywny", type: "boolean" },
              { name: "started", label: "Data rozpoczęcia", type: "date" },
            ],
          }],
          mode: "runtime",
          workflowOutputs: { defaults: { name: "Nowy klient", amount: 125.5, active: true, started: "2024-02-29" } },
        }}
      />,
    );

    expect(html).toContain('name="name" type="text" value="Nowy klient"');
    expect(html).toContain('name="amount" type="number" step="any" value="125.5"');
    expect(html).toContain('name="active" type="checkbox" checked=""');
    expect(html).toContain('name="started" type="date" value="2024-02-29"');
  });

  it("snaps Canvas dimensions to the configured grid and respects limits", () => {
    expect(snapCanvasDimension(38, 5, 10, 100, true)).toBe(40);
    expect(snapCanvasDimension(107, 8, 0, 2000, true)).toBe(104);
    expect(snapCanvasDimension(108, 8, 0, 2000, true)).toBe(112);
    expect(snapCanvasDimension(106, 5, 10, 100, false)).toBe(100);
    expect(snapCanvasDimension(3, 5, 10, 100, true)).toBe(10);
  });

  it("uses the same bounded Grid and sizing properties for the Runtime renderer", () => {
    const root: ViewNode = {
      id: "root",
      type: "page",
      props: { title: "Pulpit", width_percent: 90, layout: "grid", columns: 3, gap: 20, padding: 18 },
      children: [{ id: "content", type: "container", props: { layout: "flex", direction: "row" }, children: [] }],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([]), entities: [] }} />,
    );
    expect(html).toContain("--bs-width-base:90%");
    expect(html).toContain("--bs-display-base:grid");
    expect(html).toContain("--bs-columns-base:3");
    expect(html).toContain("--bs-gap-base:20px");
    expect(html).toContain("--bs-padding-base:18px");
  });

  it("renders bounded tablet/mobile overrides from the shared Blueprint", () => {
    const root: ViewNode = {
      id: "root",
      type: "container",
      props: { layout: "grid", columns: 3, width_percent: 100 },
      responsive: {
        tablet: { layout: "grid", columns: 2, gap: 12, width_percent: 100 },
        mobile: { layout: "grid", columns: 1, gap: 8, padding: 10, width_percent: 100 },
      },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([]), entities: [] }} />,
    );
    expect(html).toContain("--bs-columns-base:3");
    expect(html).toContain("--bs-columns-tablet:2");
    expect(html).toContain("--bs-columns-mobile:1");
    expect(html).toContain("--bs-gap-mobile:8px");
    expect(html).toContain("--bs-width-base:100%");
    expect(html).toContain("--bs-width-tablet:100%");
    expect(html).toContain("--bs-width-mobile:100%");
  });

  it("disables Runtime buttons without an action and explains how to configure them", () => {
    const root: ViewNode = { id: "save", type: "button", props: { text: "Zapisz" }, children: [] };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([]), entities: [], mode: "runtime", onAction: async () => undefined }} />,
    );
    expect(html).toContain('<button type="button" disabled="">Zapisz</button>');
    expect(html).toContain('role="status"');
    expect(html).toContain("Przypisz do przycisku aktywny workflow ręczny w Builderze.");
  });

  it("keeps Runtime buttons enabled when a manual workflow action is configured", () => {
    const root: ViewNode = {
      id: "save",
      type: "button",
      props: { text: "Zapisz", action: "run_workflow", workflow_id: "save-record" },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([]), entities: [], mode: "runtime", onAction: async () => undefined }} />,
    );
    expect(html).toContain('<button type="button">Zapisz</button>');
    expect(html).not.toContain("Przypisz do przycisku aktywny workflow ręczny w Builderze.");
  });

  it("renders relation fields as choices with readable record labels", () => {
    const root: ViewNode = {
      id: "root",
      type: "page",
      props: { title: "Zlecenie" },
      children: [{
        id: "form",
        type: "form",
        props: { entity: "zlecenie", fields: ["klient_id"] },
        children: [],
      }],
    };
    const entities = [
      {
        name: "klient",
        label: "Klient",
        display_field: "nazwa",
        fields: [{ name: "nazwa", label: "Nazwa", type: "text" as const }],
      },
      {
        name: "zlecenie",
        label: "Zlecenie",
        fields: [{ name: "klient_id", label: "Klient", type: "relation" as const, target: "klient" }],
      },
    ];
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: (entity) => entity === "klient" ? [{ id: 42, nazwa: "Acme" }] : [] },
          entities,
          mode: "runtime",
          onSubmit: () => undefined,
        }}
      />,
    );
    expect(html).toContain('<option value="42">Acme</option>');
    expect(html).not.toContain('type="number"');
  });

  it("renders an accessible, server-backed relation search with a loading state", () => {
    const root: ViewNode = {
      id: "root",
      type: "form",
      props: { entity: "zlecenie", fields: ["klient_id"] },
      children: [],
    };
    const entities = [
      { name: "klient", label: "Klient", display_field: "nazwa", fields: [{ name: "nazwa", label: "Nazwa", type: "text" as const }] },
      { name: "zlecenie", label: "Zlecenie", fields: [{ name: "klient_id", label: "Klient", type: "relation" as const, target: "klient" }] },
    ];
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: {
            list: () => [],
            queryPage: async () => ({ records: [], total: 0 }),
          },
          entities,
          mode: "runtime",
          onSubmit: () => undefined,
        }}
      />,
    );
    expect(html).toContain('type="search"');
    expect(html).toContain('aria-label="Szukaj w polu Klient"');
    expect(html).toContain('aria-label="Klient"');
    expect(html).toContain("Wczytywanie rekordów…");
  });

  it("shows the visible range and total row count for a table", () => {
    const root: ViewNode = {
      id: "root",
      type: "table",
      props: { entity: "klient", columns: ["name"] },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: () => [{ id: 1, name: "A" }, { id: 2, name: "B" }, { id: 3, name: "C" }] },
          entities: [{ name: "klient", label: "Klient", fields: [{ name: "name", label: "Nazwa", type: "text" }] }],
        }}
      />,
    );
    expect(html).toContain('role="status"');
    expect(html).toContain("1–3 z 3 rekordów");
  });

  it("renders an interactive relation filter and displays related labels in table rows", () => {
    const root: ViewNode = {
      id: "table-zadania",
      type: "table",
      props: { entity: "zadanie", columns: ["klient_id"], filter_field: "klient_id", filter_interactive: true },
      children: [],
    };
    const entities = [
      { name: "klient", label: "Klient", display_field: "nazwa", fields: [{ name: "nazwa", label: "Nazwa", type: "text" as const }] },
      { name: "zadanie", label: "Zadanie", fields: [{ name: "klient_id", label: "Klient", type: "relation" as const, target: "klient" }] },
    ];
    const data = {
      list: (entity: string) => entity === "zadanie"
        ? [{ id: 8, klient_id: 42 }]
        : entity === "klient" ? [{ id: 42, nazwa: "Acme" }] : [],
      queryPage: async () => ({ records: [], total: 0 }),
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: data.list },
          entities,
          mode: "builder",
        }}
      />,
    );
    const runtimeHtml = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data, entities, mode: "runtime" }} />,
    );

    expect(html).toContain("Filtruj po: Klient");
    expect(html).toContain("Wszystkie rekordy");
    expect(html).toContain('<option value="42">Acme</option>');
    expect(html).toContain('<td>Acme</td>');
    expect(runtimeHtml).toContain('aria-label="Szukaj w polu Klient"');
  });

  it("does not render a broad activity list when a required relation filter has no selection", () => {
    const root: ViewNode = {
      id: "contact-activity",
      type: "table",
      props: {
        entity: "activity",
        columns: ["subject", "contact_id"],
        filter_field: "contact_id",
        filter_interactive: true,
        filter_required: true,
      },
      children: [],
    };
    const entities = [
      { name: "contact", label: "Kontakt", display_field: "name", fields: [{ name: "name", label: "Nazwa", type: "text" as const }] },
      { name: "activity", label: "Aktywność", fields: [
        { name: "subject", label: "Temat", type: "text" as const },
        { name: "contact_id", label: "Kontakt", type: "relation" as const, target: "contact" },
      ] },
    ];
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: {
            list: (entity) => entity === "activity" ? [{ id: 1, subject: "Nie może być widoczne bez wyboru", contact_id: 42 }] : [],
          },
          entities,
          mode: "runtime",
        }}
      />,
    );

    expect(html).toContain("Wybierz kontakt, aby zobaczyć wyniki.");
    expect(html).not.toContain("Nie może być widoczne bez wyboru");
    expect(html).toContain("Wybierz rekord");
  });

  it("shows per-record update and delete actions only in the Runtime", () => {
    const root: ViewNode = {
      id: "root",
      type: "table",
      props: { entity: "klient", columns: ["name"] },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView
        root={root}
        ctx={{
          data: { list: () => [{ id: 17, name: "Acme" }] },
          entities: [{ name: "klient", label: "Klient", fields: [{ name: "name", label: "Nazwa", type: "text" }] }],
          mode: "runtime",
          onUpdate: () => undefined,
          onDelete: () => undefined,
        }}
      />,
    );
    expect(html).toContain("Akcje");
    expect(html).toContain('aria-label="Edytuj rekord 17"');
    expect(html).toContain('aria-label="Usuń rekord 17"');
  });

  it("shows an explicit empty result count", () => {
    const root: ViewNode = {
      id: "root",
      type: "table",
      props: { entity: "klient", columns: ["name"] },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: { list: () => [] }, entities: [] }} />,
    );
    expect(html).toContain("0 rekordów");
  });

  it("keeps layout values within renderer safety bounds", () => {
    const root: ViewNode = {
      id: "root",
      type: "container",
      props: { layout: "grid", columns: 99, gap: -5, padding: 500, width_percent: 500, min_height: -3 },
      children: [],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([]), entities: [] }} />,
    );
    expect(html).toContain("--bs-width-base:100%");
    expect(html).toContain("--bs-height-base:0px");
    expect(html).toContain("--bs-columns-base:12");
    expect(html).toContain("--bs-gap-base:0px");
    expect(html).toContain("--bs-padding-base:64px");
  });

  it("preserves legacy Blueprint layout when no new layout properties are present", () => {
    const root: ViewNode = {
      id: "root",
      type: "page",
      props: { title: "Stary widok" },
      children: [{ id: "card", type: "card", props: { title: "Karta" }, children: [] }],
    };
    const html = renderToStaticMarkup(
      <RenderView root={root} ctx={{ data: new SampleDataSource([]), entities: [] }} />,
    );
    expect(html).not.toContain("display:");
    expect(html).not.toContain("padding:");
    expect(html).toContain("Stary widok");
  });
});

describe("record write controls follow the active role", () => {
  const customer: Entity = {
    name: "customer",
    label: "Klient",
    fields: [{ name: "name", label: "Nazwa", type: "text", required: true }],
  };
  const form: ViewNode = { id: "customer-form", type: "form", props: { entity: "customer", fields: ["name"] }, children: [] };
  const table: ViewNode = { id: "customer-table", type: "table", props: { entity: "customer", columns: ["name"] }, children: [] };
  const render = (root: ViewNode, allowed: readonly string[] | undefined) => renderToStaticMarkup(
    <RenderView
      root={root}
      ctx={{
        data: new SampleDataSource([customer]),
        entities: [customer],
        mode: "runtime",
        onSubmit: () => undefined,
        onUpdate: () => undefined,
        onDelete: () => undefined,
        onHistory: async () => ({ entries: [], total: 0 }),
        ...(allowed ? { canWriteRecords: (_entity: string, action: string) => allowed.includes(action) } : {}),
      }}
    />,
  );

  it("replaces the submit button with an explanation when the role cannot create records", () => {
    const html = render(form, ["update", "delete"]);
    expect(html).not.toContain('type="submit"');
    expect(html).toContain('role="status"');
    expect(html).toContain("Bieżąca rola nie może dodawać rekordów: Klient.");
    expect(html).toMatch(/<input[^>]*disabled=""/);
  });

  it("hides edit and delete per action and keeps record history", () => {
    const readOnly = render(table, []);
    expect(readOnly).not.toContain("Edytuj rekord 1");
    expect(readOnly).not.toContain("Usuń rekord 1");
    expect(readOnly).toContain('aria-label="Historia rekordu 1"');

    const editOnly = render(table, ["update"]);
    expect(editOnly).toContain('aria-label="Edytuj rekord 1"');
    expect(editOnly).not.toContain("Usuń rekord 1");
  });

  it("keeps every control when no role information is available", () => {
    expect(render(form, undefined)).toContain('type="submit"');
    const html = render(table, undefined);
    expect(html).toContain('aria-label="Edytuj rekord 1"');
    expect(html).toContain('aria-label="Usuń rekord 1"');
  });
});

describe("snapshotExportCallbacks", () => {
  const csv = () => undefined;
  const xlsx = async () => undefined;
  const pdf = async () => undefined;
  const ctx = (canExport?: (entity: string) => boolean) => ({
    canExportGroupedReport: canExport,
    onExportReportScheduleRun: csv,
    onExportReportScheduleRunXlsx: xlsx,
    onExportReportScheduleRunPdf: pdf,
  });

  it("offers CSV, XLSX and PDF snapshot downloads only to a role that may export the report entity", () => {
    expect(snapshotExportCallbacks(ctx((entity) => entity === "sale"), "sale"))
      .toEqual({ onExportRun: csv, onExportRunXlsx: xlsx, onExportRunPdf: pdf });
    expect(snapshotExportCallbacks(ctx((entity) => entity === "sale"), "task")).toEqual({});
    expect(snapshotExportCallbacks(ctx(() => false), "sale")).toEqual({});
  });

  it("hides snapshot downloads when the export permission is unknown or the report has no entity", () => {
    expect(snapshotExportCallbacks(ctx(), "sale")).toEqual({});
    expect(snapshotExportCallbacks(ctx(() => true), "")).toEqual({});
  });
});
