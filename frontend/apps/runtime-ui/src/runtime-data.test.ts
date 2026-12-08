import { describe, expect, it } from "vitest";

import { RuntimeDataSource } from "./runtime-data";

describe("RuntimeDataSource.queryPage", () => {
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
