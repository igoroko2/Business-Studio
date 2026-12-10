import { useEffect, useMemo, useState } from "react";

import { loadIntegrations, type IntegrationManifest } from "./integrations";
import {
  createConnection,
  deleteConnection,
  listConnectionAudit,
  listConnections,
  rotateConnectionCredentials,
  setConnectionEnabled,
  testConnection,
  type ConnectionAuditEvent,
  type ConnectionEnvironment,
  type IntegrationConnection,
} from "./integrationConnections";

type ConnectionsPanelProps = {
  projectId: string | null;
  projectName: string | null;
  accessKey?: string;
  onAccessKeyChange?: (key: string) => void;
};

export function connectionPanelProjectKey(projectId: string | null): string {
  return projectId === null ? "project:none" : `project:${projectId}`;
}

export function ConnectionsPanel(props: ConnectionsPanelProps) {
  return <ConnectionsPanelState key={connectionPanelProjectKey(props.projectId)} {...props} />;
}

function ConnectionsPanelState(props: ConnectionsPanelProps) {
  const { projectId, projectName } = props;
  const [localAccessKey, setLocalAccessKey] = useState("");
  const accessKey = props.accessKey ?? localAccessKey;
  const setAccessKey = props.onAccessKeyChange ?? setLocalAccessKey;
  const [authorized, setAuthorized] = useState(false);
  const [integrations, setIntegrations] = useState<IntegrationManifest[]>([]);
  const [connections, setConnections] = useState<IntegrationConnection[]>([]);
  const [audit, setAudit] = useState<ConnectionAuditEvent[] | null>(null);
  const [environment, setEnvironment] = useState<ConnectionEnvironment>("test");
  const [integrationKey, setIntegrationKey] = useState("");
  const [name, setName] = useState("");
  const [credentials, setCredentials] = useState<Record<string, string>>({});
  const [rotatingId, setRotatingId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    loadIntegrations(controller.signal)
      .then(setIntegrations)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Nie udało się pobrać katalogu integracji.");
      });
    return () => controller.abort();
  }, []);

  const activeIntegrations = useMemo(
    () => integrations.filter((item) => item.status === "active"),
    [integrations],
  );
  const selectedIntegration = integrations.find((item) => `${item.id}@${item.version}` === integrationKey)
    ?? (rotatingId ? undefined : activeIntegrations[0]);

  useEffect(() => {
    if (!integrations.some((item) => `${item.id}@${item.version}` === integrationKey)) {
      setIntegrationKey(activeIntegrations[0] ? `${activeIntegrations[0].id}@${activeIntegrations[0].version}` : "");
      setCredentials({});
    }
  }, [activeIntegrations, integrationKey, integrations, rotatingId]);

  async function loadProjectConnections(key = accessKey) {
    if (!projectId || !key) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const [items, events] = await Promise.all([
        listConnections(projectId, key),
        listConnectionAudit(projectId, key),
      ]);
      setConnections(items);
      setAudit(events);
      setAuthorized(true);
      setNotice("Połączenia i historia zostały pobrane.");
    } catch (reason) {
      setAuthorized(false);
      setConnections([]);
      setAudit(null);
      setError(reason instanceof Error ? reason.message : "Nie udało się pobrać połączeń.");
    } finally {
      setBusy(false);
    }
  }

  async function perform(action: () => Promise<unknown>, successMessage: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
      if (projectId) {
        const [items, events] = await Promise.all([
          listConnections(projectId, accessKey),
          listConnectionAudit(projectId, accessKey),
        ]);
        setConnections(items);
        setAudit(events);
      }
      setNotice(successMessage);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Operacja nie powiodła się.");
    } finally {
      setBusy(false);
    }
  }

  function setCredential(fieldId: string, value: string) {
    setCredentials((current) => ({ ...current, [fieldId]: value }));
  }

  async function saveCredentials(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!projectId || !selectedIntegration) return;
    if (rotatingId) {
      await perform(
        () => rotateConnectionCredentials(rotatingId, credentials, accessKey),
        "Poświadczenia zostały zmienione. Stan aktywacji połączenia zachowano.",
      );
    } else {
      await perform(
        () => createConnection({
          project_id: projectId,
          integration_id: selectedIntegration.id,
          integration_version: selectedIntegration.version,
          environment,
          name,
          credentials,
        }, accessKey),
        "Połączenie zostało zapisane. Wartości poświadczeń nie są ponownie wyświetlane.",
      );
      setName("");
    }
    setCredentials({});
    setRotatingId(null);
  }

  if (!projectId) {
    return <main className="bs-connections" id="bs-main-content" tabIndex={-1}><div className="bs-connections-empty">Najpierw wybierz projekt, aby zarządzać jego połączeniami.</div></main>;
  }

  return (
    <main className="bs-connections" id="bs-main-content" aria-labelledby="bs-connections-title" tabIndex={-1}>
      <header className="bs-connections-header">
        <div>
          <p className="bs-eyebrow">Integracje · {projectName ?? "Projekt"}</p>
          <h1 id="bs-connections-title">Połączenia</h1>
          <p>Poświadczenia są szyfrowane po stronie serwera. Dostępny panel nie pokazuje ich po zapisaniu.</p>
        </div>
      </header>

      <section className="bs-connections-security" aria-label="Informacja o bezpieczeństwie">
        <strong>Ograniczenie dostępu</strong>
        <span>Klucz panelu pozostaje tylko w pamięci tej karty i jest czyszczony po zmianie projektu. Do czasu wdrożenia indywidualnych kont SEC-02 używaj tego panelu wyłącznie przez zaufane HTTPS/Tailscale ACL.</span>
      </section>

      <form className="bs-connections-auth" onSubmit={(event) => { event.preventDefault(); void loadProjectConnections(accessKey); }}>
        <label htmlFor="bs-connections-access-key">Klucz dostępu do menedżera</label>
        <input
          id="bs-connections-access-key"
          type="password"
          autoComplete="off"
          value={accessKey}
          onChange={(event) => {
            setAccessKey(event.target.value);
            setAuthorized(false);
            setConnections([]);
            setAudit(null);
          }}
          placeholder="Wprowadź klucz ustawiony na serwerze"
        />
        <button type="submit" disabled={busy || accessKey.length === 0}>{busy ? "Ładowanie…" : "Połącz"}</button>
      </form>

      {error && <p className="bs-connections-message is-error" role="alert">{error}</p>}
      {notice && <p className="bs-connections-message" role="status">{notice}</p>}

      {authorized && (
        <>
          <section className="bs-connections-section">
            <header><h2>{rotatingId ? "Zmień poświadczenia" : "Dodaj połączenie"}</h2></header>
            <form className="bs-connections-form" onSubmit={(event) => void saveCredentials(event)}>
              {!rotatingId && <>
                <label>Integracja
                  <select value={selectedIntegration ? `${selectedIntegration.id}@${selectedIntegration.version}` : ""} onChange={(event) => { setIntegrationKey(event.target.value); setCredentials({}); }} disabled={!selectedIntegration}>
                    {activeIntegrations.map((item) => <option key={`${item.id}@${item.version}`} value={`${item.id}@${item.version}`}>{item.name} · {item.version}</option>)}
                  </select>
                </label>
                <label>Środowisko
                  <select value={environment} onChange={(event) => setEnvironment(event.target.value as ConnectionEnvironment)}>
                    <option value="test">Testowe</option><option value="production">Produkcyjne</option>
                  </select>
                </label>
                <label>Nazwa połączenia<input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} required /></label>
              </>}
              {!selectedIntegration || selectedIntegration.credential_fields.length === 0 ? (
                <p className="bs-connections-empty">Wybrana integracja nie wymaga poświadczeń.</p>
              ) : selectedIntegration.credential_fields.map((field) => (
                <label key={field.id}>
                  {field.label}{field.required ? " *" : ""}
                  <input
                    type="password"
                    autoComplete="new-password"
                    value={credentials[field.id] ?? ""}
                    onChange={(event) => setCredential(field.id, event.target.value)}
                    required={field.required}
                    maxLength={8192}
                  />
                </label>
              ))}
              <div className="bs-connections-actions">
                <button type="submit" disabled={busy || !selectedIntegration || !accessKey}>{busy ? "Zapisywanie…" : rotatingId ? "Zapisz nowe poświadczenia" : "Zapisz połączenie"}</button>
                {rotatingId && <button type="button" className="is-secondary" onClick={() => { setRotatingId(null); setCredentials({}); }}>Anuluj</button>}
              </div>
            </form>
            {activeIntegrations.length === 0 && <p className="bs-connections-empty">Katalog nie zawiera aktywnych integracji do skonfigurowania.</p>}
          </section>

          <section className="bs-connections-section">
            <header><h2>Zapisane połączenia</h2><span>{connections.length}</span></header>
            {connections.length === 0 ? <p className="bs-connections-empty">Brak połączeń w tym projekcie.</p> : (
              <div className="bs-connections-list">
                {connections.map((connection) => (
                  <article className="bs-connection-card" key={connection.id}>
                    <div className="bs-connection-card-heading"><div><h3>{connection.name}</h3><p>{connection.integration_id} · {connection.integration_version}</p></div><span className={connection.enabled ? "is-enabled" : "is-disabled"}>{connection.enabled ? "Aktywne" : "Wyłączone"}</span></div>
                    <dl><div><dt>Środowisko</dt><dd>{connection.environment === "test" ? "Testowe" : "Produkcyjne"}</dd></div><div><dt>Manifest</dt><dd>{connection.manifest_status === "current" ? "Aktualny" : "Wymaga weryfikacji"}</dd></div><div><dt>Ostatni test</dt><dd>{connection.last_test_status === "never" ? "Nie testowano" : connection.last_test_status === "succeeded" ? "Działa" : "Nieudany"}</dd></div></dl>
                    <div className="bs-connections-actions">
                      <button type="button" className="is-secondary" disabled={busy || connection.manifest_status !== "current"} onClick={() => { setRotatingId(connection.id); setIntegrationKey(`${connection.integration_id}@${connection.integration_version}`); setCredentials({}); window.scrollTo({ top: 0, behavior: "smooth" }); }}>Zmień poświadczenia</button>
                      <button type="button" className="is-secondary" disabled={busy || connection.manifest_status !== "current"} onClick={() => void perform(() => setConnectionEnabled(connection.id, !connection.enabled, accessKey), connection.enabled ? "Połączenie wyłączono." : "Połączenie włączono.")}>{connection.enabled ? "Wyłącz" : "Włącz"}</button>
                      <button type="button" className="is-secondary" disabled={busy || !connection.enabled || connection.environment !== "test" || !connection.test_available || connection.manifest_status !== "current"} title={connection.environment !== "test" ? "Nie testujemy poświadczeń produkcyjnych." : !connection.test_available ? "Brak zaufanego testera dla tej integracji." : undefined} onClick={() => void perform(() => testConnection(connection.id, accessKey), "Test połączenia zakończony.")}>Testuj</button>
                      <button type="button" className="is-danger" disabled={busy} onClick={() => {
                        if (window.confirm(`Usunąć połączenie „${connection.name}” z tego projektu? Unieważnij jego token także u dostawcy.`)) {
                          void perform(() => deleteConnection(connection.id, accessKey), "Połączenie usunięto z Business Studio.");
                        }
                      }}>Usuń</button>
                    </div>
                    {connection.environment === "production" && <p className="bs-connections-note">Test adaptera jest wyłączony dla poświadczeń produkcyjnych.</p>}
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className="bs-connections-section">
            <header><h2>Historia zmian</h2></header>
            {!audit?.length ? <p className="bs-connections-empty">Brak zdarzeń.</p> : <ol className="bs-connections-audit">{audit.map((event, index) => <li key={`${event.created_at}-${index}`}><strong>{event.action}</strong><time>{new Date(event.created_at).toLocaleString()}</time><span>{event.details.environment ?? ""}</span></li>)}</ol>}
            <p className="bs-connections-note">Historia nie identyfikuje użytkownika: indywidualne konta i actor_user_id należą do SEC-02.</p>
          </section>
        </>
      )}
    </main>
  );
}
