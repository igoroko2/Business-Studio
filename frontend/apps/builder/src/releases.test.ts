import { afterEach, describe, expect, it, vi } from "vitest";

import {
  deployReleaseVersion,
  getProjectRelease,
  getReleaseDeploymentStatus,
  orderDeployments,
  parseLicenseInput,
  ReleaseRequestError,
  rollbackReleaseDeployment,
} from "./releases";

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

describe("Deployment Manager deployment API", () => {
  const row = {
    deployment_id: "dep-2",
    app_id: "crm-1234",
    version: 2,
    status: "active",
    health: "healthy",
    license_state: "active",
    url: "http://127.0.0.1:18080",
    bind_host: "127.0.0.1",
    port: 18080,
    compose_path: "/srv/studio/apps/crm-1234/compose.yml",
    env_path: "/srv/studio/apps/crm-1234/.env",
    backup_path: "/srv/studio/apps/crm-1234/backups/b.age",
    project_name: "bs-crm",
    service_name: "runtime",
    activation_marker: "marker",
    last_update: "2026-12-10T19:00:00Z",
  };

  function json(body: unknown, status = 200) {
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  }

  it("keeps only public deployment fields, never server paths", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ app_id: "crm-1234", active_deployment: row, deployments: [row, { bad: true }] })));

    const status = await getReleaseDeploymentStatus("crm-1234", "key");

    expect(status.active_deployment).toEqual({
      deployment_id: "dep-2",
      version: 2,
      status: "active",
      health: "healthy",
      license_state: "active",
      url: "http://127.0.0.1:18080",
      last_update: "2026-12-10T19:00:00Z",
    });
    expect(status.deployments).toHaveLength(1);
    expect(JSON.stringify(status)).not.toMatch(/compose|\.env|backups|marker/);
  });

  it("deploys a version with the key and keeps only role names of one-time sign-in links", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({
      ...row,
      previous_runtime_stop_warning: null,
      login_urls: { viewer: "http://127.0.0.1:18080/#runtime_token=secret-b", admin: "http://127.0.0.1:18080/#runtime_token=secret-a" },
      credentials_returned_once: true,
    }, 201));
    vi.stubGlobal("fetch", fetchMock);

    const result = await deployReleaseVersion("crm 1234", 2, "key");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/deployment/apps/crm%201234/deployments?version=2",
      expect.objectContaining({ method: "POST", body: "{}", headers: { "X-Deployment-Key": "key", "Content-Type": "application/json" } }),
    );
    expect(result.credentialRoles).toEqual(["admin", "viewer"]);
    expect(JSON.stringify(result)).not.toContain("runtime_token");
    expect(result.deployment?.health).toBe("healthy");
  });

  it("rolls back through deployment-rollback and reports a stop warning", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ ...row, previous_runtime_stop_warning: "Rollback działa, ale poprzedni Runtime nie zatrzymał się." }, 201));
    vi.stubGlobal("fetch", fetchMock);

    const result = await rollbackReleaseDeployment("crm-1234", 1, "key");

    expect(fetchMock).toHaveBeenCalledWith("/api/deployment/apps/crm-1234/deployment-rollback/1", expect.objectContaining({ method: "POST" }));
    expect(result.stopWarning).toContain("nie zatrzymał się");
    expect(result.credentialRoles).toEqual([]);
  });

  it("surfaces a failed deployment as an actionable error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ detail: "Studio nie ma skonfigurowanego magazynu zaufanych kluczy licencji." }, 409)));

    await expect(deployReleaseVersion("crm-1234", 2, "key")).rejects.toMatchObject({
      message: "Studio nie ma skonfigurowanego magazynu zaufanych kluczy licencji.",
      status: 409,
    });
  });
});

describe("deployment helpers for the simulated API", () => {
  it("puts the active deployment first, then newest changes", () => {
    const base = { version: 1, health: "healthy", license_state: "active", url: "" };
    const ordered = orderDeployments([
      { ...base, deployment_id: "old", status: "inactive", last_update: "2026-12-10T10:00:00Z" },
      { ...base, deployment_id: "deactivated", status: "inactive", last_update: "2026-12-10T12:00:00Z" },
      { ...base, deployment_id: "new", status: "active", last_update: "2026-12-10T11:59:59Z" },
    ]);
    expect(ordered.map((item) => item.deployment_id)).toEqual(["new", "deactivated", "old"]);
  });

  it("parses a pasted license and rejects anything but a JSON object", () => {
    expect(parseLicenseInput("  ")).toBeNull();
    expect(parseLicenseInput('{"payload":{},"signature":"x"}')).toEqual({ payload: {}, signature: "x" });
    expect(() => parseLicenseInput("{nie json")).toThrow("poprawnym dokumentem JSON");
    expect(() => parseLicenseInput("[1]")).toThrow("obiektem JSON");
  });

  it("sends the pasted license with the deployment request", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ deployment_id: "d", version: 1, status: "active", simulated: true }), { status: 201, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    await deployReleaseVersion("crm", 1, "key", { payload: { app_id: "crm" }, signature: "s" });
    expect(fetchMock.mock.calls[0]![1]).toMatchObject({ body: '{"license":{"payload":{"app_id":"crm"},"signature":"s"}}' });
  });
});
