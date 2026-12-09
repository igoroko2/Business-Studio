export interface IntegrationField {
  id: string;
  label: string;
  type: "text" | "number" | "boolean" | "date" | "array";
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
  preview_only?: boolean;
  email?: {
    recipient_field: string;
    subject_field: string;
    text_body_field: string;
    accepted_output: string;
    message_id_output: string;
    delivery_mode_output: string;
  } | null;
  rest?: {
    method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
    path: string;
    query_fields: Record<string, string>;
    body_fields: Record<string, string>;
    response_fields: Record<string, string>;
    pagination?: {
      cursor_parameter: string;
      next_cursor_pointer: string;
      items_pointer: string;
      max_pages: number;
      initial_cursor: string | null;
    } | null;
  } | null;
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
  rest_auth?: {
    method: "none" | "api_key_header" | "bearer" | "basic";
    api_key_field: string | null;
    username_field: string | null;
    password_field: string | null;
    header_name: string | null;
  } | null;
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
