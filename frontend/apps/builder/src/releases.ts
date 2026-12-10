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

// Deployment view used by the Builder. The Deployment Manager currently returns whole
// registry rows, including server file paths (compose/env/backup); only the fields below
// are kept, so those paths never enter UI state.
export interface ReleaseDeployment {
  deployment_id: string;
  version: number;
  status: string;
  health: string;
  license_state: string;
  url: string;
  last_update: string;
  health_checked_at?: string | null;
}

export interface ReleaseDeploymentStatus {
  app_id: string;
  active_deployment: ReleaseDeployment | null;
  deployments: ReleaseDeployment[];
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

export function toReleaseDeployment(value: unknown): ReleaseDeployment | null {
  if (typeof value !== "object" || value === null) return null;
  const row = value as Record<string, unknown>;
  const version = Number(row.version);
  if (!text(row.deployment_id) || !Number.isInteger(version)) return null;
  return {
    deployment_id: text(row.deployment_id),
    version,
    status: text(row.status),
    health: text(row.health),
    license_state: text(row.license_state),
    url: text(row.url),
    last_update: text(row.last_update),
    ...(row.health_checked_at === undefined ? {} : { health_checked_at: typeof row.health_checked_at === "string" ? row.health_checked_at : null }),
  };
}

export async function getReleaseDeploymentStatus(appId: string, key: string): Promise<ReleaseDeploymentStatus> {
  // The Deployment Manager runs a short live health check of the active deployment here.
  const status = await request<{ app_id?: unknown; active_deployment?: unknown; deployments?: unknown }>(
    `/api/deployment/apps/${encodeURIComponent(appId)}`,
    key,
  );
  return {
    app_id: text(status.app_id) || appId,
    active_deployment: toReleaseDeployment(status.active_deployment),
    deployments: (Array.isArray(status.deployments) ? status.deployments : [])
      .map(toReleaseDeployment)
      .filter((item): item is ReleaseDeployment => item !== null),
  };
}

export interface ReleaseDeploymentResult {
  deployment: ReleaseDeployment | null;
  /** The new Runtime works but the previous one did not stop. */
  stopWarning: string | null;
  /**
   * Roles for which the deployment issued one-time Runtime sign-in links. Only the role
   * names are kept: the links carry tokens, and showing or storing them belongs to the
   * account and token work reserved for SEC-02.
   */
  credentialRoles: string[];
}

function toDeploymentResult(value: unknown): ReleaseDeploymentResult {
  const row = typeof value === "object" && value !== null ? value as Record<string, unknown> : {};
  const logins = typeof row.login_urls === "object" && row.login_urls !== null ? row.login_urls : {};
  return {
    deployment: toReleaseDeployment(value),
    stopWarning: typeof row.previous_runtime_stop_warning === "string" ? row.previous_runtime_stop_warning : null,
    credentialRoles: Object.keys(logins).sort(),
  };
}

export async function deployReleaseVersion(appId: string, version: number, key: string): Promise<ReleaseDeploymentResult> {
  const result = await request<unknown>(
    `/api/deployment/apps/${encodeURIComponent(appId)}/deployments?version=${encodeURIComponent(String(version))}`,
    key,
    { method: "POST", body: JSON.stringify({}) },
  );
  return toDeploymentResult(result);
}

export async function rollbackReleaseDeployment(appId: string, version: number, key: string): Promise<ReleaseDeploymentResult> {
  const result = await request<unknown>(
    `/api/deployment/apps/${encodeURIComponent(appId)}/deployment-rollback/${encodeURIComponent(String(version))}`,
    key,
    { method: "POST" },
  );
  return toDeploymentResult(result);
}
