import { useState } from "react";

import type { ProjectSummary } from "./projects";
import type { TemplatePackageExportResponse } from "./templates";

export function TemplateExportDialog({ project, onClose, onExport }: {
  project: ProjectSummary;
  onClose: () => void;
  onExport: (name: string, description: string) => Promise<TemplatePackageExportResponse>;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TemplatePackageExportResponse | null>(null);

  async function prepare(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!reviewed || !name.trim()) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await onExport(name.trim(), description.trim()));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Nie udało się przygotować pakietu szablonu.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="bs-dialog-backdrop">
      <section className="bs-dialog bs-template-transfer-dialog" role="dialog" aria-modal="true" aria-labelledby="bs-template-export-title">
        <h2 id="bs-template-export-title">Zapisz projekt jako szablon</h2>
        <p>Projekt źródłowy: <strong>{project.name}</strong>. Nazwa projektu nie jest kopiowana do pakietu.</p>
        <form onSubmit={(event) => void prepare(event)}>
          <label htmlFor="bs-template-export-name">Nazwa szablonu</label>
          <input
            id="bs-template-export-name"
            autoFocus
            maxLength={120}
            disabled={busy}
            value={name}
              onChange={(event) => {
                setName(event.target.value);
                setResult(null);
              }}
            placeholder="np. CRM dla firmy usługowej"
            required
          />
          <label htmlFor="bs-template-export-description">Opis szablonu</label>
          <textarea
            id="bs-template-export-description"
            maxLength={1000}
            disabled={busy}
            value={description}
              onChange={(event) => {
                setDescription(event.target.value);
                setResult(null);
              }}
            placeholder="Do czego służy i co obejmuje"
            rows={3}
          />
          <div className="bs-template-review-check">
            <input
              id="bs-template-reviewed"
              type="checkbox"
              checked={reviewed}
              disabled={busy}
              onChange={(event) => {
                setReviewed(event.target.checked);
                if (!event.target.checked) setResult(null);
              }}
            />
            <label htmlFor="bs-template-reviewed">
              Sprawdziłem Blueprint pod kątem danych klientów, danych osobowych, nazw firm, sekretów,
              tokenów, licencji i prywatnych adresów infrastruktury.
            </label>
          </div>
          <p className="bs-template-transfer-note">
            Eksport usuwa nazwę logo oraz domyślne wartości pól. Dodatkowe automatyczne kontrole blokują
            typowe sekrety, adresy e-mail i prywatne adresy; nie rozpoznają każdego możliwego tekstu klienta.
          </p>
          {error && <p className="bs-error-message" role="alert">{error}</p>}
          {result && (
            <div className="bs-template-export-ready" role="status">
              <strong>Pakiet jest gotowy do pobrania.</strong>
              {result.redactions.length > 0 ? (
                <>
                  <p>Usunięte wartości:</p>
                  <ul>{result.redactions.map((path) => <li key={path}><code>{path}</code></li>)}</ul>
                </>
              ) : <p>Nie znaleziono domyślnych wartości ani logo do usunięcia.</p>}
              <button type="button" className="bs-primary" onClick={() => downloadPackage(result)}>
                Pobierz pakiet JSON
              </button>
            </div>
          )}
          <div className="bs-dialog-actions">
            <button type="button" onClick={onClose} disabled={busy}>Zamknij</button>
            <button type="submit" className="bs-primary" disabled={busy || !reviewed || !name.trim()}>
              {busy ? "Sprawdzam Blueprint…" : "Sprawdź i przygotuj"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

function downloadPackage(result: TemplatePackageExportResponse) {
  const file = new Blob([`${JSON.stringify(result.package, null, 2)}\n`], { type: "application/json" });
  const url = URL.createObjectURL(file);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${slugify(result.package.name)}.business-studio-template.json`;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function slugify(value: string): string {
  const normalized = value.normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
  return normalized.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "business-studio-template";
}
