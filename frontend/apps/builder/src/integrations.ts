export interface IntegrationField {
  id: string;
  label: string;
  type: "text" | "number" | "boolean" | "date";
  required: boolean;
  description: string;
}

export interface IntegrationAction {
  id: string;
  name: string;
  description: string;
  inputs: IntegrationField[];
  outputs: IntegrationField[];
  required_permissions: string[];
}

export interface IntegrationManifest {
  manifest_version: 1;
  id: string;
  version: string;
  manifest_sha256: string;
  name: string;
  description: string;
  category: string;
  type: "rest" | "email" | "calendar" | "storage" | "custom";
  status: "active" | "deprecated" | "disabled";
  documentation: string;
  compatibility: { min_version: string; max_version?: string | null };
  limits: { timeout_seconds: number; requests_per_minute: number };
  auth_methods: Array<"none" | "api_key" | "oauth2" | "basic">;
  credential_fields: Array<{ id: string; label: string; required: boolean }>;
  actions: IntegrationAction[];
  triggers: Array<{
    id: string;
    name: string;
    description: string;
    outputs: IntegrationField[];
  }>;
  required_permissions: string[];
}

export async function loadIntegrations(signal?: AbortSignal): Promise<IntegrationManifest[]> {
  const response = await fetch("/api/integrations", { signal });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof result.detail === "string" ? result.detail : "Nie udało się pobrać katalogu integracji.");
  }
  return Array.isArray(result.integrations) ? result.integrations as IntegrationManifest[] : [];
}

export function integrationExecutorKey(integration: string, version: string, action: string): string {
  return `${integration}@${version}:${action}`;
}
