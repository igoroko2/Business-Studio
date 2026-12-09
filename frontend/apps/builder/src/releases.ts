import type { Blueprint } from "@business-studio/renderer";

export interface ProjectRelease {
  app_id: string;
  name: string;
  created_at: string;
  source_project_id: string;
}

export interface ReleaseVersion {
  app_id: string;
  version: number;
  blueprint_version: number;
  app_version: string;
  status: "draft" | "published";
  change_type: string;
  change_note: string;
  component_versions: Array<{ type: string; version: number; count: number }>;
  sha256: string;
  created_at: string;
  published_at: string | null;
}

export class ReleaseRequestError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "ReleaseRequestError";
  }
}

async function request<T>(path: string, key: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      "X-Deployment-Key": key,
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
    const message = typeof body?.detail === "string"
      ? body.detail
      : `Żądanie dotyczące wydania nie powiodło się (${response.status}).`;
    throw new ReleaseRequestError(message, response.status);
  }
  if (payload === null) {
    throw new Error(
      "Serwer nie zwrócił odpowiedzi API. Sprawdź, czy Deployment Manager jest włączony w konfiguracji Studio.",
    );
  }
  return payload as T;
}

export function getProjectRelease(projectId: string, key: string): Promise<ProjectRelease> {
  return request(
    `/api/deployment/projects/${encodeURIComponent(projectId)}/app`,
    key,
  );
}

export function createProjectRelease(
  projectId: string,
  blueprint: Blueprint,
  changeNote: string,
  key: string,
): Promise<{ app_id: string; installation_id: string; version: ReleaseVersion }> {
  return request("/api/deployment/apps", key, {
    method: "POST",
    body: JSON.stringify({ project_id: projectId, blueprint, change_note: changeNote }),
  });
}

export function listReleaseVersions(appId: string, key: string): Promise<ReleaseVersion[]> {
  return request(`/api/deployment/apps/${encodeURIComponent(appId)}/versions`, key);
}

export function createReleaseVersion(
  appId: string,
  blueprint: Blueprint,
  changeNote: string,
  key: string,
): Promise<ReleaseVersion> {
  return request(`/api/deployment/apps/${encodeURIComponent(appId)}/versions`, key, {
    method: "POST",
    body: JSON.stringify({ blueprint, change_note: changeNote }),
  });
}

export function publishReleaseVersion(
  appId: string,
  version: number,
  key: string,
): Promise<ReleaseVersion> {
  return request(
    `/api/deployment/apps/${encodeURIComponent(appId)}/versions/${version}/publish`,
    key,
    { method: "POST" },
  );
}
