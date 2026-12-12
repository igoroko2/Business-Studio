export const WORKFLOW_JOB_STATUS_LABELS = {
  pending: "Oczekuje",
  running: "W trakcie",
  completed: "Zakończono",
  failed: "Niepowodzenie",
} as const;

export type WorkflowJobStatus = keyof typeof WORKFLOW_JOB_STATUS_LABELS;

export interface WorkflowJob {
  id: number;
  workflow_ids: string[];
  status: WorkflowJobStatus;
  attempts: number;
  max_attempts: number;
  created_at: string;
  available_at: string | null;
  heartbeat_at: string | null;
  completed_at: string | null;
  dead_lettered_at: string | null;
  last_error: string | null;
  unknown_effects: number;
}

export interface WorkflowJobPage {
  items: WorkflowJob[];
  next_cursor: string | null;
}

export interface WorkflowJobFilters {
  status?: WorkflowJobStatus;
  createdAfter?: string;
  createdBefore?: string;
}

export function isWorkflowJobStatus(value: unknown): value is WorkflowJobStatus {
  return typeof value === "string" && Object.hasOwn(WORKFLOW_JOB_STATUS_LABELS, value);
}

function isWorkflowJob(value: unknown): value is WorkflowJob {
  if (!value || typeof value !== "object") return false;
  const job = value as Partial<WorkflowJob>;
  return Number.isSafeInteger(job.id)
    && isWorkflowJobStatus(job.status)
    && Array.isArray(job.workflow_ids)
    && job.workflow_ids.every((id) => typeof id === "string")
    && Number.isSafeInteger(job.attempts)
    && Number.isSafeInteger(job.max_attempts)
    && Number.isSafeInteger(job.unknown_effects)
    && typeof job.created_at === "string"
    && [job.available_at, job.heartbeat_at, job.completed_at, job.dead_lettered_at, job.last_error]
      .every((field) => field === null || typeof field === "string");
}

export async function fetchWorkflowJobs(
  filters: WorkflowJobFilters,
  cursor: string | null,
  signal: AbortSignal,
): Promise<WorkflowJobPage> {
  const params = new URLSearchParams({ limit: "20" });
  if (filters.status) params.set("status", filters.status);
  if (filters.createdAfter) params.set("created_after", filters.createdAfter);
  if (filters.createdBefore) params.set("created_before", filters.createdBefore);
  if (cursor) params.set("cursor", cursor);

  const response = await fetch(`/api/runtime/workflows/jobs?${params}`, {
    cache: "no-store",
    credentials: "same-origin",
    signal,
  });
  if (response.status === 401) throw new Error("Sesja wygasła. Zaloguj się ponownie.");
  if (response.status === 403) throw new Error("Kolejka workflow jest dostępna dla administratora.");
  if (!response.ok) throw new Error("Nie udało się wczytać kolejki workflow.");

  const page = await response.json() as Partial<WorkflowJobPage> | null;
  if (!page || !Array.isArray(page.items) || !page.items.every(isWorkflowJob)
      || !(page.next_cursor === null || typeof page.next_cursor === "string")) {
    throw new Error("Runtime zwrócił nieprawidłową stronę kolejki workflow.");
  }
  return { items: page.items, next_cursor: page.next_cursor };
}
