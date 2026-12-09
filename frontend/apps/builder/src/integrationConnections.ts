export type ConnectionEnvironment = "test" | "production";

export interface IntegrationConnection {
  id: string;
  project_id: string;
  integration_id: string;
  integration_version: string;
  manifest_status: "current" | "changed_or_missing";
  environment: ConnectionEnvironment;
  name: string;
  enabled: boolean;
  created_at: string;
  updated_at: string;
  rotated_at: string;
  last_test_at: string | null;
  last_test_status: "never" | "succeeded" | "failed";
  test_available: boolean;
}

export interface ConnectionAuditEvent {
  connection_id: string | null;
  project_id: string;
  action: string;
  created_at: string;
  details: Record<string, string>;
  actor_user_id: null;
}

export interface ConnectionTestResult {
  success: boolean;
  message: string;
  tested_at: string;
}

async function request<T>(path: string, accessKey: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      "X-Studio-Connections-Key": accessKey,
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof result.detail === "string" ? result.detail : "Operacja połączenia nie powiodła się.");
  }
  return result as T;
}

export async function listConnections(
  projectId: string,
  accessKey: string,
  environment?: ConnectionEnvironment,
): Promise<IntegrationConnection[]> {
  const query = new URLSearchParams({ project_id: projectId });
  if (environment) query.set("environment", environment);
  const result = await request<{ connections: IntegrationConnection[] }>(
    `/api/connections?${query.toString()}`,
    accessKey,
  );
  return result.connections;
}

export async function createConnection(
  input: {
    project_id: string;
    integration_id: string;
    integration_version: string;
    environment: ConnectionEnvironment;
    name: string;
    credentials: Record<string, string>;
  },
  accessKey: string,
): Promise<IntegrationConnection> {
  const result = await request<{ connection: IntegrationConnection }>("/api/connections", accessKey, {
    method: "POST",
    body: JSON.stringify(input),
  });
  return result.connection;
}

export async function rotateConnectionCredentials(
  connectionId: string,
  credentials: Record<string, string>,
  accessKey: string,
): Promise<IntegrationConnection> {
  const result = await request<{ connection: IntegrationConnection }>(
    `/api/connections/${encodeURIComponent(connectionId)}/credentials`,
    accessKey,
    { method: "PUT", body: JSON.stringify({ credentials }) },
  );
  return result.connection;
}

export async function setConnectionEnabled(
  connectionId: string,
  enabled: boolean,
  accessKey: string,
): Promise<IntegrationConnection> {
  const result = await request<{ connection: IntegrationConnection }>(
    `/api/connections/${encodeURIComponent(connectionId)}/${enabled ? "enable" : "disable"}`,
    accessKey,
    { method: "POST" },
  );
  return result.connection;
}

export function deleteConnection(connectionId: string, accessKey: string): Promise<void> {
  return request<void>(`/api/connections/${encodeURIComponent(connectionId)}`, accessKey, { method: "DELETE" });
}

export function testConnection(connectionId: string, accessKey: string): Promise<ConnectionTestResult> {
  return request(`/api/connections/${encodeURIComponent(connectionId)}/test`, accessKey, { method: "POST" });
}

export async function listConnectionAudit(projectId: string, accessKey: string): Promise<ConnectionAuditEvent[]> {
  const result = await request<{ events: ConnectionAuditEvent[] }>(
    `/api/connections/audit?project_id=${encodeURIComponent(projectId)}&limit=50`,
    accessKey,
  );
  return result.events;
}
