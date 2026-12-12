const RUN_STATUS_LABELS: Record<string, string> = {
  success: "Zakończono pomyślnie",
  failed: "Zakończono błędem",
  running: "W trakcie",
  pending: "Oczekuje",
};

const RUN_EVENT_LABELS: Record<string, string> = {
  manual: "Uruchomienie ręczne",
  scheduled: "Harmonogram",
  webhook: "Webhook przychodzący",
  "record.created": "Utworzenie rekordu",
  "record.updated": "Zmiana rekordu",
  "record.deleted": "Usunięcie rekordu",
  "report.completed": "Zakończenie harmonogramu raportu",
};

const STEP_LABELS: Record<string, string> = {
  set_variable: "Ustaw zmienną",
  create_record: "Utwórz rekord",
  update_record: "Zmień rekord",
  delete_record: "Usuń rekord",
  query_records: "Odczytaj rekordy",
  for_each: "Pętla dla każdego",
  try_catch: "Obsługa błędu",
  integration_call: "Wywołanie integracji",
  branch: "Warunek IF / ELSE",
};

export function workflowRunStatusLabel(status: string): string {
  return RUN_STATUS_LABELS[status] ?? `Status: ${status}`;
}

export function workflowRunEventLabel(event: string): string {
  return RUN_EVENT_LABELS[event] ?? `Zdarzenie: ${event}`;
}

export function workflowStepLabel(type?: string): string {
  if (!type) return "Krok workflow";
  return STEP_LABELS[type] ?? `Krok: ${type}`;
}

export function workflowStepStatusLabel(status?: string): string {
  if (!status || status === "success") return "zakończono";
  if (status === "failed") return "błąd";
  if (status === "running") return "w trakcie";
  if (status === "pending") return "oczekuje";
  return status;
}

export function formatWorkflowRunDate(value: string): string | null {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return null;
  return new Intl.DateTimeFormat("pl-PL", { dateStyle: "medium", timeStyle: "short" }).format(date);
}

export function workflowRunDuration(startedAt?: string, finishedAt?: string): string | null {
  if (!startedAt || !finishedAt) return null;
  const started = Date.parse(startedAt);
  const finished = Date.parse(finishedAt);
  if (!Number.isFinite(started) || !Number.isFinite(finished) || finished < started) return null;

  const milliseconds = finished - started;
  if (milliseconds < 1000) return `${Math.round(milliseconds)} ms`;
  const roundedSeconds = Math.round(milliseconds / 1000);
  if (roundedSeconds < 60) return `${(milliseconds / 1000).toFixed(milliseconds < 10_000 ? 1 : 0)} s`;
  const minutes = Math.floor(roundedSeconds / 60);
  const seconds = roundedSeconds % 60;
  return seconds === 0 ? `${minutes} min` : `${minutes} min ${seconds} s`;
}
