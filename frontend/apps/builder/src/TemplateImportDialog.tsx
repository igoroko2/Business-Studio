import { useState } from "react";

import type { ProjectFromTemplatePackage, PortableTemplatePackage } from "./templates";

const MAX_FILE_BYTES = 2 * 1024 * 1024;

export function TemplateImportDialog({ onClose, onImport }: {
  onClose: () => void;
  onImport: (projectName: string, templatePackage: PortableTemplatePackage) => Promise<ProjectFromTemplatePackage>;
}) {
  const [fileName, setFileName] = useState("");
  const [templatePackage, setTemplatePackage] = useState<PortableTemplatePackage | null>(null);
  const [projectName, setProjectName] = useState("");
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function selectFile(file: File | undefined) {
    setError(null);
    setTemplatePackage(null);
    setFileName("");
    setReviewed(false);
    setProjectName("");
    if (!file) return;
    if (file.size > MAX_FILE_BYTES) {
      setError("Plik przekracza limit 2 MiB.");
      return;
    }
    try {
      const parsed: unknown = JSON.parse(await file.text());
      if (!isPortableTemplatePackage(parsed)) {
        throw new Error("Plik nie jest pakietem Business Studio Template v1.");
      }
      setTemplatePackage(parsed);
      setProjectName(parsed.name);
      setFileName(file.name);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Nie udało się odczytać pliku JSON.");
    }
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!templatePackage || !projectName.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onImport(projectName.trim(), templatePackage);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Import szablonu nie powiódł się.");
    } finally {
      setBusy(false);
    }
  }

  const blueprint = templatePackage?.blueprint;
  return (
    <div className="bs-dialog-backdrop">
      <section className="bs-dialog bs-template-transfer-dialog" role="dialog" aria-modal="true" aria-labelledby="bs-template-import-title">
        <h2 id="bs-template-import-title">Importuj szablon z pliku</h2>
        <p>Import tworzy nowy szkic po stronie serwera. Nie uruchamia kodu ani migracji z pliku.</p>
        <form onSubmit={(event) => void submit(event)}>
          <label htmlFor="bs-template-import-file">Pakiet JSON</label>
          <input
            id="bs-template-import-file"
            type="file"
            accept="application/json,.json"
            onChange={(event) => void selectFile(event.currentTarget.files?.[0])}
            disabled={busy}
          />
          {fileName && <small className="bs-template-file-name">Wybrano: {fileName}</small>}
          {templatePackage && blueprint && (
            <section className="bs-template-import-preview" aria-label="Podgląd importowanego szablonu">
              <strong>{templatePackage.name}</strong>
              <p>{templatePackage.description || "Brak opisu."}</p>
              <div>{blueprint.entities.length} encji · {blueprint.pages.length} stron · {blueprint.roles.length} ról · {(blueprint.workflows ?? []).length} workflow</div>
              {(blueprint.modules ?? []).length > 0 && (
                <ul>
                  {(blueprint.modules ?? []).map((module) => <li key={`${module.id}@${module.version}`}><code>{module.id}@{module.version}</code></li>)}
                </ul>
              )}
            </section>
          )}
          <div className="bs-template-review-check">
            <input
              id="bs-template-import-reviewed"
              type="checkbox"
              checked={reviewed}
              disabled={!templatePackage || busy}
              onChange={(event) => setReviewed(event.target.checked)}
            />
            <label htmlFor="bs-template-import-reviewed">
              Mam prawo użyć tego pakietu i sprawdziłem jego pochodzenie oraz zawartość.
            </label>
          </div>
          <label htmlFor="bs-template-import-project-name">Nazwa nowego projektu</label>
          <input
            id="bs-template-import-project-name"
            maxLength={120}
            value={projectName}
            onChange={(event) => setProjectName(event.target.value)}
            disabled={!templatePackage || busy}
            required
          />
          <p className="bs-template-transfer-note">
            Serwer ponownie sprawdzi format, Blueprint, zależności i typowe sygnały danych osobowych, sekretów,
            przykładowych rekordów oraz prywatnych adresów. Importowany plik nie zostanie zapisany w katalogu szablonów.
          </p>
          {error && <p className="bs-error-message" role="alert">{error}</p>}
          <div className="bs-dialog-actions">
            <button type="button" onClick={onClose} disabled={busy}>Anuluj</button>
            <button type="submit" className="bs-primary" disabled={!templatePackage || !projectName.trim() || !reviewed || busy}>
              {busy ? "Weryfikuję i tworzę…" : "Importuj jako nowy projekt"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

export function isPortableTemplatePackage(value: unknown): value is PortableTemplatePackage {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const candidate = value as Record<string, unknown>;
  if (candidate.format !== "business-studio.template" || candidate.format_version !== 1) return false;
  if (typeof candidate.name !== "string" || typeof candidate.description !== "string") return false;
  if (typeof candidate.blueprint !== "object" || candidate.blueprint === null || Array.isArray(candidate.blueprint)) return false;
  const blueprint = candidate.blueprint as Record<string, unknown>;
  return Array.isArray(blueprint.entities) && Array.isArray(blueprint.pages) &&
    Array.isArray(blueprint.roles) && Array.isArray(blueprint.workflows) &&
    Array.isArray(blueprint.modules) && blueprint.modules.every(isModulePinShape);
}

function isModulePinShape(value: unknown): boolean {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const candidate = value as Record<string, unknown>;
  return typeof candidate.id === "string" && typeof candidate.version === "string";
}
