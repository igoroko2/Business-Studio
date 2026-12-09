import type { Blueprint } from "@business-studio/renderer";

import type { ProjectSummary, SavedProject } from "./projects";

export interface ProjectTemplateManifest {
  template_version: 1;
  id: string;
  version: string;
  name: string;
  description: string;
  category: string;
  icon: string;
  project_description: string;
  modules: Array<{ id: string; version: string }>;
}

export interface ProjectTemplateEntry {
  manifest: ProjectTemplateManifest;
  installable: boolean;
  unavailable_reason: string | null;
  module_count: number;
  entity_count: number;
  page_count: number;
  role_count: number;
  workflow_count: number;
  changes_data: false;
}

export interface ProjectTemplateCatalog {
  templates: ProjectTemplateEntry[];
}

export interface ProjectTemplatePlan {
  template_id: string;
  template_version: string;
  modules: Array<{ id: string; version: string }>;
  entities: string[];
  pages: Array<{ id: string; title: string }>;
  roles: Array<{ name: string; label: string }>;
  workflow_count: number;
  changes_data: false;
  creates_project: true;
}

export interface ProjectFromTemplate extends SavedProject {
  project: ProjectSummary;
  blueprint: Blueprint;
  template: { id: string; version: string };
}

export interface PortableTemplatePackage {
  format: "business-studio.template";
  format_version: 1;
  name: string;
  description: string;
  blueprint: Blueprint;
}

export interface TemplatePackageExportResponse {
  package: PortableTemplatePackage;
  redactions: string[];
}

export interface ProjectFromTemplatePackage extends SavedProject {
  template: { format_version: 1 };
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
    const detail = (payload as { detail?: unknown } | null)?.detail;
    throw new Error(typeof detail === "string" ? detail : `Żądanie szablonu nie powiodło się (${response.status}).`);
  }
  return payload as T;
}

export function fetchProjectTemplates(signal?: AbortSignal): Promise<ProjectTemplateCatalog> {
  return request<ProjectTemplateCatalog>("/api/templates", { signal });
}

export function fetchProjectTemplatePlan(
  templateId: string,
  version: string,
  signal?: AbortSignal,
): Promise<ProjectTemplatePlan> {
  return request<ProjectTemplatePlan>(
    `/api/templates/${encodeURIComponent(templateId)}/${encodeURIComponent(version)}/plan`,
    { signal },
  );
}

export function createProjectFromTemplate(
  templateId: string,
  version: string,
  projectName: string,
): Promise<ProjectFromTemplate> {
  return request<ProjectFromTemplate>("/api/projects/from-template", {
    method: "POST",
    body: JSON.stringify({
      template_id: templateId,
      template_version: version,
      project_name: projectName,
    }),
  });
}

export function exportProjectTemplate(
  projectId: string,
  name: string,
  description: string,
): Promise<TemplatePackageExportResponse> {
  return request<TemplatePackageExportResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/template-package/export`,
    {
      method: "POST",
      body: JSON.stringify({ name, description, confirm_review: true }),
    },
  );
}

export function createProjectFromTemplatePackage(
  projectName: string,
  templatePackage: PortableTemplatePackage,
): Promise<ProjectFromTemplatePackage> {
  return request<ProjectFromTemplatePackage>("/api/projects/from-template-package", {
    method: "POST",
    body: JSON.stringify({ project_name: projectName, package: templatePackage, confirm_review: true }),
  });
}
