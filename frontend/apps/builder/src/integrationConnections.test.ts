import { afterEach, describe, expect, it, vi } from "vitest";

import { createConnection, listConnections } from "./integrationConnections";

describe("integration connection API", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("sends the in-memory access key in the request header and returns metadata only", async () => {
    const secret = "provider-secret-never-returned";
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      connection: {
        id: "connection-1",
        project_id: "project-1",
        integration_id: "example.mail",
        integration_version: "1.2.0",
        manifest_status: "current",
        environment: "test",
        name: "Poczta testowa",
        enabled: true,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
        rotated_at: "2026-01-01T00:00:00Z",
        last_test_at: null,
        last_test_status: "never",
        test_available: false,
      },
    }), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);

    const connection = await createConnection({
      project_id: "project-1",
      integration_id: "example.mail",
      integration_version: "1.2.0",
      environment: "test",
      name: "Poczta testowa",
      credentials: { api_key: secret },
    }, "memory-only-key");

    expect(fetchMock).toHaveBeenCalledOnce();
    const [path, init] = fetchMock.mock.calls[0]!;
    const request = init as RequestInit;
    expect(new Headers(request.headers).get("X-Studio-Connections-Key")).toBe("memory-only-key");
    expect(JSON.stringify(connection)).not.toContain(secret);
    expect(path).toBe("/api/connections");
  });

  it("scopes the listing query to the selected project", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ connections: [] }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await listConnections("project/a", "key");

    expect(fetchMock.mock.calls[0]![0]).toBe("/api/connections?project_id=project%2Fa");
  });
});
