import type { Blueprint } from "@business-studio/renderer";
import type { ProjectSummary } from "./projects";

export interface ModuleManifest {
  manifest_version: 1;
  id: string;
  version: string;
  name: string;
  description: string;
  category: string;
  icon: string;
  compatibility: { min_version: string; max_version: string | null };
  dependencies: Array<{ id: string; version: string }>;
  configuration: Record<string, {
    type: "text" | "integer" | "decimal" | "boolean" | "enum" | "date";
    label: string;
    required: boolean;
    default: string | number | boolean | null;
    options: string[];
    min: number | null;
    max: number | null;
    max_length: number | null;
  }>;
  api_resources: Array<{ entity: string; actions: string[] }>;
  required_capabilities: string[];
  exports: {
    entities: Array<{ name: string }>;
    pages: Array<{ id: string }>;
    roles: Array<{ name: string }>;
    workflows: Array<{ id: string }>;
  };
}

export interface ModuleCatalogEntry {
  manifest: ModuleManifest;
  installable: boolean;
  unavailable_reason: string | null;
}

export interface ModuleCatalogResponse {
  runtime_version: string;
  modules: ModuleCatalogEntry[];
}

export interface ModuleInstallPlan {
  module_id: string;
  version: string;
  install_order: Array<{ id: string; version: string }>;
  changes_data: false;
}

export interface ModuleInstallResult {
  project: ProjectSummary;
  blueprint: Blueprint;
  installed: boolean;
  install_order: Array<{ id: string; version: string }>;
}

export interface ModuleUpgradeChanges {
  module_id: string;
  from_version: string;
  to_version: string;
  added: { entities: string[]; pages: string[]; roles: string[]; workflows: string[] };
  updated: {
    entities: Array<{ name: string; added_fields: string[] }>;
    pages: string[];
  };
  removed: { entities: string[]; pages: string[]; roles: string[]; workflows: string[] };
  preserved_customizations: {
    entities: Array<{
      name: string;
      custom_fields: string[];
      customized_field_labels: string[];
      customized_properties: string[];
      field_order_preserved: boolean;
    }>;
    pages: string[];
  };
  destructive_schema_changes: false;
  requires_confirmation: true;
}

export interface ModuleUpgradePlan {
  project_revision: number;
  upgrade: ModuleUpgradeChanges;
}

export interface ModuleUpgradeResult {
  project: ProjectSummary;
  blueprint: Blueprint;
  upgraded: true;
  upgrade: ModuleUpgradeChanges;
}

export interface ModuleConfigurationResult {
  project: ProjectSummary;
  blueprint: Blueprint;
  configured: boolean;
}

export interface ModuleActivationSummary {
  module_id: string;
  enabled: boolean;
  changed: boolean;
  contributions: { entities: string[]; pages: string[]; roles: string[]; workflows: string[] } | null;
  retained_entities: string[];
  data_preserved: true;
  requires_confirmation: boolean;
}

export interface ModuleActivationPlan {
  project_revision: number;
  activation: ModuleActivationSummary;
}

export interface ModuleActivationResult {
  project: ProjectSummary;
  blueprint: Blueprint;
  activation: ModuleActivationSummary;
}

export interface ModuleDetachSummary {
  module_id: string;
  version: string;
  changed: boolean;
  retained_contributions: { entities: string[]; pages: string[]; roles: string[]; workflows: string[] } | null;
  retained_entities: string[];
  ownership_known: boolean;
  data_preserved: true;
  requires_confirmation: true;
}

export interface ModuleDetachPlan {
  project_revision: number;
  detachment: ModuleDetachSummary;
}

export interface ModuleDetachResult {
  project: ProjectSummary;
  blueprint: Blueprint;
  detachment: ModuleDetachSummary;
}

export type ModuleInstallConfiguration = Record<
  string,
  Record<string, string | number | boolean | null>
>;

export async function fetchModuleCatalog(signal?: AbortSignal): Promise<ModuleCatalogResponse> {
  const response = await fetch("/api/modules", { signal });
  if (!response.ok) throw new Error(`Nie udało się pobrać katalogu modułów (${response.status}).`);
  return (await response.json()) as ModuleCatalogResponse;
}

export async function fetchModuleInstallPlan(
  moduleId: string,
  version: string,
  signal?: AbortSignal,
): Promise<ModuleInstallPlan> {
  const path = `/api/modules/${encodeURIComponent(moduleId)}/${encodeURIComponent(version)}/install-plan`;
  const response = await fetch(path, { signal });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : `Błąd ${response.status}.`;
    throw new Error(`Nie można przygotować planu modułu: ${detail}`);
  }
  return (await response.json()) as ModuleInstallPlan;
}

export async function installModule(
  projectId: string,
  moduleId: string,
  version: string,
  expectedRevision: number,
  configuration: ModuleInstallConfiguration,
): Promise<ModuleInstallResult> {
  const path = `/api/projects/${encodeURIComponent(projectId)}/modules/${encodeURIComponent(moduleId)}/install`;
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ version, expected_revision: expectedRevision, configuration }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string"
      ? body.detail
      : typeof body?.detail === "object" && body.detail !== null && "message" in body.detail
        ? String((body.detail as { message: unknown }).message)
        : `Błąd ${response.status}.`;
    throw new Error(`Nie udało się zainstalować modułu: ${detail}`);
  }
  return (await response.json()) as ModuleInstallResult;
}

