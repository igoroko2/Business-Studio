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
    type: string;
    label: string;
    required: boolean;
    default: string | number | boolean | null;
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
