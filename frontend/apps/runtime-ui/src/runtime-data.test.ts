import { afterEach, describe, expect, it, vi } from "vitest";

import { RuntimeDataSource } from "./runtime-data";

describe("RuntimeDataSource.queryPage", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("calls the browser fetch without binding it to the data source", async () => {
    // Browsers reject window.fetch invoked with another `this` ("Illegal invocation").
    vi.stubGlobal("fetch", function (this: unknown) {
      if (this !== undefined && this !== globalThis) throw new TypeError("Illegal invocation");
      return Promise.resolve(new Response("[]", {
        status: 200,
        headers: { "Content-Type": "application/json", "X-Total-Count": "0" },
      }));
    });
    const source = new RuntimeDataSource({}, () => ({}));

    await expect(source.queryPage("customer", { columns: [], search: "", limit: 10, offset: 0 }))
      .resolves.toMatchObject({ total: 0 });
  });

  it("sends bounded table options and reads the permission-scoped total", async () => {
    let requestedUrl = "";
    let requestedHeaders: HeadersInit | undefined;
    const fetcher: typeof fetch = async (input, init) => {
      requestedUrl = String(input);
      requestedHeaders = init?.headers;
      return new Response(JSON.stringify([{ id: 21, name: "Żuraw" }]), {
        status: 200,
        headers: { "Content-Type": "application/json", "X-Total-Count": "31" },
      });
    };
    const source = new RuntimeDataSource({}, () => ({ "X-Preview-Role": "owner" }), fetcher);

    const result = await source.queryPage("customer", {
      columns: ["name", "status", "name"],
      search: " Żuraw ",
      filterField: "status",
      filterOperator: "equals",
      filterValue: " aktywny ",
      sortField: "name",
      sortOrder: "desc",
      limit: 10,
      offset: 20,
    });

    const url = new URL(requestedUrl, "http://localhost");
    expect(url.pathname).toBe("/api/runtime/customer");
    expect(url.searchParams.get("limit")).toBe("10");
    expect(url.searchParams.get("offset")).toBe("20");
    expect(url.searchParams.get("search")).toBe("Żuraw");
    expect(url.searchParams.getAll("search_field")).toEqual(["name", "status"]);
    expect(url.searchParams.get("filter_field")).toBe("status");
    expect(url.searchParams.get("filter_operator")).toBe("equals");
    expect(url.searchParams.get("filter_value")).toBe("aktywny");
    expect(url.searchParams.get("sort_field")).toBe("name");
    expect(url.searchParams.get("sort_order")).toBe("desc");
    expect(requestedHeaders).toEqual({ "X-Preview-Role": "owner" });
    expect(result).toEqual({ records: [{ id: 21, name: "Żuraw" }], total: 31 });
  });

  it("sends page-wide date bounds as typed query filters", async () => {
    let requestedUrl = "";
    const fetcher: typeof fetch = async (input) => {
      requestedUrl = String(input);
      return new Response("[]", { status: 200, headers: { "X-Total-Count": "0" } });
    };
    const source = new RuntimeDataSource({}, () => ({}), fetcher);

    await source.queryPage("customer", {
      columns: ["name"],
      search: "",
      limit: 25,
      offset: 0,
      analyticsFilters: [
        { field: "created_on", operator: "gte", value: "2026-03-01" },
        { field: "created_on", operator: "lte", value: "2026-03-31" },
      ],
    });

    const url = new URL(requestedUrl, "http://localhost");
    expect(url.searchParams.getAll("filter")).toEqual([
      JSON.stringify({ field: "created_on", operator: "gte", value: "2026-03-01" }),
      JSON.stringify({ field: "created_on", operator: "lte", value: "2026-03-31" }),
    ]);
  });

  it("uses the returned page length if an older Runtime omits the total header", async () => {
    const fetcher: typeof fetch = async () => new Response(JSON.stringify([{ id: 1 }]), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
    const source = new RuntimeDataSource({}, () => ({}), fetcher);

    await expect(source.queryPage("customer", {
      columns: ["name"], search: "", limit: 25, offset: 0,
    })).resolves.toEqual({ records: [{ id: 1 }], total: 1 });
  });
});

