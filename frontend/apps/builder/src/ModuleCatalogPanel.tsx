import { useEffect, useMemo, useState } from "react";

import {
  fetchModuleCatalog,
  fetchModuleActivationPlan,
  fetchModuleDetachPlan,
  fetchModuleInstallPlan,
  fetchModuleUpgradePlan,
  filterModuleCatalog,
  type ModuleCatalogEntry,
  type ModuleInstallConfiguration,
  type ModuleInstallPlan,
  type ModuleActivationPlan,
  type ModuleDetachPlan,
  type ModuleManifest,
  type ModuleUpgradePlan,
} from "./modules";
import type { BlueprintModule } from "@business-studio/renderer";

type ModuleCatalogPanelProps = {
  initialCatalog?: { runtime_version: string; modules: ModuleCatalogEntry[] };
  activeProject?: { id: string; name: string; revision: number } | null;
  installedModules?: BlueprintModule[];
  canInstall?: boolean;
  onInstall?: (
    moduleId: string,
    version: string,
    configuration: ModuleInstallConfiguration,
  ) => Promise<boolean>;
  onUpgrade?: (moduleId: string, version: string, expectedRevision: number) => Promise<void>;
  onConfigure?: (
    moduleId: string,
    configuration: Record<string, string | number | boolean | null>,
    expectedRevision: number,
  ) => Promise<void>;
  onActivation?: (
    moduleId: string,
    enabled: boolean,
    expectedRevision: number,
  ) => Promise<void>;
  onDetach?: (moduleId: string, expectedRevision: number) => Promise<void>;
};

type ModuleCatalogPanelStateProps = Omit<ModuleCatalogPanelProps, "initialCatalog"> & {
  catalog: { runtime_version: string; modules: ModuleCatalogEntry[] } | null;
  loading: boolean;
  catalogError: string | null;
  onRetry: () => void;
};

export function moduleCatalogProjectKey(projectId: string | null | undefined): string {
  return projectId === null || projectId === undefined ? "project:none" : "project:" + projectId;
}

