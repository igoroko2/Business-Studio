import { useEffect, useMemo, useState } from "react";

import {
  deleteImportedTemplate,
  fetchImportedTemplates,
  type ImportedTemplateCatalogEntry,
} from "./templates";
import { TemplateCatalogImportDialog } from "./TemplateCatalogImportDialog";

export function ImportedTemplateCatalogDialog({ onClose, onCreate }: {
  onClose: () => void;
  onCreate: (templateId: string, projectName: string) => Promise<void>;
}) {
  const [templates, setTemplates] = useState<ImportedTemplateCatalogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [showImport, setShowImport] = useState(false);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [selectedId, setSelectedId] = useState("");
  const [projectName, setProjectName] = useState("");
  const [creating, setCreating] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setLoadError(null);
    fetchImportedTemplates(controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setTemplates(result.templates);
        setSelectedId((current) => result.templates.some((item) => item.id === current)
          ? current
          : result.templates[0]?.id ?? "");
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setLoadError(reason instanceof Error ? reason.message : "Nie udało się wczytać katalogu.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [reloadKey]);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !creating && !showImport) {
        event.stopPropagation();
        onClose();
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [creating, onClose, showImport]);

  const selected = templates.find((item) => item.id === selectedId) ?? null;
  const categories = useMemo(
    () => [...new Set(templates.map((item) => item.category))].sort((a, b) => a.localeCompare(b, "pl")),
    [templates],
  );
  const filtered = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase("pl");
    return templates.filter((item) => (category === "all" || item.category === category) &&
      (!normalized || `${item.name} ${item.description} ${item.category}`.toLocaleLowerCase("pl").includes(normalized)));
  }, [category, query, templates]);

  useEffect(() => {
    if (!selected) {
      setProjectName("");
      setConfirmDelete(false);
      return;
    }
    setProjectName(selected.name);
    setConfirmDelete(false);
    setError(null);
  }, [selectedId, selected?.name]);

  async function createProject() {
    if (!selected?.compatible || !projectName.trim() || creating) return;
    setCreating(true);
    setError(null);
    try {
      await onCreate(selected.id, projectName.trim());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Nie udało się utworzyć projektu.");
    } finally {
      setCreating(false);
    }
  }

  async function removeEntry() {
    if (!selected || deleting) return;
    setDeleting(true);
    setError(null);
    try {
      await deleteImportedTemplate(selected.id);
      const remaining = templates.filter((item) => item.id !== selected.id);
      setTemplates(remaining);
      setSelectedId(remaining[0]?.id ?? "");
      setConfirmDelete(false);
      setStatus("Usunięto wpis katalogu. Utworzone projekty pozostają bez zmian.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Nie udało się usunąć wpisu katalogu.");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <>
      <div className="bs-dialog-backdrop">
        <section className="bs-dialog bs-template-dialog" role="dialog" aria-modal="true" aria-labelledby="bs-imported-templates-title">
          <header className="bs-template-header">
            <div>
              <p className="bs-eyebrow">KATALOG BUILDERA</p>
              <h2 id="bs-imported-templates-title">Moje zaimportowane szablony</h2>
              <p>Wpisy są zapisane lokalnie w Business Studio i dostępne po ponownym uruchomieniu Buildera.</p>
            </div>
            <button type="button" onClick={onClose} disabled={creating || deleting} aria-label="Zamknij katalog">×</button>
          </header>

          <div className="bs-template-catalog-tools">
            <label>
              <span className="bs-visually-hidden">Szukaj w katalogu</span>
              <input
                aria-label="Szukaj w katalogu"
                type="search"
                placeholder="Szukaj nazwy, opisu lub kategorii…"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            <label>
              <span>Kategoria</span>
              <select aria-label="Filtruj kategorię" value={category} onChange={(event) => setCategory(event.target.value)}>
                <option value="all">Wszystkie</option>
                {categories.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
            </label>
            <button type="button" className="bs-primary" onClick={() => { setShowImport(true); setStatus(null); }}>
              Importuj pakiet JSON
            </button>
          </div>

          {status && <p className="bs-success-message" role="status">{status}</p>}
          {loading && <p role="status">Wczytuję katalog…</p>}
          {loadError && (
            <div className="bs-template-fetch-error" role="alert">
              <p>{loadError}</p>
              <button type="button" onClick={() => setReloadKey((key) => key + 1)}>Spróbuj ponownie</button>
            </div>
          )}
          {!loading && !loadError && templates.length === 0 && (
            <div className="bs-template-empty">
              <strong>Katalog jest pusty</strong>
              <p>Dodaj zatwierdzony pakiet JSON. Katalog przechowuje tylko definicję szablonu.</p>
              <button type="button" className="bs-primary" onClick={() => setShowImport(true)}>Importuj pakiet</button>
            </div>
          )}
          {!loading && !loadError && templates.length > 0 && filtered.length === 0 && (
            <div className="bs-template-empty">
              <strong>Brak pasujących szablonów</strong>
              <p>Zmień wyszukiwanie lub kategorię.</p>
            </div>
          )}

          {!loading && !loadError && filtered.length > 0 && (
            <div className="bs-template-layout">
              <div className="bs-template-list" aria-label="Zaimportowane szablony">
                {filtered.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`bs-template-card${item.id === selectedId ? " is-selected" : ""}`}
                    aria-pressed={item.id === selectedId}
                    onClick={() => { setSelectedId(item.id); setError(null); }}
                  >
                    <span className="bs-template-icon" aria-hidden="true">◇</span>
                    <span className="bs-template-card-copy">
                      <strong>{item.name}</strong>
                      <small>{item.description || "Brak opisu."}</small>
                      <span className="bs-template-stats">{item.category} · {item.version} · {item.module_versions.length} modułów</span>
                      {!item.compatible && <span className="bs-template-unavailable">Niedostępny</span>}
                    </span>
                  </button>
                ))}
              </div>

              <div className="bs-template-detail">
                {selected && (
                  <>
                    <div className="bs-template-detail-heading">
                      <span className="bs-template-icon" aria-hidden="true">◇</span>
                      <div>
                        <span className="bs-template-category">{selected.category} · {selected.version}</span>
                        <h3>{selected.name}</h3>
                        <small>Dodano: {formatDate(selected.created_at)}</small>
                      </div>
                    </div>
                    <p>{selected.description || "Zaimportowany pakiet Business Studio."}</p>
                    {!selected.compatible && (
                      <p className="bs-template-unavailable" role="status">
                        Szablon nie jest zgodny z aktualnym Runtime lub modułami. Zapisany wpis pozostaje w katalogu.
                      </p>
                    )}
                    <section className="bs-template-scope" aria-label="Zakres szablonu">
                      <ul className="bs-template-stats-list">
                        <li><span>Encje</span><strong>{selected.entity_count}</strong></li>
                        <li><span>Strony</span><strong>{selected.page_count}</strong></li>
                        <li><span>Role</span><strong>{selected.role_count}</strong></li>
                        <li><span>Workflow</span><strong>{selected.workflow_count}</strong></li>
                      </ul>
                      <strong>Wersje modułów</strong>
                      <ul className="bs-template-module-pins">
                        {selected.module_versions.map((module) => (
                          <li key={`${module.id}@${module.version}`}><code>{module.id}@{module.version}</code></li>
                        ))}
                      </ul>
                    </section>
                    <label className="bs-template-name" htmlFor="bs-imported-template-project-name">
                      Nazwa nowego projektu
                      <input
                        id="bs-imported-template-project-name"
                        maxLength={120}
                        value={projectName}
                        onChange={(event) => setProjectName(event.target.value)}
                        disabled={creating}
                      />
                    </label>
                    {error && <p className="bs-error-message" role="alert">{error}</p>}
                    {confirmDelete ? (
                      <div className="bs-template-delete-confirm" role="alertdialog" aria-modal="true" aria-labelledby="bs-template-delete-title">
                        <strong id="bs-template-delete-title">Usunąć wpis „{selected.name}”?</strong>
                        <p>Usunięcie katalogu nie usuwa projektów utworzonych z tego szablonu.</p>
                        <div className="bs-dialog-actions">
                          <button type="button" onClick={() => setConfirmDelete(false)} disabled={deleting}>Anuluj</button>
                          <button type="button" className="bs-danger" onClick={() => void removeEntry()} disabled={deleting}>
                            {deleting ? "Usuwam…" : "Usuń wpis"}
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="bs-template-catalog-actions">
                        <button type="button" className="bs-danger" onClick={() => setConfirmDelete(true)} disabled={creating}>
                          Usuń z katalogu
                        </button>
                        <button type="button" className="bs-primary" onClick={() => void createProject()} disabled={!selected.compatible || !projectName.trim() || creating}>
                          {creating ? "Tworzę projekt…" : "Utwórz nowy projekt"}
                        </button>
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          )}

          <footer className="bs-template-footer">
            <p>Każdy projekt jest niezależną kopią. Zmiana lub usunięcie wpisu nie nadpisuje projektów.</p>
            <div className="bs-dialog-actions">
              <button type="button" onClick={onClose} disabled={creating || deleting}>Zamknij</button>
            </div>
          </footer>
        </section>
      </div>
      {showImport && (
        <TemplateCatalogImportDialog
          onClose={() => setShowImport(false)}
          onSaved={() => {
            setShowImport(false);
            setStatus("Pakiet zapisano w katalogu szablonów.");
            setReloadKey((key) => key + 1);
          }}
        />
      )}
    </>
  );
}

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "data nieznana" : new Intl.DateTimeFormat("pl-PL", { dateStyle: "medium" }).format(date);
}
