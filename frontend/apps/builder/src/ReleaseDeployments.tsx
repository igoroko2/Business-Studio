import { useState } from "react";

import type { ReleaseDeployment, ReleaseDeploymentStatus, ReleaseVersion } from "./releases";

const STATUS_LABELS: Record<string, string> = {
  preparing: "Przygotowanie",
  active: "Aktywne",
  inactive: "Nieaktywne",
  failed: "Nieudane",
};

const HEALTH_LABELS: Record<string, string> = {
  pending: "Oczekuje na kontrolę",
  healthy: "Zdrowe",
  unhealthy: "Niezdrowe",
  failed: "Kontrola nieudana",
  // Deployment Manager (#215) reports this when it could not store a fresh check after a failed operation.
  unconfirmed: "Niepotwierdzone",
};

export function deploymentStatusLabel(status: string): string {
  return STATUS_LABELS[status] ?? (status ? `Status: ${status}` : "Nieznany status");
}

export function deploymentHealthLabel(health: string): string {
  return HEALTH_LABELS[health] ?? (health ? `Stan: ${health}` : "Nieznany stan");
}

export function versionLabel(versions: readonly ReleaseVersion[], version: number): string {
  const release = versions.find((item) => item.version === version);
  return release ? `v${release.app_version}` : `wersja ${version}`;
}

/**
 * The Deployment Manager rolls back to the most recent inactive deployment of a version
 * (`deployment-rollback/{version}`). Offer it once per version, only for versions that
 * are not the active one.
 */
export function rollbackCandidates(status: ReleaseDeploymentStatus): ReleaseDeployment[] {
  const activeVersion = status.active_deployment?.version;
  const seen = new Set<number>();
  return status.deployments.filter((deployment) => {
    if (deployment.status !== "inactive" || deployment.version === activeVersion || seen.has(deployment.version)) {
      return false;
    }
    seen.add(deployment.version);
    return true;
  });
}

/**
 * True when a deployment or rollback failed after the active deployment's last health
 * check: the stored "Zdrowe" predates the failure, which may have left that Runtime
 * stopped or unhealthy, so the reader should run a new check before trusting it.
 */
export function activeHealthIsStale(status: ReleaseDeploymentStatus | null): boolean {
  const active = status?.active_deployment;
  if (!active) return false;
  // Without a stored check time, the health was recorded when the deployment became active.
  const checkedAt = Date.parse(active.health_checked_at ?? active.last_update);
  return status.deployments.some((deployment) => {
    if (deployment.status !== "failed") return false;
    const failedAt = Date.parse(deployment.last_update);
    return Number.isFinite(failedAt) && (!Number.isFinite(checkedAt) || failedAt > checkedAt);
  });
}

function formatTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("pl-PL");
}

type PendingAction = { kind: "deploy" | "rollback"; version: number } | null;

export interface ReleaseDeploymentsProps {
  status: ReleaseDeploymentStatus | null;
  versions: readonly ReleaseVersion[];
  busy: boolean;
  error: string | null;
  message: string | null;
  onRefresh: () => void;
  onCheckHealth: () => void;
  /** licenseText is the pasted license JSON, or "" to use the stored license. */
  onDeploy: (version: number, licenseText: string) => void;
  onRollback: (version: number) => void;
}

