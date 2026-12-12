import type { Blueprint } from "@business-studio/renderer";
import { useEffect, useState } from "react";

import { ReleaseDeployments } from "./ReleaseDeployments";
import {
  createProjectRelease,
  createReleaseVersion,
  checkReleaseHealth,
  deployReleaseVersion,
  getProjectRelease,
  getReleaseDeploymentStatus,
  listReleaseVersions,
  parseLicenseInput,
  publishReleaseVersion,
  ReleaseRequestError,
  rollbackReleaseDeployment,
  type ProjectRelease,
  type ReleaseDeploymentResult,
  type ReleaseDeploymentStatus,
  type ReleaseVersion,
} from "./releases";
import type { ProjectSummary } from "./projects";

function releaseStatusLabel(version: ReleaseVersion): string {
  if (version.change_type === "rollback") {
    return version.status === "published" ? "Rollback opublikowany" : "Szkic rollbacku";
  }
  return version.status === "published" ? "Opublikowane" : "Szkic";
}

interface ReleasePanelProps {
  project: ProjectSummary | null;
  blueprint: Blueprint;
  apiKey: string;
  onApiKeyChange: (value: string) => void;
  blueprintSaved: boolean;
}

export function ReleasePanel({
  project,
  blueprint,
  apiKey,
  onApiKeyChange,
  blueprintSaved,
}: ReleasePanelProps) {
  const [app, setApp] = useState<ProjectRelease | null>(null);
  const [versions, setVersions] = useState<ReleaseVersion[]>([]);
  const [changeNote, setChangeNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [busyVersion, setBusyVersion] = useState<number | null>(null);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const [deploymentStatus, setDeploymentStatus] = useState<ReleaseDeploymentStatus | null>(null);
  const [deploymentBusy, setDeploymentBusy] = useState(false);
  const [deploymentError, setDeploymentError] = useState<string | null>(null);
  const [deploymentMessage, setDeploymentMessage] = useState<string | null>(null);

  const readyToRelease = Boolean(project && blueprintSaved && apiKey.trim() && connected && !busy);

  useEffect(() => {
    setApp(null);
    setVersions([]);
    setConnected(false);
    setError(null);
    setMessage(null);
    setDeploymentStatus(null);
    setDeploymentError(null);
    setDeploymentMessage(null);
  }, [project?.id]);

  // After a deploy or rollback the refresh keeps that action's outcome on screen; only a
  // failed refresh replaces it.
  async function loadDeployments(appId: string, keepOutcome = false) {
    setDeploymentBusy(true);
    if (!keepOutcome) {
      setDeploymentError(null);
      setDeploymentMessage(null);
    }
    try {
      setDeploymentStatus(await getReleaseDeploymentStatus(appId, apiKey.trim()));
    } catch (requestError) {
      setDeploymentError(requestError instanceof Error ? requestError.message : String(requestError));
    } finally {
      setDeploymentBusy(false);
    }
  }

  async function runDeploymentAction(
    action: () => Promise<ReleaseDeploymentResult>,
    success: (result: ReleaseDeploymentResult) => string,
  ) {
    if (!app || !apiKey.trim() || deploymentBusy) return;
    setDeploymentBusy(true);
    setDeploymentError(null);
    setDeploymentMessage(null);
    try {
      const result = await action();
      const notes = [success(result)];
      if (result.stopWarning) notes.push(result.stopWarning);
      if (result.credentialRoles.length > 0) {
        notes.push(
          `Wdrożenie wydało jednorazowe linki logowania dla ról: ${result.credentialRoles.join(", ")}. Builder ich nie wyświetla ani nie zapisuje.`,
        );
      }
      setDeploymentMessage(notes.join(" "));
    } catch (requestError) {
      setDeploymentError(requestError instanceof Error ? requestError.message : String(requestError));
    } finally {
      setDeploymentBusy(false);
    }
    await loadDeployments(app.app_id, true);
  }

  function deploy(version: number, licenseText: string) {
    if (!app) return;
    let license: Record<string, unknown> | null;
    try {
      license = parseLicenseInput(licenseText);
    } catch (parseError) {
      setDeploymentMessage(null);
      setDeploymentError(parseError instanceof Error ? parseError.message : String(parseError));
      return;
    }
    void runDeploymentAction(
      () => deployReleaseVersion(app.app_id, version, apiKey.trim(), license),
      (result) => `Wdrożono wersję ${version}. Kontrola zdrowia: ${result.deployment?.health === "healthy" ? "zdrowe" : result.deployment?.health || "brak danych"}.`,
    );
  }

  async function checkHealth() {
    if (!app || !apiKey.trim() || deploymentBusy) return;
    setDeploymentBusy(true);
    setDeploymentError(null);
    setDeploymentMessage(null);
    try {
      const checked = await checkReleaseHealth(app.app_id, apiKey.trim());
      setDeploymentMessage(`Kontrola zdrowia: ${checked?.health === "healthy" ? "zdrowe" : checked?.health === "unhealthy" ? "niezdrowe" : checked?.health || "brak danych"}.`);
    } catch (requestError) {
      setDeploymentError(requestError instanceof Error ? requestError.message : String(requestError));
    } finally {
      setDeploymentBusy(false);
    }
    await loadDeployments(app.app_id, true);
  }

  function rollback(version: number) {
    if (!app) return;
    void runDeploymentAction(
      () => rollbackReleaseDeployment(app.app_id, version, apiKey.trim()),
      () => `Przywrócono wdrożenie wersji ${version}.`,
    );
  }

  async function connect() {
    if (!project || !apiKey.trim()) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    setApp(null);
    setVersions([]);
    try {
      const linked = await getProjectRelease(project.id, apiKey.trim());
      setApp(linked);
      setVersions(await listReleaseVersions(linked.app_id, apiKey.trim()));
      setConnected(true);
      setMessage("Połączono z rejestrem wydań tego projektu.");
      void loadDeployments(linked.app_id);
    } catch (requestError) {
      if (requestError instanceof ReleaseRequestError && requestError.status === 404) {
        setConnected(true);
        setMessage("Projekt nie ma jeszcze rejestru wydań. Utwórz go wraz z pierwszym szkicem.");
      } else {
        setConnected(false);
        setError(requestError instanceof Error ? requestError.message : String(requestError));
      }
    } finally {
      setBusy(false);
    }
  }

  async function createDraft() {
    if (!project || !readyToRelease) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      let linked = app;
      if (app) {
        await createReleaseVersion(app.app_id, blueprint, changeNote.trim(), apiKey.trim());
      } else {
        await createProjectRelease(
          project.id,
          blueprint,
          changeNote.trim(),
          apiKey.trim(),
        );
        linked = await getProjectRelease(project.id, apiKey.trim());
      }
      if (!linked) throw new Error("Nie znaleziono rejestru wydań projektu.");
      const firstRegistry = !app;
      setApp(linked);
      setVersions(await listReleaseVersions(linked.app_id, apiKey.trim()));
      setChangeNote("");
      setMessage("Utworzono szkic z zapisanego Blueprintu.");
      if (firstRegistry) void loadDeployments(linked.app_id);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : String(requestError));
    } finally {
      setBusy(false);
    }
  }

  async function publish(version: number) {
    if (!app || !apiKey.trim() || busyVersion !== null) return;
    setBusyVersion(version);
    setError(null);
    setMessage(null);
    try {
      await publishReleaseVersion(app.app_id, version, apiKey.trim());
      setVersions(await listReleaseVersions(app.app_id, apiKey.trim()));
      setMessage(`Wydanie v${version} zostało opublikowane. Nie uruchomiono wdrożenia.`);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : String(requestError));
    } finally {
      setBusyVersion(null);
    }
  }

  return (
    <main id="bs-main-content" className="bs-release-panel" tabIndex={-1}>
      <header className="bs-release-header">
        <div>
          <p className="bs-eyebrow">Projekt / wydania</p>
          <h1>Wydania aplikacji</h1>
          <p>Twórz niezmienne wydania z zapisanego Blueprintu i zarządzaj ich publikacją.</p>
        </div>
        {app && <span className="bs-release-app-id" title={app.app_id}>{app.app_id}</span>}
      </header>

      {!project ? (
        <section className="bs-release-card" aria-labelledby="bs-release-no-project">
          <h2 id="bs-release-no-project">Zapisz projekt, aby przygotować wydanie</h2>
          <p>Wydania są powiązane z zapisanym projektem Buildera.</p>
        </section>
      ) : (
        <>
          <section className="bs-release-card" aria-labelledby="bs-release-connection">
            <h2 id="bs-release-connection">Połączenie z Deployment Managerem</h2>
            <p>Klucz jest używany tylko w tej sesji przeglądarki i nie trafia do ustawień ani Blueprintu.</p>
            <label htmlFor="bs-deployment-key">Klucz Deployment Managera</label>
            <div className="bs-release-connect-row">
              <input
                id="bs-deployment-key"
                type="password"
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                value={apiKey}
                onChange={(event) => {
                  onApiKeyChange(event.target.value);
                  setConnected(false);
                  setApp(null);
                  setVersions([]);
                  setMessage(null);
                  setError(null);
                }}
                placeholder="Wklej klucz skonfigurowany na serwerze Studio"
                disabled={busy}
              />
              <button type="button" onClick={() => void connect()} disabled={!apiKey.trim() || busy}>
                {busy ? "Łączę…" : "Połącz"}
              </button>
            </div>
            <p className="bs-release-project">Aktualny projekt: <strong>{project.name}</strong></p>
            {error && <p className="bs-error-message" role="alert">{error}</p>}
            {message && <p className="bs-success-message" role="status">{message}</p>}
          </section>

          {connected && (
            <section className="bs-release-card" aria-labelledby="bs-release-draft">
              <h2 id="bs-release-draft">Przygotuj szkic wydania</h2>
              {!blueprintSaved && (
                <p className="bs-release-warning" role="status">
                  Zapisz bieżące zmiany projektu przed utworzeniem wydania.
                </p>
              )}
              <label htmlFor="bs-release-note">Opis zmian</label>
              <textarea
                id="bs-release-note"
                value={changeNote}
                onChange={(event) => setChangeNote(event.target.value)}
                maxLength={1000}
                rows={3}
                placeholder="Opisz zmiany uwzględnione w tym wydaniu"
                disabled={busy}
              />
              <button type="button" className="bs-primary" onClick={() => void createDraft()} disabled={!readyToRelease}>
                {busy ? "Przygotowuję…" : app ? "Utwórz szkic z zapisanego Blueprintu" : "Utwórz rejestr i pierwsze wydanie"}
              </button>
              <p className="bs-release-note">
                Publikacja utrwala wersję Blueprintu. Nie wdraża aplikacji ani nie zmienia działającego Runtime.
              </p>
            </section>
          )}

          {app && (
            <section className="bs-release-card" aria-labelledby="bs-release-history">
              <div className="bs-release-list-heading">
                <div>
                  <h2 id="bs-release-history">Historia wydań</h2>
                  <p>{versions.length} {versions.length === 1 ? "wersja" : "wersji"}</p>
                </div>
                <button type="button" onClick={() => void connect()} disabled={busy}>Odśwież</button>
              </div>
              {versions.length === 0 ? (
                <p>Brak wersji. Utwórz pierwszy szkic powyżej.</p>
              ) : (
                <ol className="bs-release-list">
                  {versions.map((version) => (
                    <li id={`bs-release-version-${version.version}`} key={version.version}>
                      <div className="bs-release-version-title">
                        <strong>v{version.app_version}</strong>
                        <span className={`bs-release-status is-${version.status}`}>
                          {releaseStatusLabel(version)}
                        </span>
                      </div>
                      <p>Blueprint {version.blueprint_version} · {version.change_note || "Bez opisu zmian"}</p>
                      {version.change_type === "rollback" && (
                        <p>
                          Źródło rollbacku:{" "}
                          {Number.isInteger(version.source_version) ? (
                            <a href={`#bs-release-version-${version.source_version}`}>
                              v{version.source_version}
                            </a>
                          ) : (
                            "nieznane (starsza wersja)"
                          )}
                        </p>
                      )}
                      <time dateTime={version.published_at ?? version.created_at}>
                        {new Date(version.published_at ?? version.created_at).toLocaleString("pl-PL")}
                      </time>
                      <code title={version.sha256}>SHA-256 {version.sha256.slice(0, 12)}…</code>
                      {version.status === "draft" && (
                        <button
                          type="button"
                          className="bs-primary"
                          onClick={() => void publish(version.version)}
                          disabled={busyVersion !== null || !apiKey.trim()}
                        >
                          {busyVersion === version.version ? "Publikuję…" : "Opublikuj wydanie"}
                        </button>
                      )}
                    </li>
                  ))}
                </ol>
              )}
            </section>
          )}
          {app && (
            <ReleaseDeployments
              status={deploymentStatus}
              versions={versions}
              busy={deploymentBusy}
              error={deploymentError}
              message={deploymentMessage}
              onRefresh={() => void loadDeployments(app.app_id)}
              onCheckHealth={() => void checkHealth()}
              onDeploy={deploy}
              onRollback={rollback}
            />
          )}
        </>
      )}
    </main>
  );
}
