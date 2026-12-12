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
  /** Published version restored by a rollback draft; null for legacy rollback rows. */
  source_version?: number | null;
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
  app_version?: string;
  has_backup?: boolean;
}

export interface ReleaseDeploymentStatus {
  app_id: string;
  /** Needed to request a license for this application installation. */
  installation_id: string;
  /** True when the Deployment Manager runs in test simulation (no Docker, no real Runtime). */
  simulated: boolean;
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
    ...(typeof row.app_version === "string" ? { app_version: row.app_version } : {}),
    ...(typeof row.has_backup === "boolean" ? { has_backup: row.has_backup } : {}),
  };
}

// The active deployment first, then the rest by their last change, newest first. The API
// orders by last change only, so a just-deactivated deployment can precede the new one.
export function orderDeployments(deployments: readonly ReleaseDeployment[]): ReleaseDeployment[] {
  return [...deployments].sort((left, right) => {
    if ((left.status === "active") !== (right.status === "active")) return left.status === "active" ? -1 : 1;
    return right.last_update.localeCompare(left.last_update);
  });
}

export async function getReleaseDeploymentStatus(appId: string, key: string): Promise<ReleaseDeploymentStatus> {
  // The Deployment Manager runs a short live health check of the active deployment here.
  const status = await request<{
    app_id?: unknown;
    installation_id?: unknown;
    simulated?: unknown;
    active_deployment?: unknown;
    deployments?: unknown;
  }>(
    `/api/deployment/apps/${encodeURIComponent(appId)}`,
    key,
  );
  return {
    app_id: text(status.app_id) || appId,
    installation_id: text(status.installation_id),
    simulated: status.simulated === true,
    active_deployment: toReleaseDeployment(status.active_deployment),
    deployments: orderDeployments((Array.isArray(status.deployments) ? status.deployments : [])
      .map(toReleaseDeployment)
      .filter((item): item is ReleaseDeployment => item !== null)),
  };
}

/** Runs the Deployment Manager health check of the active deployment and stores the result. */
export async function checkReleaseHealth(appId: string, key: string): Promise<ReleaseDeployment | null> {
  const result = await request<unknown>(
    `/api/deployment/apps/${encodeURIComponent(appId)}/health-check`,
    key,
    { method: "POST" },
  );
  return toReleaseDeployment(result);
}

/**
 * Parses the license document pasted by the operator. Empty input means "use the license
 * already stored for this application"; anything else must be a JSON object.
 */
export function parseLicenseInput(value: string): Record<string, unknown> | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    throw new Error("Licencja musi być poprawnym dokumentem JSON.");
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("Licencja musi być obiektem JSON.");
  }
  return parsed as Record<string, unknown>;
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

export async function deployReleaseVersion(
  appId: string,
  version: number,
  key: string,
  license: Record<string, unknown> | null = null,
): Promise<ReleaseDeploymentResult> {
  const result = await request<unknown>(
    `/api/deployment/apps/${encodeURIComponent(appId)}/deployments?version=${encodeURIComponent(String(version))}`,
    key,
    { method: "POST", body: JSON.stringify(license ? { license } : {}) },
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