export function ReleaseDeployments({
  status,
  versions,
  busy,
  error,
  message,
  onRefresh,
  onCheckHealth,
  onDeploy,
  onRollback,
}: ReleaseDeploymentsProps) {
  const [licenseText, setLicenseText] = useState("");
  const published = versions.filter((version) => version.status === "published");
  const [selected, setSelected] = useState<number | null>(null);
  const [pending, setPending] = useState<PendingAction>(null);
  // Default to the newest published release.
  const newest = published.reduce<number | null>((latest, item) => latest === null || item.version > latest ? item.version : latest, null);
  const selectedVersion = selected !== null && published.some((item) => item.version === selected) ? selected : newest;
  const active = status?.active_deployment ?? null;
  const candidates = status ? rollbackCandidates(status) : [];
  // A backend "unconfirmed" value already says it; do not wrap it in a second "unconfirmed" note.
  const staleHealth = activeHealthIsStale(status) && active?.health !== "unconfirmed";

  function confirm() {
    if (!pending) return;
    const action = pending;
    setPending(null);
    if (action.kind === "deploy") onDeploy(action.version, licenseText);
    else onRollback(action.version);
  }

  return (
    <section className="bs-release-card" aria-labelledby="bs-release-deployments">
      <div className="bs-release-list-heading">
        <div>
          <h2 id="bs-release-deployments">Wdrożenia testowe</h2>
          <p>Stan zdrowia pochodzi z ostatniej kontroli Deployment Managera.</p>
        </div>
        <button type="button" onClick={onRefresh} disabled={busy}>
          {busy ? "Wczytuję…" : "Odśwież"}
        </button>
      </div>
      {status?.simulated && (
        <p className="bs-release-warning" role="note">
          Tryb symulacji: Deployment Manager nie uruchamia Dockera ani prawdziwego Runtime. Wyniki służą tylko testom.
        </p>
      )}
      {status?.installation_id && (
        <p className="bs-release-project">
          Identyfikator instalacji (do wystawienia licencji): <code>{status.installation_id}</code>
        </p>
      )}
      {error && <p className="bs-error-message" role="alert">{error}</p>}
      {message && <p className="bs-success-message" role="status">{message}</p>}

      <div className="bs-deployment-active" aria-label="Aktywne wdrożenie">
        {active ? (
          <dl>
            <dt>Wersja</dt>
            <dd>{versionLabel(versions, active.version)}</dd>
            <dt>Status</dt>
            <dd>{deploymentStatusLabel(active.status)}</dd>
            <dt>Kontrola zdrowia</dt>
            {staleHealth ? (
              // The stored result predates a failed operation: show it only as history, not as current state.
              <dd className="bs-deployment-health is-unconfirmed">
                Niepotwierdzone
                <span className="bs-deployment-health-previous">
                  {" "}(ostatnia kontrola przed nieudaną operacją: {deploymentHealthLabel(active.health).toLowerCase()}
                  {active.health_checked_at && <>, <time dateTime={active.health_checked_at}>{formatTime(active.health_checked_at)}</time></>})
                </span>
              </dd>
            ) : (
              <dd className={`bs-deployment-health is-${active.health || "unknown"}`}>
                {deploymentHealthLabel(active.health)}
                {active.health_checked_at && <> · <time dateTime={active.health_checked_at}>{formatTime(active.health_checked_at)}</time></>}
              </dd>
            )}
            {active.url && (
              <>
                <dt>Adres</dt>
                <dd><a href={active.url} target="_blank" rel="noreferrer noopener">{active.url}</a></dd>
              </>
            )}
            <dt>Ostatnia zmiana</dt>
            <dd><time dateTime={active.last_update}>{formatTime(active.last_update)}</time></dd>
          </dl>
        ) : null}
        {active && staleHealth && (
          <p className="bs-release-warning" role="note">
            Ostatnia operacja nie powiodła się po tej kontroli zdrowia. Kliknij „Sprawdź zdrowie”, aby potwierdzić bieżący stan aktywnego wdrożenia.
          </p>
        )}
        {active ? (
          <button type="button" onClick={onCheckHealth} disabled={busy}>Sprawdź zdrowie</button>
        ) : (
          <p>{status ? "Brak aktywnego wdrożenia." : "Stan wdrożeń nie został jeszcze wczytany."}</p>
        )}
      </div>

      {published.length === 0 ? (
        <p className="bs-release-note">Opublikuj wydanie, aby można je było wdrożyć testowo.</p>
      ) : (
        <div className="bs-deployment-deploy">
          <label htmlFor="bs-deployment-version">Wersja do wdrożenia</label>
          <div className="bs-release-connect-row">
            <select
              id="bs-deployment-version"
              value={selectedVersion ?? ""}
              onChange={(event) => setSelected(Number(event.target.value))}
              disabled={busy}
            >
              {published.map((version) => (
                <option key={version.version} value={version.version}>
                  v{version.app_version} · {version.change_note || "Bez opisu zmian"}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="bs-primary"
              disabled={busy || selectedVersion === null}
              onClick={() => selectedVersion !== null && setPending({ kind: "deploy", version: selectedVersion })}
            >
              Wdróż testowo
            </button>
          </div>
          <label htmlFor="bs-deployment-license">Licencja (JSON)</label>
          <textarea
            id="bs-deployment-license"
            aria-describedby="bs-deployment-license-hint"
            value={licenseText}
            onChange={(event) => setLicenseText(event.target.value)}
            rows={3}
            spellCheck={false}
            disabled={busy}
          />
          <p id="bs-deployment-license-hint" className="bs-release-note">
            Wymagana przy pierwszym wdrożeniu. Puste pole oznacza licencję zapisaną już dla tej aplikacji.
          </p>
        </div>
      )}

      {pending && (
        <div className="bs-deployment-confirm" role="group" aria-label="Potwierdzenie operacji">
          <p>
            {pending.kind === "deploy"
              ? `Wdrożyć ${versionLabel(versions, pending.version)}? Deployment Manager uruchomi nowy Runtime i przełączy go dopiero po pozytywnej kontroli zdrowia. Może to potrwać kilka minut.`
              : `Przywrócić ${versionLabel(versions, pending.version)}? Przed przełączeniem powstanie kopia zapasowa aktywnego wdrożenia. Dane aplikacji nie są cofane.`}
          </p>
          <button type="button" className="bs-primary" onClick={confirm}>
            {pending.kind === "deploy" ? "Potwierdź wdrożenie" : "Potwierdź przywrócenie"}
          </button>
          <button type="button" onClick={() => setPending(null)}>Anuluj</button>
        </div>
      )}

      {status && status.deployments.length > 0 && (
        <>
          <h3>Historia wdrożeń</h3>
          <ol className="bs-release-list" aria-label="Historia wdrożeń">
            {status.deployments.map((deployment) => {
              const canRollback = candidates.some((candidate) => candidate.deployment_id === deployment.deployment_id);
              return (
                <li key={deployment.deployment_id}>
                  <div className="bs-release-version-title">
                    <strong>{versionLabel(versions, deployment.version)}</strong>
                    <span className={`bs-release-status is-${deployment.status}`}>{deploymentStatusLabel(deployment.status)}</span>
                  </div>
                  <p>{deploymentHealthLabel(deployment.health)}</p>
                  <time dateTime={deployment.last_update}>{formatTime(deployment.last_update)}</time>
                  {canRollback && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => setPending({ kind: "rollback", version: deployment.version })}
                    >
                      Przywróć tę wersję
                    </button>
                  )}
                </li>
              );
            })}
          </ol>
        </>
      )}
    </section>
  );
}