export async function fetchModuleUpgradePlan(
  projectId: string,
  moduleId: string,
  targetVersion: string,
  signal?: AbortSignal,
): Promise<ModuleUpgradePlan> {
  const path = `/api/projects/${encodeURIComponent(projectId)}/modules/${encodeURIComponent(moduleId)}/upgrade-plan`;
  const response = await fetch(`${path}?target_version=${encodeURIComponent(targetVersion)}`, { signal });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : `Błąd ${response.status}.`;
    throw new Error(`Nie można przygotować aktualizacji modułu: ${detail}`);
  }
  return (await response.json()) as ModuleUpgradePlan;
}

export async function upgradeModule(
  projectId: string,
  moduleId: string,
  targetVersion: string,
  expectedRevision: number,
): Promise<ModuleUpgradeResult> {
  const path = `/api/projects/${encodeURIComponent(projectId)}/modules/${encodeURIComponent(moduleId)}/upgrade`;
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      target_version: targetVersion,
      expected_revision: expectedRevision,
      confirm_changes: true,
    }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string"
      ? body.detail
      : typeof body?.detail === "object" && body.detail !== null && "message" in body.detail
        ? String((body.detail as { message: unknown }).message)
        : `Błąd ${response.status}.`;
    throw new Error(`Nie udało się zaktualizować modułu: ${detail}`);
  }
  return (await response.json()) as ModuleUpgradeResult;
}

export async function configureModule(
  projectId: string,
  moduleId: string,
  expectedRevision: number,
  configuration: Record<string, string | number | boolean | null>,
): Promise<ModuleConfigurationResult> {
  const path = `/api/projects/${encodeURIComponent(projectId)}/modules/${encodeURIComponent(moduleId)}/configuration`;
  const response = await fetch(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ expected_revision: expectedRevision, configuration }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string"
      ? body.detail
      : typeof body?.detail === "object" && body.detail !== null && "message" in body.detail
        ? String((body.detail as { message: unknown }).message)
        : `Błąd ${response.status}.`;
    throw new Error(`Nie udało się zapisać konfiguracji modułu: ${detail}`);
  }
  return (await response.json()) as ModuleConfigurationResult;
}

export async function fetchModuleActivationPlan(
  projectId: string,
  moduleId: string,
  enabled: boolean,
  signal?: AbortSignal,
): Promise<ModuleActivationPlan> {
  const path = `/api/projects/${encodeURIComponent(projectId)}/modules/${encodeURIComponent(moduleId)}/activation-plan`;
  const response = await fetch(`${path}?enabled=${enabled}`, { signal });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : `Błąd ${response.status}.`;
    throw new Error(`Nie można przygotować zmiany modułu: ${detail}`);
  }
  return (await response.json()) as ModuleActivationPlan;
}

export async function setModuleActivation(
  projectId: string,
  moduleId: string,
  enabled: boolean,
  expectedRevision: number,
): Promise<ModuleActivationResult> {
  const path = `/api/projects/${encodeURIComponent(projectId)}/modules/${encodeURIComponent(moduleId)}/activation`;
  const response = await fetch(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      enabled,
      expected_revision: expectedRevision,
      confirm_changes: true,
    }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string"
      ? body.detail
      : typeof body?.detail === "object" && body.detail !== null && "message" in body.detail
        ? String((body.detail as { message: unknown }).message)
        : `Błąd ${response.status}.`;
    throw new Error(`Nie udało się zmienić stanu modułu: ${detail}`);
  }
  return (await response.json()) as ModuleActivationResult;
}

export async function fetchModuleDetachPlan(
  projectId: string,
  moduleId: string,
  signal?: AbortSignal,
): Promise<ModuleDetachPlan> {
  const path = `/api/projects/${encodeURIComponent(projectId)}/modules/${encodeURIComponent(moduleId)}/detach-plan`;
  const response = await fetch(path, { signal });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : `Błąd ${response.status}.`;
    throw new Error(`Nie można przygotować odłączenia modułu: ${detail}`);
  }
  return (await response.json()) as ModuleDetachPlan;
}

export async function detachModule(
  projectId: string,
  moduleId: string,
  expectedRevision: number,
): Promise<ModuleDetachResult> {
  const path = `/api/projects/${encodeURIComponent(projectId)}/modules/${encodeURIComponent(moduleId)}/detach`;
  const response = await fetch(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ expected_revision: expectedRevision, confirm_changes: true }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string"
      ? body.detail
      : typeof body?.detail === "object" && body.detail !== null && "message" in body.detail
        ? String((body.detail as { message: unknown }).message)
        : `Błąd ${response.status}.`;
    throw new Error(`Nie udało się odłączyć modułu: ${detail}`);
  }
  return (await response.json()) as ModuleDetachResult;
}

export function filterModuleCatalog(
  modules: ModuleCatalogEntry[],
  query: string,
  category: string,
): ModuleCatalogEntry[] {
  const normalizedQuery = normalizeSearch(query);
  return modules.filter(({ manifest }) => {
    if (category !== "all" && manifest.category !== category) return false;
    if (!normalizedQuery) return true;
    return normalizeSearch([
      manifest.name,
      manifest.id,
      manifest.description,
      manifest.category,
      manifest.version,
    ].join(" ")).includes(normalizedQuery);
  });
}

function normalizeSearch(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/ł/g, "l")
    .replace(/Ł/g, "L")
    .toLocaleLowerCase("pl-PL")
    .trim();
}