export function ModuleCatalogPanel(props: ModuleCatalogPanelProps) {
  const { initialCatalog } = props;
  const [catalog, setCatalog] = useState(initialCatalog ?? null);
  const [loading, setLoading] = useState(!initialCatalog);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (initialCatalog) {
      setCatalog(initialCatalog);
      setLoading(false);
      setCatalogError(null);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setCatalogError(null);
    fetchModuleCatalog(controller.signal)
      .then(setCatalog)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setCatalogError(reason instanceof Error ? reason.message : "Wystąpił błąd katalogu modułów.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [initialCatalog, reloadKey]);

  return (
    <ModuleCatalogPanelState
      key={moduleCatalogProjectKey(props.activeProject?.id)}
      {...props}
      catalog={catalog}
      loading={loading}
      catalogError={catalogError}
      onRetry={() => setReloadKey((key) => key + 1)}
    />
  );
}

function ModuleCatalogPanelState({
  activeProject,
  installedModules = [],
  canInstall = false,
  onInstall,
  onUpgrade,
  onConfigure,
  onActivation,
  onDetach,
  catalog,
  loading,
  catalogError,
  onRetry,
}: ModuleCatalogPanelStateProps) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [plan, setPlan] = useState<ModuleInstallPlan | null>(null);
  const [planFor, setPlanFor] = useState<string | null>(null);
  const [planBusy, setPlanBusy] = useState<string | null>(null);
  const [planError, setPlanError] = useState<{ key: string; message: string } | null>(null);
  const [configurationDraft, setConfigurationDraft] = useState<Record<string, Record<string, string>>>({});
  const [installBusy, setInstallBusy] = useState<string | null>(null);
  const [installError, setInstallError] = useState<{ key: string; message: string } | null>(null);
  const [installMessage, setInstallMessage] = useState<{ key: string; message: string } | null>(null);
  const [upgradePlan, setUpgradePlan] = useState<ModuleUpgradePlan | null>(null);
  const [upgradeFor, setUpgradeFor] = useState<string | null>(null);
  const [upgradeBusy, setUpgradeBusy] = useState<string | null>(null);
  const [upgradeError, setUpgradeError] = useState<{ key: string; message: string } | null>(null);
  const [upgradeMessage, setUpgradeMessage] = useState<{ key: string; message: string } | null>(null);
  const [confirmUpgrade, setConfirmUpgrade] = useState(false);
  const [configurationFor, setConfigurationFor] = useState<string | null>(null);
  const [configurationBusy, setConfigurationBusy] = useState<string | null>(null);
  const [configurationError, setConfigurationError] = useState<{ key: string; message: string } | null>(null);
  const [configurationMessage, setConfigurationMessage] = useState<{ key: string; message: string } | null>(null);
  const [activationPlan, setActivationPlan] = useState<ModuleActivationPlan | null>(null);
  const [activationFor, setActivationFor] = useState<string | null>(null);
  const [activationBusy, setActivationBusy] = useState<string | null>(null);
  const [activationError, setActivationError] = useState<{ key: string; message: string } | null>(null);
  const [activationMessage, setActivationMessage] = useState<{ key: string; message: string } | null>(null);
  const [confirmActivation, setConfirmActivation] = useState(false);
  const [detachPlan, setDetachPlan] = useState<ModuleDetachPlan | null>(null);
  const [detachFor, setDetachFor] = useState<string | null>(null);
  const [detachBusy, setDetachBusy] = useState<string | null>(null);
  const [detachError, setDetachError] = useState<{ key: string; message: string } | null>(null);
  const [detachMessage, setDetachMessage] = useState<{ key: string; message: string } | null>(null);
  const [confirmDetach, setConfirmDetach] = useState(false);

  const modules = catalog?.modules ?? [];
  const categories = useMemo(
    () => [...new Set(modules.map(({ manifest }) => manifest.category))].sort(),
    [modules],
  );
  const filtered = useMemo(
    () => filterModuleCatalog(modules, query, category),
    [modules, query, category],
  );
  const newestVersionById = useMemo(() => {
    const newest = new Map<string, string>();
    for (const { manifest } of modules) {
      const current = newest.get(manifest.id);
      if (!current || compareVersions(manifest.version, current) > 0) {
        newest.set(manifest.id, manifest.version);
      }
    }
    return newest;
  }, [modules]);

  async function showPlan(entry: ModuleCatalogEntry) {
    const key = `${entry.manifest.id}@${entry.manifest.version}`;
    setPlanBusy(key);
    setPlanError(null);
    setInstallError(null);
    setInstallMessage(null);
    setUpgradeFor(null);
    setUpgradePlan(null);
    setUpgradeError(null);
    setUpgradeMessage(null);
    setConfirmUpgrade(false);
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

  async function showUpgradePlan(entry: ModuleCatalogEntry) {
    if (!activeProject) return;
    const key = `${entry.manifest.id}@${entry.manifest.version}`;
    setUpgradeBusy(key);
    setUpgradeError(null);
    setUpgradeMessage(null);
    setInstallError(null);
    setInstallMessage(null);
    setPlanFor(null);
    setPlan(null);
    setUpgradeFor(key);
    setUpgradePlan(null);
    setConfirmUpgrade(false);
    try {
      setUpgradePlan(await fetchModuleUpgradePlan(
        activeProject.id,
        entry.manifest.id,
        entry.manifest.version,
      ));
    } catch (reason) {
      setUpgradeError({
        key,
        message: reason instanceof Error ? reason.message : "Nie udało się przygotować aktualizacji.",
      });
    } finally {
      setUpgradeBusy(null);
    }
  }

  async function showActivationPlan(entry: ModuleCatalogEntry, enabled: boolean) {
    if (!activeProject) return;
    const key = `${entry.manifest.id}@${entry.manifest.version}`;
    setActivationBusy(key);
    setActivationError(null);
    setActivationMessage(null);
    setActivationPlan(null);
    setActivationFor(key);
    setConfirmActivation(false);
    try {
      setActivationPlan(await fetchModuleActivationPlan(
        activeProject.id,
        entry.manifest.id,
        enabled,
      ));
    } catch (reason) {
      setActivationError({
        key,
        message: reason instanceof Error ? reason.message : "Nie udało się przygotować zmiany modułu.",
      });
    } finally {
      setActivationBusy(null);
    }
  }

  async function applyActivation(entry: ModuleCatalogEntry, selectedPlan: ModuleActivationPlan) {
    if (!activeProject || !onActivation || !confirmActivation) return;
    const key = `${entry.manifest.id}@${entry.manifest.version}`;
    setActivationBusy(key);
    setActivationError(null);
    setActivationMessage(null);
    try {
      await onActivation(
        entry.manifest.id,
        selectedPlan.activation.enabled,
        selectedPlan.project_revision,
      );
      setActivationMessage({
        key,
        message: selectedPlan.activation.enabled
          ? "Moduł włączono w zapisanym szkicu."
          : "Moduł wyłączono w szkicu; definicje i dane encji pozostały zachowane.",
      });
      setActivationFor(null);
      setActivationPlan(null);
    } catch (reason) {
      setActivationError({
        key,
        message: reason instanceof Error ? reason.message : "Nie udało się zmienić stanu modułu.",
      });
    } finally {
      setActivationBusy(null);
    }
  }

  async function showDetachPlan(entry: ModuleCatalogEntry) {
    if (!activeProject) return;
    const key = `${entry.manifest.id}@${entry.manifest.version}`;
    setDetachBusy(key);
    setDetachError(null);
    setDetachMessage(null);
    setActivationFor(null);
    setActivationPlan(null);
    setDetachFor(key);
    setDetachPlan(null);
    setConfirmDetach(false);
    try {
      setDetachPlan(await fetchModuleDetachPlan(activeProject.id, entry.manifest.id));
    } catch (reason) {
      setDetachError({
        key,
        message: reason instanceof Error ? reason.message : "Nie udało się przygotować odłączenia modułu.",
      });
    } finally {
      setDetachBusy(null);
    }
  }

  async function applyDetach(entry: ModuleCatalogEntry, selectedPlan: ModuleDetachPlan) {
    if (!activeProject || !onDetach || !confirmDetach) return;
    const key = `${entry.manifest.id}@${entry.manifest.version}`;
    setDetachBusy(key);
    setDetachError(null);
    setDetachMessage(null);
    try {
      await onDetach(entry.manifest.id, selectedPlan.project_revision);
      setDetachMessage({
        key,
        message: "Moduł odłączono. Jego elementy i dane pozostają w projekcie, ale nie będą już aktualizowane z katalogu.",
      });
      setDetachFor(null);
      setDetachPlan(null);
    } catch (reason) {
      setDetachError({
        key,
        message: reason instanceof Error ? reason.message : "Nie udało się odłączyć modułu.",
      });
    } finally {
      setDetachBusy(null);
    }
  }

  async function applyUpgrade(entry: ModuleCatalogEntry, selectedPlan: ModuleUpgradePlan) {
    if (!activeProject || !onUpgrade || !confirmUpgrade) return;
    const key = `${entry.manifest.id}@${entry.manifest.version}`;
    setUpgradeBusy(key);
    setUpgradeError(null);
    setUpgradeMessage(null);
    try {
      await onUpgrade(entry.manifest.id, entry.manifest.version, selectedPlan.project_revision);
      setUpgradeMessage({ key, message: "Moduł zaktualizowano w zapisanym szkicu projektu." });
      setUpgradeFor(null);
      setUpgradePlan(null);
    } catch (reason) {
      setUpgradeError({
        key,
        message: reason instanceof Error ? reason.message : "Nie udało się zaktualizować modułu.",
      });
    } finally {
      setUpgradeBusy(null);
    }
  }

  async function installSelected(entry: ModuleCatalogEntry, selectedPlan: ModuleInstallPlan) {
    if (!activeProject || !onInstall) return;
    const key = `${entry.manifest.id}@${entry.manifest.version}`;
    const configuration: ModuleInstallConfiguration = {};
    setInstallError(null);
    setInstallMessage(null);
    try {
      Object.assign(configuration, installConfiguration(
        selectedPlan,
        modules.map(({ manifest }) => manifest),
        installedModules,
        configurationDraft,
      ));
    } catch (reason) {
      setInstallError({
        key,
        message: reason instanceof Error ? reason.message : "Nie udało się dodać modułu.",
      });
      return;
    }
    setInstallBusy(key);
    try {
      const installed = await onInstall(entry.manifest.id, entry.manifest.version, configuration);
      setInstallMessage({
        key,
        message: installed
          ? "Moduł został dodany do szkicu jako nowa rewizja."
          : "Moduł był już zainstalowany w tej wersji.",
      });
    } catch (reason) {
      setInstallError({
        key,
        message: reason instanceof Error ? reason.message : "Nie udało się dodać modułu.",
      });
    } finally {
      setInstallBusy(null);
    }
  }

  function openConfiguration(entry: ModuleCatalogEntry, pinned: BlueprintModule) {
    const values = Object.fromEntries(
      Object.entries(entry.manifest.configuration).map(([name, field]) => {
        const current = pinned.configuration[name];
        return [name, current === undefined ? (field.default === null ? "" : String(field.default)) : String(current)];
      }),
    );
    setConfigurationDraft((current) => ({ ...current, [entry.manifest.id]: values }));
    setConfigurationError(null);
    setConfigurationMessage(null);
    setConfigurationFor(`${entry.manifest.id}@${entry.manifest.version}`);
  }

  async function saveConfiguration(entry: ModuleCatalogEntry) {
    if (!activeProject || !onConfigure) return;
    const key = `${entry.manifest.id}@${entry.manifest.version}`;
    setConfigurationBusy(key);
    setConfigurationError(null);
    setConfigurationMessage(null);
    try {
      const values = parseConfigurationDraft(
        entry.manifest,
        configurationDraft[entry.manifest.id] ?? {},
      );
      await onConfigure(entry.manifest.id, values, activeProject.revision);
      setConfigurationMessage({ key, message: "Konfigurację zapisano jako nową rewizję szkicu." });
    } catch (reason) {
      setConfigurationError({
        key,
        message: reason instanceof Error ? reason.message : "Nie udało się zapisać konfiguracji.",
      });
    } finally {
      setConfigurationBusy(null);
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
        <span>
          {activeProject
            ? `Projekt: ${activeProject.name} · rewizja ${activeProject.revision}. Instalacja tworzy nową rewizję szkicu.`
            : "Otwórz lub utwórz zapisany projekt, aby dodać do niego moduł."}
        </span>
      </div>

      {loading && <p className="bs-module-status" role="status">Wczytuję katalog modułów…</p>}
      {catalogError && (
        <div className="bs-module-error" role="alert">
          <span>{catalogError}</span>
          <button type="button" onClick={onRetry}>Spróbuj ponownie</button>
        </div>
      )}

      {!loading && !catalogError && modules.length === 0 && (
        <div className="bs-module-empty">
          <span className="bs-module-empty-icon" aria-hidden="true">◇</span>
          <h2>Brak gotowych modułów</h2>
          <p>Rejestr jest przygotowany, ale repozytorium nie zawiera jeszcze zweryfikowanego pakietu biznesowego.</p>
          <p className="bs-module-empty-next">Katalog nie pokazuje przykładowych atrap. Dodaj zaufany manifest modułu, aby udostępnić go projektom.</p>
        </div>
      )}

      {!loading && !catalogError && modules.length > 0 && (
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
                const pinned = installedModules.find((item) => item.id === manifest.id);
                const alreadyInstalled = pinned?.version === manifest.version;
                const isUpgradeCandidate = Boolean(
                  pinned
                  && !alreadyInstalled
                  && newestVersionById.get(manifest.id) === manifest.version
                  && compareVersions(manifest.version, pinned.version) > 0,
                );
                const activeUpgrade = upgradeFor === key;
                const planModules = activePlan && plan
                  ? plan.install_order.map((reference) => modules.find(({ manifest: item }) =>
                    item.id === reference.id && item.version === reference.version,
                  )?.manifest).filter((item) => item !== undefined)
                  : [];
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
                      <div className="bs-module-plan">
                        <strong>Zakres instalacji</strong>
                        <ol>{plan.install_order.map((item) => <li key={`${item.id}@${item.version}`}>{item.id} <code>{item.version}</code></li>)}</ol>
                        <small>Dodanie zmienia tylko zapisany szkic Blueprintu. Nie uruchamia migracji ani nie zmienia wdrożonych aplikacji.</small>
                        {planModules.filter((item) => !installedModules.some((pin) => pin.id === item.id && pin.version === item.version)).map((item) => (
                          <fieldset className="bs-module-config" key={`${item.id}@${item.version}`}>
                            <legend>Konfiguracja · {item.name}</legend>
                            {Object.entries(item.configuration).length === 0
                              ? <p>Ten moduł nie wymaga konfiguracji.</p>
                              : Object.entries(item.configuration).map(([name, field]) => {
                                const draftValue = configurationDraft[item.id]?.[name];
                                const displayed = draftValue ?? (field.default === null ? "" : String(field.default));
                                return (
                                  <label key={name}>
                                    <span>{field.label}{field.required ? " *" : ""}</span>
                                    {field.type === "enum" ? (
                                      <select
                                        value={displayed}
                                        required={field.required}
                                        onChange={(event) => updateConfigValue(item.id, name, event.target.value)}
                                      >
                                        <option value="">Wybierz…</option>
                                        {field.options.map((option) => <option key={option} value={option}>{option}</option>)}
                                      </select>
                                    ) : field.type === "boolean" ? (
                                      <select
                                        value={displayed}
                                        required={field.required}
                                        onChange={(event) => updateConfigValue(item.id, name, event.target.value)}
                                      >
                                        <option value="">Wybierz…</option>
                                        <option value="true">Tak</option>
                                        <option value="false">Nie</option>
                                      </select>
                                    ) : (
                                      <input
                                        type={field.type === "date" ? "date" : field.type === "integer" || field.type === "decimal" ? "number" : "text"}
                                        step={field.type === "decimal" ? "any" : undefined}
                                        min={field.min ?? undefined}
                                        max={field.max ?? undefined}
                                        maxLength={field.max_length ?? undefined}
                                        value={displayed}
                                        required={field.required}
                                        onChange={(event) => updateConfigValue(item.id, name, event.target.value)}
                                      />
                                    )}
                                  </label>
                                );
                              })}
                          </fieldset>
                        ))}
                        <button
                          type="button"
                          className="bs-module-plan-button"
                          disabled={!canInstall || !activeProject || !onInstall || installBusy === key || alreadyInstalled || Boolean(pinned)}
                          onClick={() => void installSelected(entry, plan)}
                        >
                          {installBusy === key ? "Instaluję…" : alreadyInstalled ? "Zainstalowany" : pinned ? `Przypięto ${pinned.version}` : "Dodaj moduł do projektu"}
                        </button>
                        {!canInstall && activeProject && <small>Rozwiąż konflikt wersji projektu przed instalacją.</small>}
                        {!activeProject && <small>Instalacja jest dostępna po zapisaniu projektu.</small>}
                        {installError?.key === key && <p className="bs-module-plan-error" role="alert">{installError.message}</p>}
                        {installMessage?.key === key && <p className="bs-module-installed" role="status">{installMessage.message}</p>}
                      </div>
                    )}
                    {pinned && isUpgradeCandidate && (
                      <button
                        type="button"
                        className="bs-module-plan-button"
                        disabled={!entry.installable || !canInstall || !activeProject || !onUpgrade || upgradeBusy === key}
                        onClick={() => void showUpgradePlan(entry)}
                      >
                        {upgradeBusy === key
                          ? upgradePlan ? "Aktualizuję…" : "Sprawdzam…"
                          : activeUpgrade ? "Odśwież plan aktualizacji" : `Aktualizuj z ${pinned.version}`}
                      </button>
                    )}
                    {activeUpgrade && upgradePlan && (
                      <div className="bs-module-plan" aria-label="Plan aktualizacji modułu">
                        <strong>Plan aktualizacji · {upgradePlan.upgrade.from_version} → {upgradePlan.upgrade.to_version}</strong>
                        <small>Aktualizacja zapisze nową rewizję szkicu. Nie zmienia teraz baz danych, wydań ani wdrożeń; publikacja może wymagać osobnej migracji.</small>
                        <UpgradeChangeList title="Dodane" changes={upgradePlan.upgrade.added} />
                        <UpgradeChangeList title="Zmienione" changes={upgradePlan.upgrade.updated} />
                        <UpgradeChangeList title="Usuwane" changes={upgradePlan.upgrade.removed} />
                        <PreservedCustomizationList changes={upgradePlan.upgrade.preserved_customizations} />
                        <label className="bs-module-upgrade-confirm">
                          <input
                            type="checkbox"
                            checked={confirmUpgrade}
                            onChange={(event) => setConfirmUpgrade(event.target.checked)}
                          />
                          <span>Przejrzałem zakres i zatwierdzam aktualizację szkicu.</span>
                        </label>
                        <button
                          type="button"
                          className="bs-module-plan-button"
                          disabled={!confirmUpgrade || !canInstall || upgradeBusy === key}
                          onClick={() => void applyUpgrade(entry, upgradePlan)}
                        >
                          {upgradeBusy === key ? "Aktualizuję…" : "Zastosuj aktualizację"}
                        </button>
                      </div>
                    )}
                    {pinned?.version === manifest.version && Object.keys(manifest.configuration).length > 0 && (
                      <>
                        <button
                          type="button"
                          className="bs-module-plan-button"
                          disabled={!canInstall || !activeProject || !onConfigure || configurationBusy === key}
                          onClick={() => openConfiguration(entry, pinned)}
                        >
                          {configurationFor === key ? "Odśwież ustawienia" : "Konfiguruj moduł"}
                        </button>
                        {configurationFor === key && (
                          <div className="bs-module-plan" aria-label="Konfiguracja przypiętego modułu">
                            <strong>Ustawienia modułu</strong>
                            <small>Powiązane ustawienia trafiają do zwykłych właściwości Blueprintu i są renderowane przez Runtime. Ustawienia bez jawnego powiązania pozostają zapisane, ale nie zmieniają działania aplikacji.</small>
                            <ConfigurationFields
                              manifest={manifest}
                              values={configurationDraft[manifest.id] ?? {}}
                              onChange={(name, value) => updateConfigValue(manifest.id, name, value)}
                            />
                            <div className="bs-module-config-actions">
                              <button type="button" className="bs-module-plan-button" onClick={() => setConfigurationFor(null)}>
                                Anuluj
                              </button>
                              <button
                                type="button"
                                className="bs-module-plan-button"
                                disabled={!canInstall || configurationBusy === key}
                                onClick={() => void saveConfiguration(entry)}
                              >
                                {configurationBusy === key ? "Zapisuję…" : "Zapisz konfigurację"}
                              </button>
                            </div>
                          </div>
                        )}
                      </>
                    )}
                    {pinned?.version === manifest.version && (
                      <>
                        <p className="bs-module-availability is-ready" role="status">
                          Runtime: {pinned.enabled === false ? "moduł wyłączony" : "moduł aktywny"}
                        </p>
                        <button
                          type="button"
                          className="bs-module-plan-button"
                          disabled={!canInstall || !activeProject || !onActivation || activationBusy === key}
                          onClick={() => void showActivationPlan(entry, pinned.enabled === false)}
                        >
                          {activationBusy === key
                            ? activationPlan ? "Zmieniam…" : "Sprawdzam wpływ…"
                            : activationFor === key
                              ? "Odśwież plan stanu"
                              : pinned.enabled === false ? "Włącz moduł" : "Wyłącz moduł"}
                        </button>
                        {activationFor === key && activationPlan && (
                          <div className="bs-module-plan" aria-label="Plan zmiany stanu modułu">
                            <strong>{activationPlan.activation.enabled ? "Plan włączenia" : "Plan wyłączenia"}</strong>
                            <ul>
                              {Object.entries(activationPlan.activation.contributions ?? {}).map(([kind, identifiers]) => (
                                <li key={kind}>{kind}: {identifiers.length ? identifiers.join(", ") : "brak"}</li>
                              ))}
                            </ul>
                            <small>
                              Zmiana zapisze nową rewizję szkicu. Runtime ukryje wkłady modułu; wyłączenie zachowa definicje encji, tabele i istniejące rekordy. Nie zmienia wdrożonych wydań.
                            </small>
                            {activationPlan.activation.retained_entities.length > 0 && (
                              <p>Dane zachowane dla encji: {activationPlan.activation.retained_entities.join(", ")}.</p>
                            )}
                            {activationPlan.activation.requires_confirmation && (
                              <label className="bs-module-upgrade-confirm">
                                <input
                                  type="checkbox"
                                  checked={confirmActivation}
                                  onChange={(event) => setConfirmActivation(event.target.checked)}
                                />
                                <span>Przejrzałem zakres i zatwierdzam zmianę stanu modułu.</span>
                              </label>
                            )}
                            <button
                              type="button"
                              className="bs-module-plan-button"
                              disabled={!canInstall || activationBusy === key || (activationPlan.activation.requires_confirmation && !confirmActivation)}
                              onClick={() => void applyActivation(entry, activationPlan)}
                            >
                              {activationBusy === key ? "Zapisuję…" : "Zastosuj zmianę w szkicu"}
                            </button>
                          </div>
                        )}
                      </>
                    )}
                    {pinned?.version === manifest.version && pinned.enabled !== false && (
                      <>
                        <button
                          type="button"
                          className="bs-module-plan-button"
                          disabled={!activeProject || !onDetach || detachBusy === key}
                          onClick={() => void showDetachPlan(entry)}
                        >
                          {detachBusy === key
                            ? detachPlan ? "Odłączam…" : "Sprawdzam wpływ…"
                            : detachFor === key ? "Odśwież plan odłączenia" : "Odłącz moduł"}
                        </button>
                        {detachFor === key && detachPlan && (
                          <div className="bs-module-plan" aria-label="Plan odłączenia modułu">
                            <strong>Plan odłączenia {manifest.name}</strong>
                            {detachPlan.detachment.retained_contributions && (
                              <ul>
                                {Object.entries(detachPlan.detachment.retained_contributions).map(([kind, identifiers]) => (
                                  <li key={kind}>{kind}: {identifiers.length ? identifiers.join(", ") : "brak"}</li>
                                ))}
                              </ul>
                            )}
                            <small>
                              Usunięty zostanie wyłącznie pin katalogu. Strony, role, workflow, encje, tabele i istniejące rekordy pozostaną w projekcie jako jego zwykłe elementy. Moduł przestanie otrzymywać aktualizacje; ponowne dodanie pakietu może wymagać ręcznego rozwiązania kolizji.
                            </small>
                            {!detachPlan.detachment.ownership_known && (
                              <p>Ten starszy moduł nie ma zapisanego inwentarza własności. Cały projekt pozostanie bez zmian poza usunięciem pinu, ale nie można wiarygodnie wskazać, które elementy pierwotnie dostarczył moduł.</p>
                            )}
                            {detachPlan.detachment.retained_entities.length > 0 && (
                              <p>Dane zachowane dla encji: {detachPlan.detachment.retained_entities.join(", ")}.</p>
                            )}
                            <label className="bs-module-upgrade-confirm">
                              <input
                                type="checkbox"
                                checked={confirmDetach}
                                onChange={(event) => setConfirmDetach(event.target.checked)}
                              />
                              <span>Rozumiem, że odłączam aktualizacje modułu, zachowując jego elementy i dane.</span>
                            </label>
                            <button
                              type="button"
                              className="bs-module-plan-button"
                              disabled={detachBusy === key || !confirmDetach}
                              onClick={() => void applyDetach(entry, detachPlan)}
                            >
                              {detachBusy === key ? "Zapisuję…" : "Odłącz i zachowaj elementy"}
                            </button>
                          </div>
                        )}
                      </>
                    )}
                    {configurationError?.key === key && <p className="bs-module-plan-error" role="alert">{configurationError.message}</p>}
                    {configurationMessage?.key === key && <p className="bs-module-installed" role="status">{configurationMessage.message}</p>}
                    {activationError?.key === key && <p className="bs-module-plan-error" role="alert">{activationError.message}</p>}
                    {activationMessage?.key === key && <p className="bs-module-installed" role="status">{activationMessage.message}</p>}
                    {detachError?.key === key && <p className="bs-module-plan-error" role="alert">{detachError.message}</p>}
                    {detachMessage?.key === key && <p className="bs-module-installed" role="status">{detachMessage.message}</p>}
                    {upgradeError?.key === key && <p className="bs-module-plan-error" role="alert">{upgradeError.message}</p>}
                    {upgradeMessage?.key === key && <p className="bs-module-installed" role="status">{upgradeMessage.message}</p>}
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

  function updateConfigValue(moduleId: string, name: string, value: string) {
    setConfigurationDraft((current) => ({
      ...current,
      [moduleId]: { ...current[moduleId], [name]: value },
    }));
  }
}

function ConfigurationFields({
  manifest,
  values,
  onChange,
}: {
  manifest: ModuleManifest;
  values: Record<string, string>;
  onChange: (name: string, value: string) => void;
}) {
  return (
    <fieldset className="bs-module-config">
      <legend>Konfiguracja · {manifest.name}</legend>
      {Object.entries(manifest.configuration).map(([name, field]) => {
        const displayed = values[name] ?? (field.default === null ? "" : String(field.default));
        return (
          <label key={name}>
            <span>{field.label}{field.required ? " *" : ""}</span>
            {field.type === "enum" || field.type === "boolean" ? (
              <select
                value={displayed}
                required={field.required}
                onChange={(event) => onChange(name, event.target.value)}
              >
                <option value="">Wybierz…</option>
                {(field.type === "enum" ? field.options : ["true", "false"]).map((option) => (
                  <option key={option} value={option}>
                    {field.type === "boolean" ? (option === "true" ? "Tak" : "Nie") : option}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type={field.type === "date" ? "date" : field.type === "integer" || field.type === "decimal" ? "number" : "text"}
                step={field.type === "decimal" ? "any" : undefined}
                min={field.min ?? undefined}
                max={field.max ?? undefined}
                maxLength={field.max_length ?? undefined}
                value={displayed}
                required={field.required}
                onChange={(event) => onChange(name, event.target.value)}
              />
            )}
          </label>
        );
      })}
    </fieldset>
  );
}

/**
 * Configuration sent with an install. Modules already pinned in the project are skipped:
 * their settings are saved in the pin, the panel does not show fields for them and the
 * server only accepts configuration for newly installed modules. For the others the same
 * checks as "Zapisz konfigurację" run, so a missing required setting or a non-number is
 * reported with the field label before anything is sent.
 */
export function installConfiguration(
  plan: Pick<ModuleInstallPlan, "install_order">,
  manifests: ModuleManifest[],
  installed: Pick<BlueprintModule, "id">[],
  drafts: Record<string, Record<string, string>>,
): ModuleInstallConfiguration {
  const configuration: ModuleInstallConfiguration = {};
  for (const reference of plan.install_order) {
    if (installed.some((pin) => pin.id === reference.id)) continue;
    const manifest = manifests.find((item) => item.id === reference.id && item.version === reference.version);
    if (!manifest) continue;
    const values = parseConfigurationDraft(manifest, drafts[manifest.id] ?? {});
    if (Object.keys(values).length) configuration[manifest.id] = values;
  }
  return configuration;
}

function parseConfigurationDraft(
  manifest: ModuleManifest,
  draft: Record<string, string>,
): Record<string, string | number | boolean | null> {
  const values: Record<string, string | number | boolean | null> = {};
  for (const [name, field] of Object.entries(manifest.configuration)) {
    const raw = draft[name];
    // An untouched setting keeps the manifest default; a required setting the user
    // cleared is an error even when it has a default (#255), instead of silently
    // falling back to that default.
    if (raw === undefined || raw === "") {
      if (field.required && (raw === "" || field.default === null)) {
        throw new Error(`Uzupełnij wymagane ustawienie: ${field.label}.`);
      }
      continue;
    }
    if (field.type === "boolean") values[name] = raw === "true";
    else if (field.type === "integer" || field.type === "decimal") {
      const number = Number(raw);
      if (!Number.isFinite(number) || (field.type === "integer" && !Number.isInteger(number))) {
        throw new Error(`Wartość ustawienia „${field.label}” musi być liczbą${field.type === "integer" ? " całkowitą" : ""}.`);
      }
      values[name] = number;
    } else values[name] = raw;
  }
  return values;
}

function UpgradeChangeList({
  title,
  changes,
}: {
  title: string;
  changes: Record<string, string[] | Array<{ name: string; added_fields: string[] }>>;
}) {
  const rows = Object.entries(changes).flatMap(([kind, values]) =>
    values.map((value) => ({
      kind,
      value: typeof value === "string"
        ? value
        : `${value.name}${value.added_fields.length ? ` · nowe pola: ${value.added_fields.join(", ")}` : ""}`,
    })),
  );
  return (
    <div className="bs-module-upgrade-changes">
      <strong>{title}</strong>
      {rows.length === 0
        ? <p>Brak</p>
        : <ul>{rows.map((row) => <li key={`${row.kind}:${row.value}`}>{row.kind}: {row.value}</li>)}</ul>}
    </div>
  );
}

export function PreservedCustomizationList({
  changes,
}: {
  changes: ModuleUpgradePlan["upgrade"]["preserved_customizations"];
}) {
  const rows = [
    ...changes.pages.map((id) =>
      `Strona ${id}: zachowam układ i treść ze szkicu; zmiany manifestu na tej stronie nie zostaną zastosowane.`,
    ),
    ...changes.entities.map((entity) => {
      const details: string[] = [];
      if (entity.custom_fields.length) details.push(`pola własne: ${entity.custom_fields.join(", ")}`);
      if (entity.customized_field_labels.length) {
        details.push(`etykiety pól: ${entity.customized_field_labels.join(", ")}`);
      }
      if (entity.customized_properties.length) {
        const labels: Record<string, string> = {
          label: "nazwa encji",
          label_plural: "nazwa mnoga",
          display_field: "pole wyświetlane",
        };
        details.push(`właściwości: ${entity.customized_properties.map((item) => labels[item] ?? item).join(", ")}`);
      }
      if (entity.field_order_preserved) details.push("kolejność pól");
      return `Encja ${entity.name}: zachowam ${details.join("; ")}.`;
    }),
  ];
  return (
    <div className="bs-module-upgrade-changes" aria-label="Zachowane dostosowania klienta">
      <strong>Zachowane dostosowania klienta</strong>
      {rows.length === 0 ? <p>Brak</p> : <ul>{rows.map((row) => <li key={row}>{row}</li>)}</ul>}
    </div>
  );
}

function compareVersions(left: string, right: string): number {
  const parse = (value: string) => {
    const buildIndex = value.indexOf("+");
    const withoutBuild = buildIndex < 0 ? value : value.slice(0, buildIndex);
    const prereleaseIndex = withoutBuild.indexOf("-");
    const core = prereleaseIndex < 0 ? withoutBuild : withoutBuild.slice(0, prereleaseIndex);
    const prerelease = prereleaseIndex < 0 ? null : withoutBuild.slice(prereleaseIndex + 1).split(".");
    return { core: core.split(".").map(BigInt), prerelease };
  };
  const a = parse(left);
  const b = parse(right);
  for (let index = 0; index < 3; index += 1) {
    const difference = a.core[index]! < b.core[index]! ? -1 : a.core[index]! > b.core[index]! ? 1 : 0;
    if (difference) return difference;
  }
  if (a.prerelease === null || b.prerelease === null) {
    return a.prerelease === b.prerelease ? 0 : a.prerelease === null ? 1 : -1;
  }
  for (let index = 0; index < Math.max(a.prerelease.length, b.prerelease.length); index += 1) {
    const leftPart = a.prerelease[index];
    const rightPart = b.prerelease[index];
    if (leftPart === undefined || rightPart === undefined) {
      return leftPart === rightPart ? 0 : leftPart === undefined ? -1 : 1;
    }
    if (leftPart === rightPart) continue;
    const leftNumeric = /^\d+$/.test(leftPart);
    const rightNumeric = /^\d+$/.test(rightPart);
    if (leftNumeric && rightNumeric) {
      const leftNumber = BigInt(leftPart);
      const rightNumber = BigInt(rightPart);
      return leftNumber < rightNumber ? -1 : 1;
    }
    if (leftNumeric !== rightNumeric) return leftNumeric ? -1 : 1;
    return leftPart < rightPart ? -1 : 1;
  }
  return 0;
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
