import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ProjectHistoryDialog } from "./ProjectHistoryDialog";

const revisions = [
  { revision: 3, sha256: "abc123", change_note: "Autozapis", created_at: "2026-12-08T10:00:00Z" },
  { revision: 2, sha256: "def456", change_note: "Dodano klientów", created_at: "2026-12-07T10:00:00Z" },
];

describe("ProjectHistoryDialog", () => {
  it("shows version notes, dates, and a disabled restore action for the current version", () => {
    const markup = renderToStaticMarkup(
      <ProjectHistoryDialog
        projectName="CRM"
        currentRevision={3}
        revisions={revisions}
        loading={false}
        loadingMore={false}
        hasMore
        busy={false}
        error={null}
        onClose={() => undefined}
        onLoadMore={() => undefined}
        onRestore={() => undefined}
      />,
    );

    expect(markup).toContain('role="dialog"');
    expect(markup).toContain("Historia projektu");
    expect(markup).toContain("Dodano klientów");
    expect(markup).toContain('aria-label="Bieżąca wersja" disabled=""');
    expect(markup).toContain('aria-label="Przywróć wersję 2"');
    expect(markup).toContain("Dotychczasowa historia pozostanie zachowana.");
    expect(markup).toContain("Wczytaj starsze wersje");
  });

  it("shows loading, empty, busy, and error states clearly", () => {
    const loadingMarkup = renderToStaticMarkup(
      <ProjectHistoryDialog projectName="CRM" currentRevision={1} revisions={null} loading loadingMore={false} hasMore={false} busy={false} error={null} onClose={() => undefined} onLoadMore={() => undefined} onRestore={() => undefined} />,
    );
    expect(loadingMarkup).toContain("Wczytuję historię wersji…");

    const emptyMarkup = renderToStaticMarkup(
      <ProjectHistoryDialog projectName="CRM" currentRevision={1} revisions={[]} loading={false} loadingMore={false} hasMore={false} busy onClose={() => undefined} onLoadMore={() => undefined} onRestore={() => undefined} error="Brak dostępu" />,
    );
    expect(emptyMarkup).toContain('role="alert"');
    expect(emptyMarkup).toContain("Brak dostępu");
    expect(emptyMarkup).toContain("nie ma jeszcze zapisanych wersji");
    expect(emptyMarkup).toContain('disabled=""');
  });
});
