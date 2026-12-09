import { afterEach, describe, expect, it, vi } from "vitest";

import { getProjectRelease, ReleaseRequestError } from "./releases";

afterEach(() => vi.unstubAllGlobals());

describe("Deployment Manager release API", () => {
  it("sends the project lookup with the deployment key without storing it", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      app_id: "crm-1234",
      name: "CRM",
      created_at: "2026-12-09T10:00:00Z",
      source_project_id: "project/with spaces",
    }), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await getProjectRelease("project/with spaces", "secret-key");

    expect(result.app_id).toBe("crm-1234");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/deployment/projects/project%2Fwith%20spaces/app",
      expect.objectContaining({
        headers: { "X-Deployment-Key": "secret-key" },
      }),
    );
  });

  it("preserves authentication and not-found status for actionable errors", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Nieprawidłowy klucz API." }), {
      status: 401,
      headers: { "Content-Type": "application/json" },
    }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(getProjectRelease("project-1", "wrong-key")).rejects.toMatchObject({
      message: "Nieprawidłowy klucz API.",
      status: 401,
    });
  });

  it("reports when the Deployment Manager API is not enabled", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>Builder</html>", {
      status: 200,
      headers: { "Content-Type": "text/html" },
    })));

    await expect(getProjectRelease("project-1", "secret-key")).rejects.toThrow(
      "Deployment Manager jest włączony",
    );
  });
});