describe("RuntimeDataSource.resolveRecords", () => {
  it("sends bounded unique IDs with the active role and abort signal", async () => {
    let requestedUrl = "";
    let requestedHeaders: HeadersInit | undefined;
    let requestedSignal: AbortSignal | null | undefined;
    const fetcher: typeof fetch = async (input, init) => {
      requestedUrl = String(input);
      requestedHeaders = init?.headers;
      requestedSignal = init?.signal;
      return new Response(JSON.stringify([{ id: 2, name: "Acme" }]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    };
    const source = new RuntimeDataSource({}, () => ({ "X-Preview-Role": "owner" }), fetcher);
    const controller = new AbortController();
    const ids = [2, "2", 0, -1, "invalid", Number.MAX_SAFE_INTEGER + 1, ...Array.from({ length: 205 }, (_, i) => i + 10)];

    await expect(source.resolveRecords("customer", ids, controller.signal)).resolves.toEqual([
      { id: 2, name: "Acme" },
    ]);

    const url = new URL(requestedUrl, "http://localhost");
    const requestedIds = url.searchParams.getAll("record_id");
    expect(url.pathname).toBe("/api/runtime/customer");
    expect(requestedIds).toHaveLength(200);
    expect(requestedIds[0]).toBe("2");
    expect(new Set(requestedIds).size).toBe(200);
    expect(url.searchParams.get("limit")).toBe("200");
    expect(url.searchParams.get("offset")).toBe("0");
    expect(requestedHeaders).toEqual({ "X-Preview-Role": "owner" });
    expect(requestedSignal).toBe(controller.signal);
  });
});

describe("RuntimeDataSource.queryAggregate", () => {
  it("requests bounded server aggregation with the active role and abort signal", async () => {
    let requestedUrl = "";
    let requestedHeaders: HeadersInit | undefined;
    let requestedSignal: AbortSignal | null | undefined;
    const fetcher: typeof fetch = async (input, init) => {
      requestedUrl = String(input);
      requestedHeaders = init?.headers;
      requestedSignal = init?.signal;
      return new Response(JSON.stringify({
        entity: "task",
        aggregate: "sum",
        value_field: "amount",
        group_by: "status",
        series_field: "channel",
        value: null,
        groups: [{ key: "open", series_key: "retail", value: "30.5000" }],
        truncated: false,
        total: "30.5000",
      }), { status: 200, headers: { "Content-Type": "application/json" } });
    };
    const source = new RuntimeDataSource({}, () => ({ "X-Preview-Role": "owner" }), fetcher);
    const controller = new AbortController();

    await expect(source.queryAggregate("task", {
      aggregate: "sum",
      valueField: "amount",
      groupBy: "status",
      seriesField: "channel",
      sortBy: "value",
      sortDirection: "desc",
      includeTotal: true,
      limit: 50,
      filters: [
        { field: "status", operator: "equals", value: "open" },
        { field: "amount", operator: "gte", value: "15.00" },
      ],
    }, controller.signal)).resolves.toEqual({
      value: null,
      groups: [{ key: "open", series_key: "retail", value: "30.5000" }],
      truncated: false,
      total: "30.5000",
    });

    const url = new URL(requestedUrl, "http://localhost");
    expect(url.pathname).toBe("/api/runtime/analytics/task");
    expect(url.searchParams.get("aggregate")).toBe("sum");
    expect(url.searchParams.get("value_field")).toBe("amount");
    expect(url.searchParams.get("group_by")).toBe("status");
    expect(url.searchParams.get("series_field")).toBe("channel");
    expect(url.searchParams.get("sort_by")).toBe("value");
    expect(url.searchParams.get("sort_direction")).toBe("desc");
    expect(url.searchParams.get("include_total")).toBe("true");
    expect(url.searchParams.get("limit")).toBe("50");
    expect(url.searchParams.getAll("filter")).toEqual([
      JSON.stringify({ field: "status", operator: "equals", value: "open" }),
      JSON.stringify({ field: "amount", operator: "gte", value: "15.00" }),
    ]);
    expect(requestedHeaders).toEqual({ "X-Preview-Role": "owner" });
    expect(requestedSignal).toBe(controller.signal);
  });

  it("rejects malformed or non-finite aggregate results", async () => {
    const fetcher: typeof fetch = async () => new Response(JSON.stringify({
      value: "Infinity", groups: [{ key: "open", value: 1 }], truncated: false,
    }), { status: 200, headers: { "Content-Type": "application/json" } });
    const source = new RuntimeDataSource({}, () => ({}), fetcher);

    await expect(source.queryAggregate("task", { aggregate: "count" }))
      .rejects.toThrow("nieprawidłowy wynik agregacji");
  });

  it("rejects an invalid grand total in the aggregate response", async () => {
    const fetcher: typeof fetch = async () => new Response(JSON.stringify({
      value: null,
      groups: [{ key: "open", value: 1 }],
      truncated: false,
      total: "NaN",
    }), { status: 200, headers: { "Content-Type": "application/json" } });
    const source = new RuntimeDataSource({}, () => ({}), fetcher);

    await expect(source.queryAggregate("task", { aggregate: "count", groupBy: "status", includeTotal: true }))
      .rejects.toThrow("nieprawidłowy wynik agregacji");
  });

  it("exports the same bounded, filtered aggregate with the active role", async () => {
    let requestedUrl = "";
    let requestedHeaders: HeadersInit | undefined;
    let requestedSignal: AbortSignal | null | undefined;
    const fetcher: typeof fetch = async (input, init) => {
      requestedUrl = String(input);
      requestedHeaders = init?.headers;
      requestedSignal = init?.signal;
      return new Response(new Blob(["xlsx-bytes"]), {
        status: 200,
        headers: {
          "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        },
      });
    };
    const source = new RuntimeDataSource({}, () => ({ "X-Preview-Role": "owner" }), fetcher);
    const controller = new AbortController();
    const query = {
      aggregate: "sum" as const,
      valueField: "amount",
      groupBy: "status",
      seriesField: "department",
      sortBy: "value" as const,
      sortDirection: "asc" as const,
      includeTotal: true,
      limit: 100,
      filters: [
        { field: "status", operator: "equals" as const, value: "open" },
        { field: "amount", operator: "gte" as const, value: "15.00" },
      ],
    };

    const result = await source.exportAggregateXlsx("task", query, controller.signal);
    await expect(result.text()).resolves.toBe("xlsx-bytes");

    const url = new URL(requestedUrl, "http://localhost");
    expect(url.pathname).toBe("/api/runtime/analytics/task/export");
    expect(url.searchParams.get("aggregate")).toBe("sum");
    expect(url.searchParams.get("value_field")).toBe("amount");
    expect(url.searchParams.get("group_by")).toBe("status");
    expect(url.searchParams.get("series_field")).toBe("department");
    expect(url.searchParams.get("sort_by")).toBe("value");
    expect(url.searchParams.get("sort_direction")).toBe("asc");
    expect(url.searchParams.get("include_total")).toBe("true");
    expect(url.searchParams.get("limit")).toBe("100");
    expect(url.searchParams.getAll("filter")).toEqual([
      JSON.stringify({ field: "status", operator: "equals", value: "open" }),
      JSON.stringify({ field: "amount", operator: "gte", value: "15.00" }),
    ]);
    expect(requestedHeaders).toEqual({ "X-Preview-Role": "owner" });
    expect(requestedSignal).toBe(controller.signal);
  });

  it("rejects a successful response that is not an XLSX file", async () => {
    const fetcher: typeof fetch = async () => new Response("not a workbook", {
      status: 200,
      headers: { "Content-Type": "text/html" },
    });
    const source = new RuntimeDataSource({}, () => ({}), fetcher);

    await expect(source.exportAggregateXlsx("task", { aggregate: "count", groupBy: "status" }))
      .rejects.toThrow("nieprawidłowy plik XLSX");
  });
});

describe("RuntimeDataSource.exportAggregatePdf", () => {
  it("requests the same grouped report query as a PDF and rejects other content", async () => {
    let requestedUrl = "";
    const fetcher: typeof fetch = async (input) => {
      requestedUrl = String(input);
      return new Response(new Blob(["%PDF-1.4"]), { status: 200, headers: { "Content-Type": "application/pdf" } });
    };
    const source = new RuntimeDataSource({}, () => ({ "X-Preview-Role": "owner" }), fetcher);
    const result = await source.exportAggregatePdf("task", {
      aggregate: "sum",
      valueField: "amount",
      groupBy: "due",
      groupInterval: "quarter",
      sortBy: "value",
      sortDirection: "desc",
    });
    await expect(result.text()).resolves.toBe("%PDF-1.4");
    const url = new URL(requestedUrl, "http://localhost");
    expect(url.pathname).toBe("/api/runtime/analytics/task/export");
    expect(url.searchParams.get("format")).toBe("pdf");
    expect(url.searchParams.get("group_by")).toBe("due");
    expect(url.searchParams.get("group_interval")).toBe("quarter");
    expect(url.searchParams.get("sort_by")).toBe("value");
    expect(url.searchParams.get("sort_direction")).toBe("desc");

    const htmlSource = new RuntimeDataSource({}, () => ({}), async () => new Response("<html>", {
      status: 200,
      headers: { "Content-Type": "text/html" },
    }));
    await expect(htmlSource.exportAggregatePdf("task", { aggregate: "count", groupBy: "status" }))
      .rejects.toThrow("nieprawidłowy plik PDF");
  });

  it("keeps the XLSX export URL without a format parameter", async () => {
    let requestedUrl = "";
    const source = new RuntimeDataSource({}, () => ({}), async (input) => {
      requestedUrl = String(input);
      return new Response("x", {
        status: 200,
        headers: { "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" },
      });
    });
    await source.exportAggregateXlsx("task", { aggregate: "count", groupBy: "status" });
    expect(new URL(requestedUrl, "http://localhost").searchParams.has("format")).toBe(false);
  });
});

describe("RuntimeDataSource.queryComparison", () => {
  it("requests the typed period comparison with configured filters and role headers", async () => {
    let requestedUrl = "";
    let requestedHeaders: HeadersInit | undefined;
    let requestedSignal: AbortSignal | null | undefined;
    const fetcher: typeof fetch = async (input, init) => {
      requestedUrl = String(input);
      requestedHeaders = init?.headers;
      requestedSignal = init?.signal;
      return new Response(JSON.stringify({ current: "12345678901234.5000", previous: "100.0000", change: "12345678901134.5000", change_percent: "12345678901134.50" }), { status: 200 });
    };
    const source = new RuntimeDataSource({}, () => ({ "X-Preview-Role": "owner" }), fetcher);
    const controller = new AbortController();

    await expect(source.queryComparison("order", {
      aggregate: "sum",
      valueField: "amount",
      dateField: "created_at",
      windowDays: 14,
      timezone: "Europe/Warsaw",
      filters: [{ field: "status", operator: "equals", value: "open" }],
    }, controller.signal)).resolves.toEqual({
      current: "12345678901234.5000",
      previous: "100.0000",
      change: "12345678901134.5000",
      change_percent: "12345678901134.50",
    });

    const url = new URL(requestedUrl, "http://localhost");
    expect(url.pathname).toBe("/api/runtime/analytics/order/comparison");
    expect(url.searchParams.get("aggregate")).toBe("sum");
    expect(url.searchParams.get("value_field")).toBe("amount");
    expect(url.searchParams.get("date_field")).toBe("created_at");
    expect(url.searchParams.get("window_days")).toBe("14");
    expect(url.searchParams.get("timezone")).toBe("Europe/Warsaw");
    expect(url.searchParams.getAll("filter")).toEqual([
      JSON.stringify({ field: "status", operator: "equals", value: "open" }),
    ]);
    expect(requestedHeaders).toEqual({ "X-Preview-Role": "owner" });
    expect(requestedSignal).toBe(controller.signal);
  });

  it("rejects malformed or non-finite comparison values", async () => {
    const fetcher: typeof fetch = async () => new Response(JSON.stringify({
      current: "Infinity", previous: "0", change: "Infinity", change_percent: null,
    }), { status: 200 });
    const source = new RuntimeDataSource({}, () => ({}), fetcher);
    await expect(source.queryComparison("order", {
      aggregate: "count", dateField: "created_at", windowDays: 30, timezone: "UTC",
    })).rejects.toThrow("nieprawidłowy wynik porównania");
  });
});

describe("RuntimeDataSource.history", () => {
  it("requests an encoded record history with active credentials and returns its total", async () => {
    let requestedUrl = "";
    let requestedHeaders: HeadersInit | undefined;
    let requestedSignal: AbortSignal | null | undefined;
    const entries = [{
      id: 8,
      event: "updated",
      actor_user_id: "u-1",
      actor_role: "sales",
      occurred_at: "2026-12-09T10:00:00Z",
      changed_fields: ["name"],
      before_values: { name: "Stara" },
      after_values: { name: "Nowa" },
      snapshot_complete: true,
    }];
    const fetcher: typeof fetch = async (input, init) => {
      requestedUrl = String(input);
      requestedHeaders = init?.headers;
      requestedSignal = init?.signal;
      return new Response(JSON.stringify(entries), {
        status: 200,
        headers: { "Content-Type": "application/json", "X-Total-Count": "25" },
      });
    };
    const source = new RuntimeDataSource({}, () => ({ Authorization: "Bearer token" }), fetcher);
    const controller = new AbortController();

    await expect(source.history("crm_company", 42, 20, 20, controller.signal)).resolves.toEqual({
      entries,
      total: 25,
    });

    const url = new URL(requestedUrl, "http://localhost");
    expect(url.pathname).toBe("/api/runtime/crm_company/42/history");
    expect(url.searchParams.get("limit")).toBe("20");
    expect(url.searchParams.get("offset")).toBe("20");
    expect(requestedHeaders).toEqual({ Authorization: "Bearer token" });
    expect(requestedSignal).toBe(controller.signal);
  });
});

describe("RuntimeDataSource.queryFormula", () => {
  it("requests the typed formula with enum operands, scale and filters", async () => {
    let requestedUrl = "";
    const fetcher: typeof fetch = async (input) => {
      requestedUrl = String(input);
      return new Response(JSON.stringify({
        value: "62.50", undefined_reason: null, operator: "divide", scale: 2,
        left: { aggregate: "sum", value_field: "amount", value: "125.0000" },
        right: { aggregate: "count", value_field: null, value: 2 },
      }), { status: 200 });
    };
    const source = new RuntimeDataSource({}, () => ({ "X-Preview-Role": "owner" }), fetcher);

    await expect(source.queryFormula("order", {
      operator: "divide",
      left: { aggregate: "sum", field: "amount" },
      right: { aggregate: "count", field: "ignored" },
      scale: 2,
      filters: [{ field: "status", operator: "equals", value: "open" }],
    })).resolves.toEqual({ value: "62.50", undefinedReason: null });

    const url = new URL(requestedUrl, "http://localhost");
    expect(url.pathname).toBe("/api/runtime/analytics/order/formula");
    expect(url.searchParams.get("operator")).toBe("divide");
    expect(url.searchParams.get("left_aggregate")).toBe("sum");
    expect(url.searchParams.get("left_field")).toBe("amount");
    expect(url.searchParams.get("right_aggregate")).toBe("count");
    expect(url.searchParams.has("right_field")).toBe(false);
    expect(url.searchParams.get("scale")).toBe("2");
    expect(url.searchParams.getAll("filter")).toEqual([
      JSON.stringify({ field: "status", operator: "equals", value: "open" }),
    ]);
  });

  it("passes through a division by zero and rejects malformed values", async () => {
    const respond = (body: unknown) => new RuntimeDataSource({}, () => ({}), async () => new Response(JSON.stringify(body), { status: 200 }));
    const query = { operator: "divide" as const, left: { aggregate: "count" as const }, right: { aggregate: "count" as const }, scale: 2 };
    await expect(respond({ value: null, undefined_reason: "division_by_zero" }).queryFormula("order", query))
      .resolves.toEqual({ value: null, undefinedReason: "division_by_zero" });
    await expect(respond({ value: "Infinity", undefined_reason: null }).queryFormula("order", query))
      .rejects.toThrow("Runtime zwrócił nieprawidłowy wynik metryki wyliczanej.");
    await expect(respond({ value: 12.5, undefined_reason: null }).queryFormula("order", query))
      .rejects.toThrow("Runtime zwrócił nieprawidłowy wynik metryki wyliczanej.");
  });
});

describe("RuntimeDataSource.queryAggregate date interval", () => {
  it("sends group_interval only for month, quarter or year buckets", async () => {
    const urls: URL[] = [];
    const fetcher: typeof fetch = async (input) => {
      urls.push(new URL(String(input), "http://localhost"));
      return new Response(JSON.stringify({ value: null, groups: [{ key: "2026-Q1", value: 3 }], truncated: false }), { status: 200 });
    };
    const source = new RuntimeDataSource({}, () => ({}), fetcher);
    await source.queryAggregate("invoice", { aggregate: "count", groupBy: "issued", groupInterval: "quarter" });
    await source.queryAggregate("invoice", { aggregate: "count", groupBy: "issued", groupInterval: "day" });
    expect(urls[0]?.searchParams.get("group_interval")).toBe("quarter");
    expect(urls[1]?.searchParams.has("group_interval")).toBe(false);
  });
});
