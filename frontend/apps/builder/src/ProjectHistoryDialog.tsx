import { useEffect } from "react";

import type { ProjectRevision } from "./projects";

interface Props {
  projectName: string;
  currentRevision: number;
  revisions: ProjectRevision[] | null;
  loading: boolean;
  loadingMore: boolean;
  hasMore: boolean;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onLoadMore: () => void;
  onRestore: (revision: number) => void;
}

export function ProjectHistoryDialog({
  projectName,
  currentRevision,
  revisions,
  loading,
  loadingMore,
  hasMore,
  busy,
  error,
  onClose,
  onLoadMore,
  onRestore,
}: Props) {
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !busy) onClose();
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [busy, onClose]);

  return (
    <div className="bs-dialog-backdrop">
      <section className="bs-dialog bs-history-dialog" role="dialog" aria-modal="true" aria-labelledby="bs-history-title">
        <div className="bs-history-heading">
          <div>
            <h2 id="bs-history-title">Historia projektu</h2>
            <p>{projectName} · bieżąca wersja {currentRevision}</p>
          </div>
          <button type="button" autoFocus onClick={onClose} disabled={busy}>Zamknij</button>
        </div>
        <p className="bs-history-note">
          Przywrócenie zapisze wybraną treść jako nową wersję. Dotychczasowa historia pozostanie zachowana.
        </p>
        {error && <p className="bs-error-message" role="alert">{error}</p>}
        {loading && <p role="status">Wczytuję historię wersji…</p>}
        {!loading && revisions?.length === 0 && <p>Ten projekt nie ma jeszcze zapisanych wersji.</p>}
        {revisions && revisions.length > 0 && (
          <ol className="bs-history-list" aria-label="Wersje projektu">
            {revisions.map((revision) => {
              const isCurrent = revision.revision === currentRevision;
              return (
                <li key={revision.revision}>
                  <div>
                    <strong>Wersja {revision.revision}{isCurrent ? " · bieżąca" : ""}</strong>
                    <span>{revision.change_note || "Zapis projektu"}</span>
                    <time dateTime={revision.created_at}>{formatRevisionDate(revision.created_at)}</time>
                  </div>
                  <button
                    type="button"
                    aria-label={isCurrent ? "Bieżąca wersja" : `Przywróć wersję ${revision.revision}`}
                    disabled={busy || isCurrent}
                    onClick={() => onRestore(revision.revision)}
                  >
                    {isCurrent ? "Bieżąca" : busy ? "Przywracam…" : "Przywróć"}
                  </button>
                </li>
              );
            })}
          </ol>
        )}
        {hasMore && (
          <button type="button" className="bs-history-load-more" disabled={busy || loadingMore} onClick={onLoadMore}>
            {loadingMore ? "Wczytuję starsze wersje…" : "Wczytaj starsze wersje"}
          </button>
        )}
      </section>
    </div>
  );
}

function formatRevisionDate(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString("pl-PL");
}
