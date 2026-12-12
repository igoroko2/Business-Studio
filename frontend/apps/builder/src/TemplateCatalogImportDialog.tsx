import { useEffect, useState } from "react";

import { TEMPLATE_CATALOG_CATEGORIES, saveImportedTemplateFile, type PortableTemplatePackage } from "./templates";
import { isPortableTemplatePackage } from "./TemplateImportDialog";

const MAX_FILE_BYTES = 2 * 1024 * 1024;

export function TemplateCatalogImportDialog({ onClose, onSaved }: {
  onClose: () => void;
  onSaved: () => void;
}) {
  const [fileName, setFileName] = useState("");
  const [templatePackage, setTemplatePackage] = useState<PortableTemplatePackage | null>(null);
  const [rawPackageJson, setRawPackageJson] = useState<string | null>(null);
  const [category, setCategory] = useState<string>("Inne");
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function selectFile(file: File | undefined) {
    setError(null);
    setTemplatePackage(null);
    setRawPackageJson(null);
    setFileName("");
    setReviewed(false);
    if (!file) return;
    if (file.size > MAX_FILE_BYTES) {
      setError("Plik przekracza limit 2 MiB.");
      return;
    }
    try {
      const raw = await file.text();
      const parsed: unknown = JSON.parse(raw);
      if (!isPortableTemplatePackage(parsed)) {
        throw new Error("Plik nie jest pakietem Business Studio Template v1.");
      }
      setTemplatePackage(parsed);
      setRawPackageJson(raw);
      setFileName(file.name);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Nie udało się odczytać pliku JSON.");
    }
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!templatePackage || !rawPackageJson || !reviewed || busy) return;
    setBusy(true);
    setError(null);
    try {
      // Send the original JSON bytes so the server can reject duplicate keys.
      await saveImportedTemplateFile(rawPackageJson, category);
      onSaved();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Nie udało się zapisać szablonu.");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !busy) {
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [busy, onClose]);

  const blueprint = templatePackage?.blueprint;
  return (
    <div className="bs-dialog-backdrop">
      <section className="bs-dialog bs-template-transfer-dialog" role="dialog" aria-modal="true" aria-labelledby="bs-template-catalog-import-title">
        <h2 id="bs-template-catalog-import-title">Dodaj pakiet do katalogu szablonów</h2>
        <p>Serwer sprawdzi Blueprint i zapisze wyłącznie zatwierdzony pakiet. Katalog nie przechowuje rekordów ani sekretów.</p>
        <form onSubmit={(event) => void submit(event)}>
          <label htmlFor="bs-template-catalog-file">Pakiet JSON</label>
          <input
            id="bs-template-catalog-file"
            type="file"
            accept="application/json,.json"
            onChange={(event) => void selectFile(event.currentTarget.files?.[0])}
            disabled={busy}
          />
          {fileName && <small className="bs-template-file-name">Wybrano: {fileName}</small>}
          {templatePackage && blueprint && (
            <section className="bs-template-import-preview" aria-label="Podgląd pakietu">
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
          <label htmlFor="bs-template-catalog-category">Kategoria</label>
          <select
            id="bs-template-catalog-category"
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            disabled={busy}
          >
            {TEMPLATE_CATALOG_CATEGORIES.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
          <div className="bs-template-review-check">
            <input
              id="bs-template-catalog-reviewed"
              type="checkbox"
              checked={reviewed}
              disabled={!templatePackage || busy}
              onChange={(event) => setReviewed(event.target.checked)}
            />
            <label htmlFor="bs-template-catalog-reviewed">
              Mam prawo użyć tego pakietu i sprawdziłem jego pochodzenie oraz zawartość.
            </label>
          </div>
          <p className="bs-template-transfer-note">
            Pakiet musi przejść walidację, być zgodny z dostępnymi modułami i nie zawierać rekordów, sekretów ani danych klienta.
            Utworzone później projekty są niezależnymi kopiami.
          </p>
          {error && <p className="bs-error-message" role="alert">{error}</p>}
          <div className="bs-dialog-actions">
            <button type="button" onClick={onClose} disabled={busy}>Anuluj</button>
            <button type="submit" className="bs-primary" disabled={!templatePackage || !reviewed || busy}>
              {busy ? "Weryfikuję i zapisuję…" : "Dodaj do katalogu"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
