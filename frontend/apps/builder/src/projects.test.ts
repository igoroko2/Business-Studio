import { emptyBlueprint } from "@business-studio/renderer";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  createProject,
  listProjectRevisions,
  listProjects,
  ProjectRequestError,
  restoreProjectRevision,
  saveProject,
  type ProjectSummary,
} from "./projects";

const fetchMock = vi.fn<typeof fetch>();

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

describe("Builder project API", () => {
  it("lists projects from the Studio API", async () => {
    const project: ProjectSummary = {
      id: "project-1",
      name: "CRM",
      created_at: "2026-12-08T10:00:00Z",
      updated_at: "2026-12-08T10:00:00Z",
      revision: 1,
      archived_at: null,
    };
    fetchMock.mockResolvedValueOnce(jsonResponse({ projects: [project] }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(listProjects()).resolves.toEqual([project]);
    expect(fetchMock).toHaveBeenCalledWith("/api/projects", expect.objectContaining({}));
  });

  it("creates projects with the supplied Blueprint", async () => {
    const blueprint = emptyBlueprint("CRM testowy");
    fetchMock.mockResolvedValueOnce(jsonResponse({ project: {}, blueprint }, 201));
    vi.stubGlobal("fetch", fetchMock);

    await createProject(blueprint);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/projects",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ blueprint }),
      }),
    );
  });

  it("sends the revision used for optimistic conflict checks", async () => {
    const blueprint = emptyBlueprint("CRM testowy");
    fetchMock.mockResolvedValueOnce(jsonResponse({ project: {}, blueprint }));
    vi.stubGlobal("fetch", fetchMock);

    await saveProject("project/1", blueprint, 7);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/projects/project%2F1",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({ blueprint, expected_revision: 7 }),
      }),
    );
  });

  it("surfaces the server revision on a conflict", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        { detail: { message: "Projekt zmienił się", current_revision: 9 } },
        409,
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(saveProject("project-1", emptyBlueprint(), 4)).rejects.toMatchObject({
      name: "ProjectRequestError",
      status: 409,
      currentRevision: 9,
    } satisfies Partial<ProjectRequestError>);
  });

  it("loads a bounded revision page from the project API", async () => {
    const page = { revisions: [{
      revision: 3,
      sha256: "abc123",
      change_note: "Autozapis",
      created_at: "2026-12-08T10:00:00Z",
    }], has_more: true };
    fetchMock.mockResolvedValueOnce(jsonResponse(page));
    vi.stubGlobal("fetch", fetchMock);

    await expect(listProjectRevisions("project/1", 25, 4)).resolves.toEqual(page);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/projects/project%2F1/revisions?limit=25&before_revision=4",
      expect.any(Object),
    );
  });

  it("restores a revision with the current revision for optimistic concurrency", async () => {
    const blueprint = emptyBlueprint("CRM testowy");
    fetchMock.mockResolvedValueOnce(jsonResponse({ project: {}, blueprint }));
    vi.stubGlobal("fetch", fetchMock);

    await restoreProjectRevision("project/1", 2, 8);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/projects/project%2F1/restore",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ revision: 2, expected_revision: 8 }) }),
    );
  });
});
