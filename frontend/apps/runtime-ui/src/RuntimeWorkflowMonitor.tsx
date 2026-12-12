import { useEffect, useRef, useState, type FormEvent } from "react";

import {
  fetchWorkflowJobs,
  isWorkflowJobStatus,
  WORKFLOW_JOB_STATUS_LABELS,
  type WorkflowJob,
  type WorkflowJobFilters,
  type WorkflowJobPage,
} from "./workflow-jobs";

interface QueueQuery {
  filters: WorkflowJobFilters;
  cursors: Array<string | null>;
}

const DATE_FORMAT = new Intl.DateTimeFormat("pl-PL", { dateStyle: "medium", timeStyle: "short" });

function JobTime({ value }: { value: string }) {
  // SQLite emits naive datetimes, but the queue writes UTC.
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? value : `${value}Z`;
  const date = new Date(timestamp);
  if (!Number.isFinite(date.getTime())) return <span>Nieznana data</span>;
  return <time dateTime={timestamp}>{DATE_FORMAT.format(date)}</time>;
}

function WorkflowJobRow({ job }: { job: WorkflowJob }) {
  const lastActivity = {
    pending: { label: "Dostępne od", time: job.available_at },
    running: { label: "Ostatni sygnał", time: job.heartbeat_at },
    completed: { label: "Koniec", time: job.completed_at },
    failed: { label: "Koniec", time: job.dead_lettered_at },
  }[job.status];

  return (
    <tr>
      <th scope="row">#{job.id}</th>
      <td>{job.workflow_ids.join(", ") || "—"}</td>
      <td>
        <strong>{WORKFLOW_JOB_STATUS_LABELS[job.status]}</strong>
        {job.status === "failed" && (
          <span className="runtime-queue-detail">
            {job.unknown_effects > 0
              ? `Nieznany skutek integracji (${job.unknown_effects})`
              : "0 wywołań o nieznanym skutku"}
          </span>
        )}
      </td>
      <td>
        <JobTime value={job.created_at} />
        {lastActivity.time && (
          <span className="runtime-queue-detail">
            {lastActivity.label} <JobTime value={lastActivity.time} />
          </span>
        )}
      </td>
      <td>{job.attempts}/{job.max_attempts}</td>
      <td>{job.last_error ?? "—"}</td>
    </tr>
  );
}

export function RuntimeWorkflowMonitor({ onClose }: { onClose: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState<QueueQuery>({ filters: {}, cursors: [null] });
  const [filterError, setFilterError] = useState<string | null>(null);
  const [result, setResult] = useState<{ query: QueueQuery; page?: WorkflowJobPage; error?: string }>();
  const current = result?.query === query ? result : undefined;

  useEffect(() => {
    const dialog = dialogRef.current!;
    const trigger = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const cursor = query.cursors.at(-1) ?? null;
    void fetchWorkflowJobs(query.filters, cursor, controller.signal).then((page) => {
      if (!controller.signal.aborted) setResult({ query, page });
    }).catch((reason: unknown) => {
      if (controller.signal.aborted) return;
      const error = reason instanceof TypeError || reason instanceof SyntaxError
        ? "Nie udało się wczytać kolejki workflow."
        : reason instanceof Error ? reason.message : "Nie udało się wczytać kolejki workflow.";
      setResult({ query, error });
    });
    return () => controller.abort();
  }, [query]);

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const status = form.get("status");
    const from = String(form.get("from") ?? "");
    const to = String(form.get("to") ?? "");
    const start = from ? new Date(from) : undefined;
    const end = to ? new Date(to) : undefined;
    if ((start && !Number.isFinite(start.getTime())) || (end && !Number.isFinite(end.getTime()))) {
      setFilterError("Podaj poprawny czas utworzenia.");
      return;
    }
    if (start && end && start > end) {
      setFilterError("Początek zakresu musi przypadać przed końcem lub wraz z nim.");
      return;
    }
    setFilterError(null);
    setQuery({
      filters: {
        status: isWorkflowJobStatus(status) ? status : undefined,
        createdAfter: start?.toISOString(),
        createdBefore: end?.toISOString(),
      },
      cursors: [null],
    });
  }

  const jobs = current?.page?.items;
  const next = current?.page?.next_cursor;
  return (
    <dialog
      ref={dialogRef}
      className="runtime-dialog runtime-workflow-monitor"
      aria-labelledby="runtime-workflow-monitor-title"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <header className="runtime-queue-header">
        <h2 id="runtime-workflow-monitor-title">Kolejka workflow</h2>
        <button type="button" onClick={onClose}>Zamknij</button>
      </header>
      <form className="runtime-queue-filters" onSubmit={applyFilters} onReset={() => {
        setFilterError(null);
        setQuery({ filters: {}, cursors: [null] });
      }}>
        <div className="runtime-queue-filter-field">
          <label htmlFor="runtime-queue-status">Status</label>
          <select id="runtime-queue-status" name="status" defaultValue="">
            <option value="">Wszystkie</option>
            {Object.entries(WORKFLOW_JOB_STATUS_LABELS).map(([status, label]) => (
              <option value={status} key={status}>{label}</option>
            ))}
          </select>
        </div>
        <label>
          Utworzono od
          <input name="from" type="datetime-local" step="1" />
        </label>
        <label>
          Utworzono do
          <input name="to" type="datetime-local" step="1" />
        </label>
        <div className="runtime-queue-actions">
          <button type="submit">Filtruj</button>
          <button type="reset">Wyczyść filtry</button>
          <button type="button" onClick={() => setQuery({ filters: query.filters, cursors: [null] })}>
            Odśwież kolejkę
          </button>
        </div>
      </form>
      {filterError && <p className="runtime-error" role="alert">{filterError}</p>}
      {!current && <p role="status">Wczytuję kolejkę workflow…</p>}
      {current?.error && <p className="runtime-error" role="alert">{current.error}</p>}
      {jobs?.length === 0 && <p role="status">Brak zadań w tym widoku.</p>}
      {jobs && jobs.length > 0 && (
        <div className="bs-table-scroll">
          <table className="bs-table runtime-queue-table" aria-label="Zadania workflow">
            <thead>
              <tr>
                <th scope="col">Zadanie</th>
                <th scope="col">Workflow</th>
                <th scope="col">Status</th>
                <th scope="col">Czas utworzenia i przebieg</th>
                <th scope="col">Próby</th>
                <th scope="col">Ostatni błąd</th>
              </tr>
            </thead>
            <tbody>{jobs.map((job) => <WorkflowJobRow key={job.id} job={job} />)}</tbody>
          </table>
        </div>
      )}
      {(query.cursors.length > 1 || next) && (
        <nav className="runtime-queue-actions" aria-label="Stronicowanie kolejki">
          <button type="button" disabled={!current || query.cursors.length === 1}
            onClick={() => setQuery({ ...query, cursors: query.cursors.slice(0, -1) })}
          >Poprzednia</button>
          <span role="status">Strona {query.cursors.length}</span>
          <button type="button" disabled={!next}
            onClick={() => { if (next) setQuery({ ...query, cursors: [...query.cursors, next] }); }}
          >Następna</button>
        </nav>
      )}
    </dialog>
  );
}
