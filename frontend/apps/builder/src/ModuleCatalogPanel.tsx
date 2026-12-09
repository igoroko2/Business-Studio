import { useEffect, useMemo, useState } from "react";

import {
  fetchModuleCatalog,
  fetchModuleInstallPlan,
  filterModuleCatalog,
  type ModuleCatalogEntry,
  type ModuleInstallPlan,
} from "./modules";

export function ModuleCatalogPanel({
  initialCatalog,
}: {
  initialCatalog?: { runtime_version: string; modules: ModuleCatalogEntry[] };
}) {
  const [catalog, setCatalog] = useState(initialCatalog ?? null);
  const [loading, setLoading] = useState(!initialCatalog);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [reloadKey, setReloadKey] = useState(0);
  const [plan, setPlan] = useState<ModuleInstallPlan | null>(null);
  const [planFor, setPlanFor] = useState<string | null>(null);
  const [planBusy, setPlanBusy] = useState<string | null>(null);
  const [planError, setPlanError] = useState<{ key: string; message: string } | null>(null);

  useEffect(() => {
    if (initialCatalog) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    fetchModuleCatalog(controller.signal)
      .then(setCatalog)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : "Wystąpił błąd katalogu modułów.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [initialCatalog, reloadKey]);

  const modules = catalog?.modules ?? [];
  const categories = useMemo(
    () => [...new Set(modules.map(({ manifest }) => manifest.category))].sort(),
    [modules],
  );
  const filtered = useMemo(
    () => filterModuleCatalog(modules, query, category),
    [modules, query, category],
  );

  async function showPlan(entry: ModuleCatalogEntry) {
    const key = `${entry.manifest.id}@${entry.manifest.version}`;
    setPlanBusy(key);
    setPlanError(null);
    setPlanFor(key);
    setPlan(null);
    try {
      setPlan(await fetchModuleInstallPlan(entry.manifest.id, entry.manifest.version));
    } catch (reason) {
      setPlanError({
        key,
        message: reason instanceof Error ? reason.message : "Nie udało się przygotować planu.",
      });
    } finally {
      setPlanBusy(null);
    }
  }

  return (
    <section className="bs-module-catalog" aria-labelledby="bs-module-catalog-title">
      <header className="bs-module-catalog-header">
        <div>
          <p className="bs-eyebrow">BIBLIOTEKA PROJEKTU</p>
          <h1 id="bs-module-catalog-title">Moduły biznesowe</h1>
          <p>Przeglądaj zaufane moduły i sprawdzaj ich zgodność z Runtime.</p>
        </div>
        <div className="bs-module-runtime-badge">
          <span aria-hidden="true">●</span>
          Runtime {catalog?.runtime_version ?? "—"}
        </div>
      </header>

      <div className="bs-module-catalog-notice" role="note">
        <strong>Katalog i podgląd zależności</strong>
        <span>Instalacja modułów do projektu będzie dostępna po wdrożeniu kontroli zmian Blueprintu.</span>
      </div>

      {loading && <p className="bs-module-status" role="status">Wczytuję katalog modułów…</p>}
      {error && (
        <div className="bs-module-error" role="alert">
          <span>{error}</span>
          <button type="button" onClick={() => setReloadKey((key) => key + 1)}>Spróbuj ponownie</button>
        </div>
      )}

      {!loading && !error && modules.length === 0 && (
        <div className="bs-module-empty">
          <span className="bs-module-empty-icon" aria-hidden="true">◇</span>
          <h2>Brak gotowych modułów</h2>
          <p>Rejestr jest przygotowany, ale repozytorium nie zawiera jeszcze zweryfikowanego pakietu biznesowego.</p>
          <p className="bs-module-empty-next">Pierwszym modułem referencyjnym będzie CRM. Katalog nie pokazuje przykładowych atrap.</p>
        </div>
      )}

      {!loading && !error && modules.length > 0 && (
        <>
          <div className="bs-module-toolbar">
            <label>
              <span className="sr-only">Szukaj modułów</span>
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Szukaj po nazwie, opisie lub wersji…"
              />
            </label>
            <label>
              <span className="sr-only">Kategoria modułu</span>
              <select value={category} onChange={(event) => setCategory(event.target.value)}>
                <option value="all">Wszystkie kategorie</option>
                {categories.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
            </label>
            <span className="bs-module-count" aria-live="polite">
              {filtered.length} z {modules.length} modułów
            </span>
          </div>

          {filtered.length === 0 ? (
            <div className="bs-module-no-results" role="status">Brak modułów pasujących do wyszukiwania.</div>
          ) : (
            <div className="bs-module-grid">
              {filtered.map((entry) => {
                const { manifest } = entry;
                const key = `${manifest.id}@${manifest.version}`;
                const activePlan = planFor === key;
                return (
                  <article className="bs-module-card" key={key}>
                    <div className="bs-module-card-top">
                      <span className="bs-module-icon" aria-hidden="true">{iconFor(manifest.icon)}</span>
                      <div className="bs-module-card-heading">
                        <span className="bs-module-category">{manifest.category}</span>
                        <h2>{manifest.name}</h2>
                        <code>{manifest.id}</code>
                      </div>
                      <span className="bs-module-version">v{manifest.version}</span>
                    </div>
                    <p className="bs-module-description">{manifest.description || "Brak opisu modułu."}</p>
                    <div className="bs-module-stats" aria-label="Zakres modułu">
                      <span>{manifest.exports.entities.length} encji</span>
                      <span>{manifest.exports.pages.length} stron</span>
                      <span>{manifest.exports.workflows.length} workflow</span>
                    </div>
                    <div className={`bs-module-availability${entry.installable ? " is-ready" : " is-unavailable"}`}>
                      <span aria-hidden="true">{entry.installable ? "✓" : "!"}</span>
                      <span>
                        {entry.installable
                          ? `Runtime ${manifest.compatibility.min_version}${manifest.compatibility.max_version ? `–${manifest.compatibility.max_version}` : "+"}`
                          : entry.unavailable_reason ?? "Moduł niedostępny."}
                      </span>
                    </div>
                    {manifest.dependencies.length > 0 && (
                      <p className="bs-module-dependencies">
                        Zależności: {manifest.dependencies.map(({ id, version }) => `${id}@${version}`).join(", ")}
                      </p>
                    )}
                    <button
                      type="button"
                      className="bs-module-plan-button"
                      disabled={!entry.installable || planBusy === key}
                      onClick={() => void showPlan(entry)}
                    >
                      {planBusy === key ? "Sprawdzam…" : activePlan ? "Odśwież plan" : "Sprawdź plan"}
                    </button>
                    {activePlan && plan && (
                      <div className="bs-module-plan" role="status">
                        <strong>Kolejność instalacji</strong>
                        <ol>{plan.install_order.map((item) => <li key={`${item.id}@${item.version}`}>{item.id} <code>{item.version}</code></li>)}</ol>
                        <small>To podgląd. Nie zmienia projektu ani danych.</small>
                      </div>
                    )}
                    {activePlan && planError?.key === key && (
                      <p className="bs-module-plan-error" role="alert">{planError.message}</p>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </>
      )}
    </section>
  );
}

function iconFor(icon: string): string {
  const icons: Record<string, string> = {
    box: "◇",
    users: "♙",
    briefcase: "▣",
    chart: "▥",
    calendar: "▦",
    inventory: "◫",
    file: "▤",
  };
  return icons[icon] ?? "◇";
}
