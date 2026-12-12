import { useEffect, useState } from "react";

import {
  historyEventLabel,
  type DataRecord,
  type DataSource,
  type RecordTimelineDefinition,
  type RecordTimelinePage,
} from "./data";

type LoadTimeline = NonNullable<DataSource["timeline"]>;

export function RecordTimeline({
  headingId, definition, recordId, loadTimeline, onClose,
}: {
  headingId: string;
  definition: RecordTimelineDefinition;
  recordId: DataRecord["id"];
  loadTimeline: LoadTimeline;
  onClose: () => void;
}) {
  const [cursors, setCursors] = useState<Array<string | null>>([null]);
  const [attempt, setAttempt] = useState(0);
  const cursor = cursors.at(-1) ?? null;
  const [result, setResult] = useState<{
    loader: LoadTimeline;
    cursor: string | null;
    page?: RecordTimelinePage;
    error?: string;
  } | null>(null);
  const current = result?.loader === loadTimeline && result.cursor === cursor ? result : null;

  useEffect(() => {
    const controller = new AbortController();
    void loadTimeline(definition, recordId, cursor, controller.signal).then((page) => {
      if (!controller.signal.aborted) setResult({ loader: loadTimeline, cursor, page });
    }).catch((reason: unknown) => {
      if (!controller.signal.aborted) {
        const error = reason instanceof Error ? reason.message : "Nie udało się wczytać osi czasu.";
        setResult({ loader: loadTimeline, cursor, error });
      }
    });
    return () => controller.abort();
  }, [loadTimeline, definition, recordId, cursor, attempt]);

  const page = current?.page;
  const next = page?.next_cursor;
  return (
    <section className="bs-record-history" aria-labelledby={headingId} aria-busy={!current}>
      <header>
        <h3 id={headingId}>{definition.label} {recordId}</h3>
        <button type="button" onClick={onClose}>Zamknij oś czasu</button>
      </header>
      {!current && <p role="status">Wczytuję oś czasu…</p>}
      {current?.error && (
        <div>
          <p className="bs-error" role="alert">{current.error}</p>
          <button type="button" onClick={() => {
            setResult(null);
            setAttempt(attempt + 1);
          }}>
            Spróbuj ponownie
          </button>
        </div>
      )}
      {page?.entries.length === 0 && <p role="status">Brak zdarzeń na osi czasu.</p>}
      {page && page.entries.length > 0 && (
        <ol className="bs-record-history-list">
          {page.entries.map((entry) => (
            <li key={`${entry.source}:${entry.id}`}>
              <div className="bs-record-history-heading">
                <strong>
                  {entry.source === "history" ? historyEventLabel(entry.event) : definition.relatedLabel}
                </strong>
                <time dateTime={entry.occurred_at}>{new Date(entry.occurred_at).toLocaleString("pl-PL")}</time>
              </div>
              {entry.source === "related" && entry.label && <p>{entry.label}</p>}
            </li>
          ))}
        </ol>
      )}
      {(cursors.length > 1 || next) && (
        <nav className="bs-record-history-pagination" aria-label="Stronicowanie osi czasu">
          <button
            type="button"
            disabled={!current || cursors.length === 1}
            onClick={() => setCursors(cursors.slice(0, -1))}
          >Poprzednia</button>
          <span role="status">Strona {cursors.length}</span>
          <button
            type="button"
            disabled={!next}
            onClick={() => { if (next) setCursors([...cursors, next]); }}
          >Następna</button>
        </nav>
      )}
    </section>
  );
}
