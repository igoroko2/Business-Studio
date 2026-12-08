import type { Blueprint } from "@business-studio/renderer";

export interface ProjectSummary {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
  revision: number;
  archived_at: string | null;
}

export interface SavedProject {
  project: ProjectSummary;
  blueprint: Blueprint;
}

export class ProjectRequestError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly currentRevision?: number,
  ) {
    super(message);
    this.name = "ProjectRequestError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const body = payload as { detail?: unknown } | null;
    const detail = body?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : typeof detail === "object" && detail !== null && "message" in detail
          ? String((detail as { message: unknown }).message)
          : `Żądanie projektu nie powiodło się (${response.status}).`;
    const currentRevision =
      typeof detail === "object" && detail !== null && "current_revision" in detail
        ? Number((detail as { current_revision: unknown }).current_revision)
        : undefined;
    throw new ProjectRequestError(message, response.status, currentRevision);
  }
  return payload as T;
}

export async function listProjects(): Promise<ProjectSummary[]> {
  const result = await request<{ projects: ProjectSummary[] }>("/api/projects");
  return result.projects;
}

export function getProject(projectId: string): Promise<SavedProject> {
  return request<SavedProject>(`/api/projects/${encodeURIComponent(projectId)}`);
}

export function createProject(blueprint: Blueprint): Promise<SavedProject> {
  return request<SavedProject>("/api/projects", {
    method: "POST",
    body: JSON.stringify({ blueprint }),
  });
}
export function saveProject(
  projectId: string,
  blueprint: Blueprint,
  expectedRevision: number,
): Promise<SavedProject> {
  return request<SavedProject>(`/api/projects/${encodeURIComponent(projectId)}`, {
    method: "PUT",
    body: JSON.stringify({ blueprint, expected_revision: expectedRevision }),
  });
}
