import { useEffect, useMemo, useState } from "react";

import { ImportedTemplateCatalogDialog } from "./ImportedTemplateCatalogDialog";

import {
  fetchProjectTemplatePlan,
  fetchProjectTemplates,
  type ProjectTemplateCatalog,
  type ProjectTemplateEntry,
  type ProjectTemplatePlan,
} from "./templates";

interface Props {
  initialCatalog?: ProjectTemplateCatalog;
  initialPlan?: ProjectTemplatePlan;
  onClose: () => void;
  onCreate: (templateId: string, version: string, projectName: string) => Promise<void>;
  onCreateImported: (templateId: string, projectName: string) => Promise<void>;
}

export function TemplateLibraryDialog({ initialCatalog, initialPlan, onClose, onCreate, onCreateImported }: Props) {
  const [catalog, setCatalog] = useState(initialCatalog ?? null);
  const [loading, setLoading] = useState(!initialCatalog);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [selectedKey, setSelectedKey] = useState(() => {
    const first = initialCatalog?.templates.find((template) => template.installable) ?? initialCatalog?.templates[0];
    return first ? keyFor(first) : "";
  });
  const [plan, setPlan] = useState(initialPlan ?? null);
  const [planKey, setPlanKey] = useState(initialPlan ? `${initialPlan.template_id}@${initialPlan.template_version}` : "");
  const [planLoading, setPlanLoading] = useState(false);
  const [planError, setPlanError] = useState<string | null>(null);
  const [projectName, setProjectName] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [showImportedCatalog, setShowImportedCatalog] = useState(false);

  useEffect(() => {
    if (initialCatalog) return;
    const controller = new AbortController();
    setLoading(true);
    setCatalogError(null);
    fetchProjectTemplates(controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setCatalog(result);
        const first = result.templates.find((template) => template.installable) ?? result.templates[0];
        setSelectedKey(first ? keyFor(first) : "");
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setCatalogError(error instanceof Error ? error.message : "Nie udało się wczytać szablonów.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [initialCatalog, reloadKey]);

  const selected = useMemo(
    () => catalog?.templates.find((template) => keyFor(template) === selectedKey) ?? null,
    [catalog, selectedKey],
  );

  useEffect(() => {
    if (!selected || !selected.installable) {
      setPlan(null);
      setPlanKey("");
      setPlanLoading(false);
      setPlanError(null);
      setProjectName("");
      return;
    }
    setProjectName(selected.manifest.name);
    setCreateError(null);
    if (initialPlan && initialPlan.template_id === selected.manifest.id && initialPlan.template_version === selected.manifest.version) {
      setPlan(initialPlan);
      setPlanKey(keyFor(selected));
      setPlanLoading(false);
      setPlanError(null);
      return;
    }
    const controller = new AbortController();
    setPlan(null);
    setPlanKey("");
    setPlanError(null);
    setPlanLoading(true);
    fetchProjectTemplatePlan(selected.manifest.id, selected.manifest.version, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) {
          setPlan(result);
          setPlanKey(keyFor(selected));
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setPlanError(error instanceof Error ? error.message : "Nie udało się wczytać zakresu szablonu.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setPlanLoading(false);
      });
    return () => controller.abort();
  }, [selected, initialPlan]);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !creating && !showImportedCatalog) onClose();
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [creating, onClose, showImportedCatalog]);

  async function submit() {
    if (!selected || !plan || planKey !== selectedKey || !projectName.trim() || creating) return;
    setCreating(true);
    setCreateError(null);
    try {
      await onCreate(selected.manifest.id, selected.manifest.version, projectName.trim());
    } catch (error) {
      setCreateError(error instanceof Error ? error.message : "Nie udało się utworzyć projektu.");
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="bs-dialog-backdrop">
      <section className="bs-dialog bs-template-dialog" role="dialog" aria-modal="true" aria-labelledby="bs-template-title">
        <header className="bs-template-header">
          <div>
            <p className="bs-eyebrow">BIBLIOTEKA PROJEKTÓW</p>
            <h2 id="bs-template-title">Utwórz projekt z szablonu</h2>
            <p>Wybierz sprawdzony punkt wyjścia i przejrzyj jego zakres przed utworzeniem.</p>
          </div>
          <div className="bs-template-header-actions">
            <button type="button" onClick={() => setShowImportedCatalog(true)} disabled={creating}>Moje szablony</button>
            <button type="button" onClick={onClose} disabled={creating} aria-label="Zamknij bibliotekę szablonów">×</button>
          </div>
        </header>

        {loading && <p role="status">Wczytuję bibliotekę szablonów…</p>}
        {catalogError && (
          <div className="bs-template-fetch-error" role="alert">
            <p>{catalogError}</p>
            <button type="button" onClick={() => setReloadKey((key) => key + 1)}>Spróbuj ponownie</button>
          </div>
        )}
        {!loading && !catalogError && catalog?.templates.length === 0 && (
          <div className="bs-template-empty">
            <strong>Brak dostępnych szablonów</strong>
            <p>Gdy pojawi się zatwierdzony szablon, będzie można utworzyć z niego nowy projekt.</p>
          </div>
        )}

        {!loading && !catalogError && catalog && catalog.templates.length > 0 && (
          <div className="bs-template-layout">
            <div className="bs-template-list" aria-label="Dostępne szablony">
              {catalog.templates.map((template) => (
                <TemplateCard
                  key={keyFor(template)}
                  template={template}
                  selected={keyFor(template) === selectedKey}
                  onSelect={() => setSelectedKey(keyFor(template))}
                />
              ))}
            </div>

            <div className="bs-template-detail">
              {selected ? (
                <>
                  <div className="bs-template-detail-heading">
                    <span className="bs-template-icon" aria-hidden="true">{iconFor(selected.manifest.icon)}</span>
                    <div>
                      <span className="bs-template-category">{selected.manifest.category}</span>
                      <h3>{selected.manifest.name}</h3>
                      <code>{selected.manifest.id}@{selected.manifest.version}</code>
                    </div>
                  </div>
                  <p>{selected.manifest.description || "Gotowy punkt wyjścia do nowego projektu."}</p>
                  {!selected.installable && (
                    <p className="bs-template-unavailable" role="status">
                      Szablon jest chwilowo niedostępny: {selected.unavailable_reason ?? "brak wymaganej zależności"}
                    </p>
                  )}
                  {selected.installable && (
                    <>
                      <label className="bs-template-name" htmlFor="bs-template-project-name">
                        Nazwa nowego projektu
                        <input
                          id="bs-template-project-name"
                          autoFocus
                          maxLength={120}
                          value={projectName}
                          onChange={(event) => setProjectName(event.target.value)}
                        />
                      </label>
                      {planLoading && <p role="status">Sprawdzam zależności szablonu…</p>}
                      {planError && <p className="bs-error-message" role="alert">{planError}</p>}
                      {plan && planKey === selectedKey && <TemplateScope entry={selected} plan={plan} />}
                    </>
                  )}
                  {createError && <p className="bs-error-message" role="alert">{createError}</p>}
                </>
              ) : (
                <p>Wybierz szablon, aby zobaczyć jego zawartość.</p>
              )}
            </div>
          </div>
        )}

        <footer className="bs-template-footer">
          <p>Tworzony jest nowy szkic. Szablon nie kopiuje rekordów ani sekretów i nie zmienia wdrożonych aplikacji.</p>
          <div className="bs-dialog-actions">
            <button type="button" onClick={onClose} disabled={creating}>Anuluj</button>
            <button
              type="button"
              className="bs-primary"
              disabled={!selected?.installable || !plan || planKey !== selectedKey || planLoading || !projectName.trim() || creating}
              onClick={() => void submit()}
            >
              {creating ? "Tworzę projekt…" : "Utwórz projekt"}
            </button>
          </div>
        </footer>
      </section>
      {showImportedCatalog && (
        <ImportedTemplateCatalogDialog
          onClose={() => setShowImportedCatalog(false)}
          onCreate={onCreateImported}
        />
      )}
    </div>
  );
}

function TemplateCard({ template, selected, onSelect }: {
  template: ProjectTemplateEntry;
  selected: boolean;
  onSelect: () => void;
}) {
  const { manifest } = template;
  return (
    <button
      type="button"
      className={`bs-template-card${selected ? " is-selected" : ""}`}
      aria-pressed={selected}
      onClick={onSelect}
    >
      <span className="bs-template-icon" aria-hidden="true">{iconFor(manifest.icon)}</span>
      <span className="bs-template-card-copy">
        <strong>{manifest.name}</strong>
        <small>{manifest.description}</small>
        <span className="bs-template-stats">{template.module_count} moduł · {template.entity_count} encji · {template.page_count} stron</span>
        {!template.installable && <span className="bs-template-unavailable">Niedostępny</span>}
      </span>
    </button>
  );
}

function TemplateScope({ entry, plan }: { entry: ProjectTemplateEntry; plan: ProjectTemplatePlan }) {
  return (
    <section className="bs-template-scope" aria-labelledby="bs-template-scope-title">
      <h4 id="bs-template-scope-title">Zakres projektu</h4>
      <ul className="bs-template-stats-list">
        <li><span>Moduły</span><strong>{entry.module_count}</strong></li>
        <li><span>Encje</span><strong>{entry.entity_count}</strong></li>
        <li><span>Strony</span><strong>{entry.page_count}</strong></li>
        <li><span>Role</span><strong>{entry.role_count}</strong></li>
        <li><span>Workflow</span><strong>{entry.workflow_count}</strong></li>
      </ul>
      <strong>Wersje modułów</strong>
      <ul className="bs-template-module-pins">
        {plan.modules.map((module) => <li key={`${module.id}@${module.version}`}><code>{module.id}@{module.version}</code></li>)}
      </ul>
      <details className="bs-template-included-items">
        <summary>Elementy szablonu</summary>
        <strong>Encje</strong>
        <ul>{plan.entities.map((entity) => <li key={entity}><code>{entity}</code></li>)}</ul>
        <strong>Strony</strong>
        <ul>{plan.pages.map((page) => <li key={page.id}>{page.title}</li>)}</ul>
        <strong>Role</strong>
        <ul>{plan.roles.map((role) => <li key={role.name}>{role.label}</li>)}</ul>
      </details>
      <p>Utworzenie nie zmienia istniejących projektów ani danych.</p>
    </section>
  );
}

function keyFor(template: ProjectTemplateEntry): string {
  return `${template.manifest.id}@${template.manifest.version}`;
}

function iconFor(icon: string): string {
  const icons: Record<string, string> = { box: "◇", users: "♙", briefcase: "▣", chart: "▥", calendar: "▦", inventory: "◫", file: "▤" };
  return icons[icon] ?? "◇";
}
